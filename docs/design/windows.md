# Windows ネイティブ対応の調査結果（2026-12-15）

> **2026-12-15 時点の調査記録です。** その後は更新していません。§3 の「残課題」と §5 の代替案は、
> patches/0001〜0003（clang-cl でのネイティブビルド）で解決済みです。結果は §6、いまのパッチの内容は
> [patches/README.md](../../patches/README.md)、Windows の wheel の検証状況は [PLATFORMS.md](../PLATFORMS.md) にあります。

WSL は対象外。Windows x64 ネイティブの DLL（`mecari_capi.dll`）を作ることが目標。

## 1. 根本の障害: gloop

- `gloop/enforce_gloop_support.h`（gloop a6633c5）は gloop の 500 以上のヘッダから include され、
  Clang 22 以上・`__linux__`・カーネルヘッダ 6.6 以上・glibc 2.39 以上・libc++ 22 以上を `#error` で強制する。
  gloop の README も「Windows and Apple operating systems are unsupported and blocked by policy」と明記。
- 対処: `-DGLOOP_PORTABLE_BUILD=1` のときだけ Clang 版・OS・カーネル・glibc・libc++ の検査を外すパッチ
  （`patches/0001-portable-module-overrides.patch`）。C++20・64bit・unsigned char・例外なしの検査は残す。
  tcmalloc の `internal/config.h` にも同様のパッチ。macOS arm64 ではこれで推論まで動作した。

## 2. 推論 DLL が引く範囲（ソース監査）

- 推論の依存閉包: gloop 約 70、subako_nlp 約 45 ターゲット。`init_google`・`thread/fiber`・rcu・percpu は入らない。
- Linux 依存は `gloop/util/status:ret_check` 起点（status_builder → logger / examine_stack → signal-handler →
  sysinfo → proc_maps、user_name → nsscache）と、`util/coding → tcmalloc:malloc_extension`（include のみ）。
- subako_nlp と Mecari 本体の推論経路にはプラットフォーム依存がほぼ無い。
- MinGW ターゲットの clang 22 による構文検査で、次の修正を当てると推論経路の gloop は通過した
  （リンクと clang-cl + MSVC STL では未検証）。

| 箇所（gloop a6633c5） | 修正 |
|---|---|
| `gloop/base/config.h:313` | `_WIN32` でも PORTABLE_BASE（clang-cl では不要の見込み） |
| `gloop/base/port.h:576` | `_WIN32` で `_aligned_malloc` 側へ（clang-cl では不要の見込み） |
| `gloop/base/user_name.cc:143` | `#include <windows.h>` |
| `gloop/base/sysinfo.cc:65` | `#include <process.h>` |
| `gloop/util/status/status_builder.cc:129-148` | `uint` → `unsigned int` |
| `gloop/base/BUILD`（user_name） | Windows では nsscache を外す |
| Windows 全体 | `-DNOGDI -DWIN32_LEAN_AND_MEAN -DNOMINMAX`（`ERROR` マクロ衝突） |
| tcmalloc `malloc_extension.cc:215` ほか | `_WIN32` では weak を使わない実装へ |

## 3. Windows ホストでのビルド時ツール（最大の残課題）

genrule の exec ツール（`build_time_zone_data_main`、`build_japanese_monetary_data_main`、
`build_short_string_prefix_map_data`）は init_google・rcu・percpu、一部は fiber を引く。
`cc_embed_data` の filewrapper は `<fts.h>` `<sys/wait.h>` に依存し、genrule は GNU sed / bash 前提。

対処案:
1. 生成物（プラットフォーム非依存の .bin / .cc）を Linux で生成し、Windows では prebuilt を使う。
2. Linux ホストから llvm-mingw で Windows DLL をクロスビルドする（exec ツールは Linux で動く）。

## 4. ツールチェーンと Bazel 設定

- windows-2025 runner: VS 同梱の clang-cl 22.1.3（`BAZEL_LLVM` で指定）、Bazel 9、MSYS2（PATH 外）。
- 上流 `.bazelrc` の GCC 形式フラグは clang-cl では黙って無視される（C++14 扱いになる）。
  `--enable_platform_specific_config` で linux / macos に移し、windows は
  `/std:c++20 /J /EHs-c- /D_HAS_EXCEPTIONS=0 /utf-8`、marisa のみ `/EHsc`。
- `--output_user_root` は短いパス、`core.autocrlf=false`、ターゲットは `//...` ではなく個別指定（emsdk を避ける）。
- BCR 依存は flatbuffers 以外すべて Windows（MSVC）の presubmit あり。

## 5. 代替案の評価（推奨順）

1. llvm-mingw による Linux → Windows クロスビルド + Windows 実機でテスト
2. MSYS2 clang64 で Windows 上ネイティブ（自前の cc_toolchain が必要）
3. WASM + wasmtime（最終手段。約 2 倍遅く、ネイティブ対応とは呼ばない）
4. CMake 化（上流の変化が速く保守費用が大きいので非推奨）

参考: protobuf / JAX / tensorstore / or-tools の `.bazelrc`、kofuk/mecari-go、opensagadev/saga、swift-nav/rules_swiftnav。

## 6. 実証結果（platform-probe、2026-12-15）

検証用ブランチ `probe/platforms`（整理のため削除済み。成果は patches/0001〜0003 に取り込み、run のログは残っている）の run [49451171140](https://github.com/ayutaz/pymecari/actions/runs/49451171140)（commit 6d5ecda）で、
6 環境すべてにおいて推論コアのビルドと、公式モデル `mecari_prons_pitch.bin.xz` を使った推論の smoke test が成功した。

| 環境 | コンパイラ | 初回ビルド | キャッシュ復元後 | モデル読込 |
|---|---|---|---|---|
| Linux x86_64（manylinux_2_28 コンテナ、glibc 2.28） | dnf clang 22.1.8 + gcc-toolset-15 libstdc++ | 1091 s | 29 s | 806 ms |
| Linux aarch64（ubuntu-24.04-arm 上の manylinux_2_28_aarch64） | 同上 | 1099 s | 24 s | 664 ms |
| macOS arm64（macos-15） | Xcode 16.4 Apple clang 17 | 1052 s | 72 s | 1.1 s |
| macOS x86_64（macos-15-intel） | 同上 | 1390 s | 94 s | 1.16 s |
| Windows x64（windows-2025） | VS 18 同梱 clang-cl 22.1.3 | 約 1030 s（参考値） | 118 s | 930 ms |
| Windows arm64（windows-11-arm） | VS 18 同梱 clang-cl 22.1.3（ARM64） | 約 740 s（参考値） | 67 s | 663 ms |

- Windows で使う LLVM は VS 同梱のもの（`<VS>\VC\Tools\Llvm\x64` / `ARM64`）。`C:\Program Files\LLVM` は 20.1.8 で古い。
- Windows arm64 では `--config=windows_arm64`（upb の encoder.c だけ unwind tables を無効化。LLVM の ARM64 SEH unwind の不具合回避）。
- Linux では clang を絶対パス（`CC=/usr/bin/clang`）で呼ぶこと。PATH 経由だと組み込みヘッダの場所がずれて Bazel が止まる。
- パッチの改行は LF 固定（`.gitattributes`）。Windows runner は既定で CRLF に変換する。
- 公式 CLI（`mecari_analyze_main`）は manylinux_2_28（x86_64 / aarch64）でのみビルド・実行できた。
  macOS と Windows では gloop の fiber / thread / logger が pthread・ucontext・futex に依存するため作れない。
  公式 CLI との互換テストは Linux で行う。
