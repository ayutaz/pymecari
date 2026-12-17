# pymecari ロードマップ

pymecari は Google の [Mecari](https://github.com/google/mecari) を Python から使うための
**非公式**コミュニティバインディングです（Google 公式ではありません）。

このページは、何ができていて何が残っているかをまとめた状態表です。設計の詳細は [ARCHITECTURE.md](ARCHITECTURE.md)、
プラットフォームごとの検証状況は [PLATFORMS.md](PLATFORMS.md)、実測値は [BENCHMARKS.md](BENCHMARKS.md) にあります。
凡例: ✅ 検証済み / 🚧 検証中 / ❌ 非対応。

## 状態（2026-12-18 時点）

| フェーズ | 内容 | 状態 |
|---|---|---|
| 0 調査・設計 | 競合調査、方式決定、本ファイル | 完了 |
| 1 最小動作版 | C ABI、Bazel overlay、macOS/Linux でのビルド、単文推論 | 完了 |
| 2 Python API | Analyzer、構造化出力、モデル管理、バッチ、型、例外 | 完了（0.1.0 で公開） |
| 3 クロスプラットフォーム | Linux x86_64/arm64、macOS arm64/x86_64、Windows x86_64/arm64 の wheel | 完了（Windows arm64 のインストールテストのジョブはまだ試験扱い） |
| 4 品質・性能 | 公式 CLI との一致、OpenJTalk 比較、速度・メモリ、異常系 | 進行中（公式 CLI との一致は Linux x86_64 / aarch64 で達成。他のプラットフォームはゴールデンテストで間接的に確認） |
| 5 公開準備 | ドキュメント、リリースワークフロー、API サイト | 完了（0.1.0 を PyPI に公開。API サイトは main から GitHub Pages に公開） |
| 6 機能拡張 | ユーザー辞書、強制指定、補助モデル、量子化、piper-plus 統合、Unity | 一部完了（ユーザー辞書・強制指定・補助モデルは 0.2.0 に入る。検証の一部が残り 🚧） |
| 7 大規模前処理・性能 | ネイティブ一括 API、`analyze_iter`、展開済みモデルの mmap、`pymecari preprocess`、複数プロセス、推論の高速化 | 進行中（タスクごとの状態は [PERFORMANCE_PLAN.md](PERFORMANCE_PLAN.md)） |

### できていること

古い時期の根拠（CI 実行と日付）は、下の「[2. 作業記録](#2-作業記録)」にあります。その後の変更は
[CHANGELOG.md](../CHANGELOG.md) と [PERFORMANCE_PLAN.md](PERFORMANCE_PLAN.md) に記録しています。

- 0.1.0 を PyPI に公開した（2026-12-16、6 種類の wheel と sdist。手順は [RELEASING.md](RELEASING.md)）。
- 6 環境（linux-x86_64、linux-aarch64、macos-arm64、macos-x86_64、windows-x64、windows-arm64）で wheel をビルドし、
  Python 3.11〜3.15 と free-threaded 版 3.13t / 3.14t / 3.15t で、コンパイラの無い環境に wheel だけを入れる
  インストールテストが通る（[PLATFORMS.md](PLATFORMS.md)）。
- 公式 CLI との一致: Linux x86_64 / aarch64 で、4 モデルの `mcorpus` / `ltsv` がバイト単位で一致する。
  macOS / Windows は公式 CLI をビルドできない（gloop の fiber を使う）ため、ゴールデンテストで同じ出力になることを確かめている。
- Windows x64 でだけ出力が違った件を patches/0005 で直した。
- 速度・メモリ・精度（OpenJTalk 系との比較を含む）を実測し、[BENCHMARKS.md](BENCHMARKS.md) に載せた。
- 0.2.0 に入る機能（詳細は [CHANGELOG.md](../CHANGELOG.md)）:
  - C ABI v1 マイナー 1〜4（追加だけ）: 一括解析、読みだけの出力、コピーしないモデル読み込み、強制指定、補助モデル。
  - Python: `analyze_iter`、`*_batch`、展開済みモデルの mmap、`analyze_with`、`UserDictionary`、`PronAligner`。
  - `pymecari` コマンド（`preprocess` / `analyze` / `download` / `info`）: チェックポイントと再開、キャッシュ。
  - 推論の高速化（patches/0006、出力は変わらない）。

### 残っていること

- **0.2.0 の公開**と、その後の Colab でのノートブックの確認。
- **単文の速度**: 目標の −50% に対して −31%（`prons_pitch`、C++ の 1 スレッド）。PGO は未計測
  （[PERFORMANCE_PLAN.md](PERFORMANCE_PLAN.md) の S02）。
- **Windows arm64**: インストールテストは通っているが、ワークフロー上はまだ試験扱い（失敗しても実行全体は失敗にならない）。
- **実機・環境**: Raspberry Pi などの arm64 実機（今は QEMU だけ）、Apptainer、HPC / Slurm は未確認（[PLATFORMS.md](PLATFORMS.md)）。
- **ドキュメントの未検証箇所**: 各ドキュメントの `<!-- TODO(verify): ... -->`。
- **同梱ライセンス**: 静的リンクしている依存のライセンス文を wheel に同梱する作業が残っている（[THIRD_PARTY_NOTICES.md](../THIRD_PARTY_NOTICES.md)）。

### 将来

- モデルの量子化。上流の README（`third_party/mecari/README.md`）によると、配布モデルは 8 ビットのコードブックに量子化済みで、絶対値の小さい重みの 25% を刈り込んである。これ以上の圧縮は出力が変わるので未着手。
- piper-plus への統合（G2P 補助関数は [PIPER_PLUS.md](PIPER_PLUS.md)）。
- 同じ C ABI を使う他言語バインディング（Rust、Go、C# / Unity）。必要な変更は [PERFORMANCE_PLAN.md](PERFORMANCE_PLAN.md) §6。
- 上流への報告: patches/0005（subako_nlp の評価順依存）と 0006（特徴量検索のキャッシュ）は上流に未報告・未提案（報告文は人間に渡す。[patches/README.md](../patches/README.md)）。

## 1. 設計の取り決め

決めたことだけを短く並べます。理由と詳細は [ARCHITECTURE.md](ARCHITECTURE.md) を参照してください。
モジュール間の Python の契約は [design/python_api_contract.md](design/python_api_contract.md)、
アクセント情報の意味は [design/accent_semantics.md](design/accent_semantics.md)、
Windows 対応の調査は [design/windows.md](design/windows.md) にあります。

### 1.1 バインディング: 共通 C ABI + ctypes

- C ABI（`native/include/pymecari/mecari_capi.h`）を ctypes で呼ぶ。pybind11 / nanobind / Python C API 直書きは採らない。
- Python ABI に依存しないので、1 プラットフォームにつき `py3-none-<platform>` の wheel 1 本で 3.11〜3.15 と
  free-threaded 版（3.13t / 3.14t / 3.15t）を賄う（インストールテストで確認済み。[PLATFORMS.md](PLATFORMS.md)）。
  同じ .so/.dll/.dylib を Rust/Go/C# から使える。
- ctypes は呼び出し中に GIL を解放する。
- 境界を越えるデータは JSON（C++ 側で生成、Python 側は `json.loads`）。実測では、1 文あたり JSON デコードが約 91 µs、
  結果の dataclass の構築が 194〜258 µs（[PERFORMANCE_PROFILE.md](PERFORMANCE_PROFILE.md) §2.2）。
  読みだけなら JSON を介さない出力（`output="pron"`、`*_batch`）を使える（pymecari 0.2.0 以降）。
- 比較表は [ARCHITECTURE.md §2](ARCHITECTURE.md#2-ctypes-binding)。

### 1.2 ビルド: 上流ツリーの中で Bazel を動かす（overlay）

- Bzlmod では `git_override` / `single_version_override` は root module でしか効かない。上流の MODULE.bazel は
  abseil / gloop / subako_nlp / tcmalloc などを override に頼っているので、上流を依存モジュールにせず、上流ツリーの中でビルドする。
- 手順（入口は `scripts/build_native.py`、詳細は [ARCHITECTURE.md §5](ARCHITECTURE.md#5-overlay-build)）:
  1. `third_party/mecari`（git submodule、固定 SHA）を `git archive` で `build/ws/` に展開する。
  2. `patches/*.patch` を名前順に当てる（移植に必要な最小限の修正。[patches/README.md](../patches/README.md)）。
  3. `native/` を `build/ws/pymecari_native/` にコピーする（上流ツリーの中の 1 パッケージになる）。
  4. `build/ws` で `bazelisk build --config=opt //pymecari_native:mecari_capi` を実行する。上流の `.bazelrc` と MODULE.bazel の override がそのまま効く。
  5. 生成物を `src/pymecari/_lib/` にコピーする。
- 使い方: `python scripts/build_native.py [--config opt] [--with-cli] [--out-dir src/pymecari/_lib] [--bazel bazelisk]`
  （全オプションは [BUILDING.md](BUILDING.md)）。
- `--with-cli` は公式 CLI `//mecari:mecari_analyze_main` もビルドし、`build/bin/mecari_analyze_main[.exe]` に置く（互換テスト用）。
  ビルドできるのは Linux だけ。
- 共有ライブラリ名: Linux `libmecari_capi.so`、macOS `libmecari_capi.dylib`、Windows `mecari_capi.dll`。
- 環境変数 `PYMECARI_BAZEL_DISK_CACHE` を設定すると `--disk_cache` に渡す（CI キャッシュ用）。
- 固定する上流コミット: `8c688b865ea15adec1c7d8a7454d5dee6aa8ea95`（2026-12-14、着手時点の main 最新。`native/UPSTREAM_COMMIT`）。
- Bazel は上流 CI に合わせて 9.x（`.bazelversion` を `build/ws` に書き出す）。

### 1.3 ネイティブ層

- `native/include/pymecari/mecari_capi.h` が契約。互換性のない変更（ヘッダか JSON スキーマ）では ABI バージョンを上げる。
- `native/src/engine.{h,cc}` は web demo の `MecariWebDemoEngine` を参考にした、推論専用の最小エンジン。
  - XZ 展開（出力上限と decoder memlimit つき）、8 バイト境界に揃えたバッファへのコピー、FlatBuffers の Verifier、必須テーブルの検証。
  - `JapaneseAnalyzerLinear` / `JapaneseAnalyzerLinearPronOnly` の振り分け。
  - lattice の debug モードと可視化 JSON は使わない。
  - `japanese_analyzer_file_loader.h` は使わない（本番利用は非推奨と明記されているため）。読み込みはメモリ上のバイト列 + 検証で行う。
- ICU データは上流 web demo と同じ方式で、必要な部分だけをライブラリに埋め込む（ファイルシステムや OS の ICU を参照しない）。
- 例外は使わない。不正入力（不正 UTF-8 など）は弾いて、`absl::Status` をステータスコードとメッセージに変換する。stdout/stderr に書かない。
- シンボルは `mecari_*` だけを公開する（`-fvisibility=hidden`、Linux は version script、macOS は exported symbols list、
  Windows は dllexport + `.def`）。ICU / abseil などの依存と C++ ランタイムは静的リンクする。
- 関数の一覧（ABI v1 マイナー 0〜4）は [ARCHITECTURE.md §3](ARCHITECTURE.md#3-c-abi)。

### 1.4 Python パッケージ

- パッケージ構成は [ARCHITECTURE.md §1](ARCHITECTURE.md#1-python-package)。
- import 時にネットワーク通信をしない。初回推論時か `pymecari.download_model()` で取得する。
- キャッシュ: `PYMECARI_CACHE_DIR` > `$XDG_CACHE_HOME/pymecari` > `~/.cache/pymecari`（Windows は `%LOCALAPPDATA%\pymecari\Cache`）。
  `<cache>/models/models-20261212/<file>`。
- `PYMECARI_OFFLINE=1` のときはダウンロードせず、無ければ `ModelNotFoundError` にする。
- ネイティブライブラリは `_lib/` から探す。`PYMECARI_NATIVE_LIB` で上書きできる。
- 文字位置: Python の `str` のインデックス（`start`/`end`）と UTF-8 バイト（`byte_start`/`byte_end`）を別のフィールドで持つ。
- Mecari は品詞推定器ではないので、品詞・原形を出す機能は足さない。

### 1.5 wheel

- setuptools + `bdist_wheel` のタグ上書きで `py3-none-<platform>` を付ける（pure Python と誤認させない）。
- Linux: 固定した manylinux_2_28 コンテナでビルドし auditwheel を通す。macOS: delocate。
  全プラットフォームで `scripts/ci/check_native_deps.py` が依存ライブラリと公開シンボルを検査する（Windows は `dumpbin /dependents`）。
- 1 プラットフォームにつき wheel 1 本。インストールテストは Python 3.11〜3.15 と 3.13t / 3.14t / 3.15t の各環境で行う
  （3.16 の先行版は参考ジョブ）。Linux は別ジョブ、macOS / Windows は wheel をビルドした runner で続けて行う（PR #6 から）。

## 2. 作業記録

0.1.0 までの各フェーズの結果（CI の URL、実測値、その時点の未解決の課題）の記録です。これ以降は追記せず、
[CHANGELOG.md](../CHANGELOG.md) と [PERFORMANCE_PLAN.md](PERFORMANCE_PLAN.md) に記録します。

### 2026-12-15（commit `879bfaf`、PR #1 で `main` にマージ）

- フェーズ 1・3: [Build wheels の実行 49481571125](https://github.com/ayutaz/pymecari/actions/runs/49481571125) で 6 環境
  （linux-x86_64、linux-aarch64、macos-arm64、macos-x86_64、windows-x64、windows-arm64）の wheel のビルドが成功。
  windows-arm64 を除く 5 環境 × Python 3.11〜3.14 の 20 件で、コンパイラの無い環境に wheel だけを入れるインストールテスト
  （integration 495 件 passed、skip 0）が成功。
  [CI の実行 49481571287](https://github.com/ayutaz/pymecari/actions/runs/49481571287)（lint、mypy、unit 3.11〜3.14、Linux ネイティブ + gtest、integration、オフライン）も成功。
- フェーズ 4: [Benchmark の実行 49481571197](https://github.com/ayutaz/pymecari/actions/runs/49481571197) で、
  Linux x86_64 / macOS arm64 / Windows x64 の速度・メモリ・精度（OpenJTalk 系との比較を含む）を実測し、[BENCHMARKS.md](BENCHMARKS.md) に載せた。
- フェーズ 4（PR #2、commit `9c15783`）: [Compatibility の実行 49510446754](https://github.com/ayutaz/pymecari/actions/runs/49510446754) で、Linux x86_64 の公式 CLI と
  4 モデル × 379 件の `mcorpus` / `ltsv` がバイト単位で一致。以前の失敗は、比較用にコピーした CLI に ICU データを探す
  runfiles が無く、毎回 SIGSEGV で落ちていたため。
- Windows x64 の `prons` で JSUT の 1 文だけ Linux / macOS と違う結果になった件は、上流 subako_nlp の関数引数の評価順への依存
  （Windows でだけ辞書エントリを誤読）が原因。patches/0005 で修正し、[probe の実行 49516968925](https://github.com/ayutaz/pymecari/actions/runs/49516968925) で 3 環境の一致を確認。
- 未解決（この時点）: windows-arm64 はインストールテストをしていない。free-threaded 版の Python は未テスト。

### 2026-12-16（PR #6、commit `23163a7`）

- フェーズ 3: macOS と Windows の wheel ジョブの最後でインストールテストを流すようにした。
  [Build wheels の実行 49697610921](https://github.com/ayutaz/pymecari/actions/runs/49697610921) で、windows-arm64 の
  Python 3.11 / 3.12 / 3.13 / 3.14 のインストールテストが通った（各版 504 passed、ゴールデンテストを含む）。
  このジョブはワークフロー上まだ試験扱い（失敗しても実行全体は失敗にならない）。
- 未解決: free-threaded 版の Python は未テスト。

## 3. 背景: 既存実装の調査（2026-12-15）

| 実装 | 方式 | 配布 | 対応 OS | 機能 |
|---|---|---|---|---|
| prj-beatrice/pymecari-readings | CPython Limited API 拡張。Bazel。モデルを `.incbin` で埋め込み | GitHub Releases のみ（PyPI なし） | Linux x86_64 のみ | readings モデル固定。文全体の読みと未知語のみ |
| nmori/mecari-csharp | C# への全面再移植（ネイティブを呼ばない） | なし | .NET（OS の ICU を P/Invoke） | 7 モデル。ICU 版の差による出力差あり |
| kofuk/mecari-go | 上流を WASM 化し wazero で実行 | Go module | Linux（他は未検証） | トークン・発音パート・アクセント・オフセット |
| Sincromisor ほか | 常駐 C++ ワーカー / Node + WASM を subprocess | アプリ内部 | Linux / Docker | 用途限定 |

調査時点で、PyPI には `mecari` / `pymecari` を含め Mecari 関連パッケージは存在しなかった（名前は空き）。

pymecari の差別化:

- 公式 C++ コアをそのままインプロセスで呼ぶ（再実装しない、subprocess を使わない）。
- 共通 C ABI（`native/include/pymecari/mecari_capi.h`）を持ち、Rust / Go / C# (Unity) へ展開できる。
- 公式 4 モデル（readings / readings_pitch / prons / prons_pitch）を切り替え可能。自動ダウンロード、SHA256 検証、キャッシュ、オフライン動作。
- 構造化出力（トークン、発音パート、アクセント核、句境界、元テキストと正規化後テキストの文字・バイト位置）。
- Linux / macOS / Windows 向け wheel を GitHub Actions で生成・検証。
- 上流と同じ ICU を静的リンクするため、OS の ICU 版の違いで出力が変わらない。
