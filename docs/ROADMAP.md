# pymecari ロードマップと設計の取り決め

pymecari は Google の [Mecari](https://github.com/google/mecari) を Python から使うための
**非公式**コミュニティバインディングです（Google 公式ではありません）。

## 0. 調査結果（2026-12-15）

| 実装 | 方式 | 配布 | 対応 OS | 機能 |
|---|---|---|---|---|
| prj-beatrice/pymecari-readings | CPython Limited API 拡張。Bazel。モデルを `.incbin` で埋め込み | GitHub Releases のみ（PyPI なし） | Linux x86_64 のみ | readings モデル固定。文全体の読みと未知語のみ |
| nmori/mecari-csharp | C# への全面再移植（ネイティブを呼ばない） | なし | .NET（OS の ICU を P/Invoke） | 7 モデル。ICU 版の差による出力差あり |
| kofuk/mecari-go | 上流を WASM 化し wazero で実行 | Go module | Linux（他は未検証） | トークン・発音パート・アクセント・オフセット |
| Sincromisor ほか | 常駐 C++ ワーカー / Node + WASM を subprocess | アプリ内部 | Linux / Docker | 用途限定 |

PyPI には `mecari` / `pymecari` を含め Mecari 関連パッケージは存在しない（名前は空き）。

**pymecari の差別化**

- 公式 C++ コアをそのままインプロセスで呼ぶ（再実装しない、subprocess を使わない）。
- 共通 C ABI（`native/include/pymecari/mecari_capi.h`）を持ち、Rust / Go / C# (Unity) へ展開できる。
- 公式 4 モデル（readings / readings_pitch / prons / prons_pitch）を切り替え可能。自動ダウンロード、SHA256 検証、キャッシュ、オフライン動作。
- 構造化出力（トークン、発音パート、アクセント核、句境界、元テキストと正規化後テキストの文字・バイト位置）。
- Linux / macOS / Windows 向け wheel を GitHub Actions で生成・検証。
- 上流と同じ ICU を静的リンクするため、OS の ICU 版の違いで出力が変わらない。

## 1. 採用した方式

### 1.1 バインディング: 共通 C ABI + ctypes

| 方式 | 判断 |
|---|---|
| **C ABI + ctypes（採用）** | Python ABI に依存しないので、1 プラットフォームにつき `py3-none-<platform>` の wheel 1 本で 3.11〜3.14（free-threaded を含む）を賄える。同じ .so/.dll/.dylib を Rust/Go/C# から使える。ctypes は呼び出し中に GIL を解放する。 |
| pybind11 / nanobind | Python バージョンごとの wheel が必要（nanobind は stable ABI に対応するが 3.12 以上）。C++ 例外前提の設計が多く、`-fno-exceptions` の上流と組み合わせにくい。他言語に再利用できない。 |
| Python C API 直書き | 保守コストが高く、他言語に再利用できない。 |

境界を越えるデータは JSON（C++ 側で生成、Python 側は `json.loads`）。1 文あたり数十 µs 程度で、推論時間に比べて小さい。

### 1.2 ビルド: 上流を独立した Bazel workspace として組み立てる

Bzlmod では、依存モジュール側の `git_override` / `single_version_override` は root module でしか効かない。
上流の MODULE.bazel は abseil / gloop / subako_nlp / tcmalloc を override に頼っているので、上流を依存モジュールにすると再現性が崩れる。
そのため次の手順にする。

1. `third_party/mecari`（git submodule、固定 SHA）を `git archive` で `build/ws/` に展開する。
2. `patches/*.patch` を順に当てる（Windows などに必要な最小限の修正）。
3. `native/` を `build/ws/pymecari_native/` にコピーする（上流ツリーの中の 1 パッケージになる）。
4. `build/ws` で `bazelisk build -c opt //pymecari_native:mecari_capi` を実行する。上流の `.bazelrc` と MODULE.bazel の override がそのまま効く。
5. 生成物を `src/pymecari/_lib/` にコピーする。

入口は `scripts/build_native.py`。

```
python scripts/build_native.py [--config opt] [--with-cli] [--out-dir src/pymecari/_lib] [--bazel bazelisk]
```

- `--with-cli` は公式 CLI `//mecari:mecari_analyze_main` もビルドし、`build/bin/mecari_analyze_main[.exe]` に置く（互換テスト用）。
- 共有ライブラリ名: Linux `libmecari_capi.so`、macOS `libmecari_capi.dylib`、Windows `mecari_capi.dll`。
- 環境変数 `PYMECARI_BAZEL_DISK_CACHE` を設定すると `--disk_cache` に渡す（CI キャッシュ用）。

固定する上流コミット: `8c688b865ea15adec1c7d8a7454d5dee6aa8ea95`（2026-12-14、着手時点の main 最新）。
Bazel は上流 CI に合わせて 9.x（`.bazelversion` を `build/ws` に書き出す）。

### 1.3 ネイティブ層

- `native/include/pymecari/mecari_capi.h`: 契約。変更するときは ABI バージョンを上げる。
- `native/src/engine.{h,cc}`: web demo の `MecariWebDemoEngine` を参考にした、推論専用の最小エンジン。
  - XZ 展開（出力上限と decoder memlimit つき）、8 バイト境界に揃えたバッファへのコピー、FlatBuffers の Verifier、必須テーブルの検証。
  - `JapaneseAnalyzerLinear` / `JapaneseAnalyzerLinearPronOnly` の振り分け。
  - lattice の debug モードと可視化 JSON は使わない。
  - `japanese_analyzer_file_loader.h` は使わない（本番利用は非推奨と明記されているため）。読み込みはメモリ上のバイト列 + 検証で行う。
- ICU データは上流 web demo と同じ方式で、必要な部分だけをライブラリに埋め込む（ファイルシステムや OS の ICU を参照しない）。
- 例外は使わない。不正入力（不正 UTF-8 など）は C ABI の入口で弾き、`absl::Status` をステータスコードとメッセージに変換する。
- シンボルは `mecari_*` だけを公開する（`-fvisibility=hidden`、Linux は version script、Windows は dllexport）。libc++ / ICU / abseil は静的リンクする。

### 1.4 Python パッケージ

```
src/pymecari/
  __init__.py      # 公開 API（reading, pronunciation, accent, g2p, analyze, Analyzer, download_model, ...）
  _native.py       # ctypes ローダ（_lib/ から .so/.dll/.dylib を探す。PYMECARI_NATIVE_LIB で上書き可）
  analyzer.py      # Analyzer クラス（with 文、analyze_batch(num_threads=)、close()）
  models.py        # モデル定義・ダウンロード・SHA256 検証・キャッシュ・ファイルロック
  types.py         # dataclass（AnalysisResult, Token, PronPart, AccentPhrase, Mora ...）
  phonemes.py      # かな → 音素、piper-plus 向け韻律記号（g2p）
  errors.py        # 例外階層
  _lib/            # ビルド済みネイティブライブラリ（git 管理外）
  py.typed
```

- import 時にネットワーク通信をしない。初回推論時か `pymecari.download_model()` で取得する。
- キャッシュ: `PYMECARI_CACHE_DIR` > `$XDG_CACHE_HOME/pymecari` > `~/.cache/pymecari`（Windows は `%LOCALAPPDATA%\pymecari\Cache`）。
  `<cache>/models/models-20261212/<file>`。
- `PYMECARI_OFFLINE=1` のときはダウンロードせず、無ければ `ModelNotFoundError` にする。
- 文字位置: Python の `str` のインデックス（`start`/`end`）と UTF-8 バイト（`byte_start`/`byte_end`）を別のフィールドで持つ。

### 1.5 wheel

- setuptools + `bdist_wheel` のタグ上書きで `py3-none-<platform>` を付ける（pure Python と誤認させない）。
- Linux: manylinux コンテナ（cibuildwheel）でビルドし auditwheel を通す。macOS: delocate。Windows: `dumpbin /dependents` 相当の検査。
- 1 プラットフォームにつき wheel 1 本。インストールテストは別ジョブで 3.11 / 3.12 / 3.13 / 3.14 の各環境で行う。

## 2. フェーズ

| フェーズ | 内容 | 状態 |
|---|---|---|
| 0 調査・設計 | 競合調査、方式決定、本ファイル | 完了 |
| 1 最小動作版 | C ABI、Bazel overlay、macOS/Linux でのビルド、単文推論 | 完了 |
| 2 Python API | Analyzer、構造化出力、モデル管理、バッチ、型、例外 | 進行中 |
| 3 クロスプラットフォーム | Linux x86_64/arm64、macOS arm64/x86_64、Windows x86_64 の wheel | 完了（Windows arm64 は wheel のビルドのみ） |
| 4 品質・性能 | 公式 CLI との一致、OpenJTalk 比較、速度・メモリ、異常系 | 進行中（公式 CLI との一致は Linux x86_64 で達成。プラットフォーム間の差を調査中） |
| 5 公開準備 | ドキュメント、リリースワークフロー、TestPyPI | 未着手 |
| 6 将来 | ユーザー辞書、強制指定、量子化、piper-plus 統合、Unity | 範囲外 |

各フェーズの結果（CI の URL、実測値、未解決の課題）はこの下に追記していく。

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
- 未解決:windows-arm64 はインストールテストをしていない。free-threaded 版の Python は未テスト。
