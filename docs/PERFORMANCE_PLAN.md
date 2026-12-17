# 性能改善・大規模処理対応の計画とタスク管理

pymecari（Google Mecari の**非公式**コミュニティ Python バインディング）を、数百万〜数億文の
前処理に使える高スループット・省メモリなライブラリにするための計画と、各タスクの状態を管理する文書です。

- 実測値は [PERFORMANCE_PROFILE.md](PERFORMANCE_PROFILE.md)（プロファイル）と [BENCHMARKS.md](BENCHMARKS.md)（比較用の公開値）に置く。
- 凡例: ✅ 検証済み / 🚧 作業中・検証中 / ⏸ 未着手 / ❌ 不採用（理由を記録）。
- 数値は実測値だけを書く。測っていないものを「速くなった」「対応済み」と書かない。

## 0. 現状調査（Phase 0、2026-12-17）

### 0.1 リポジトリとブランチ

| 項目 | 状態（2026-12-17 時点） |
|---|---|
| `main` / `develop` | `main` = `67c351f`（PR #17 のマージ）。`develop` と内容（ツリー）は同一 |
| PyPI | 0.1.0 を公開済み |
| v0.1.1 | タグ `v0.1.1` は push 済みだが **Release ワークフローは失敗**（run 49817156382）。macOS arm64 の wheel ジョブが手動キャンセルされ、`Build wheels OK` が `abandoned` で落ちたため。PyPI には未公開 |
| 作業ブランチ | `perf/phase0-1-baseline`（`develop` から。この文書と計測ツール） |
| AGENTS.md | 存在しない（CLAUDE.md のみ） |

### 0.2 オープン中の PR（すべて `develop` 向け、2026-12-16 作成）

| PR | 内容 | CI の状態 | この作業との関係 |
|---|---|---|---|
| #13 `ci/benchmark-reuse-wheels` | ベンチマークで wheel を作り直さない。`build-wheels.yml` の matrix を `select` ジョブの JSON に移し、`inputs.wheels` で絞り込めるようにする | 最新の実行はキャンセル（手動）。`Build wheels OK` は失敗扱い | **`build-wheels.yml` の matrix 構造を作り替える**。musllinux の追加（P03）や Python 版の追加はこの PR と同じ箇所を触るので、#13 の扱いが決まるまで CI の変更を入れない |
| #14 `fix/linux-static-libstdcxx` | Linux で libstdc++ / libgcc を実際に静的リンクする（`native/BUILD`、`ci.yml`、検査スクリプト） | 以前の実行（run 49805999157 ほか）は成功。最新の実行はキャンセル | `native/BUILD` を触る。計測ツールのターゲットは `native/tools/BUILD` に分けて競合を避けた |
| #18 `ci/skip-docs-only` | Markdown / docs だけの変更で CI と wheel ビルドを動かさない | 最新の実行はキャンセル | `ci.yml` / `build-wheels.yml` の `paths` を触る。docs だけの PR の CI 負荷を減らすので、この作業の文書 PR にも効く |

3 本とも `develop` と機械的な競合はない（`git merge-tree` で確認）。CI のキャンセルはすべてリポジトリのオーナーによる手動キャンセル。

### 0.3 実装の現状（コードを読んで確認したこと）

| 対象 | 現状 | 課題 |
|---|---|---|
| モデル読み込み（`engine.cc` `Engine::Create`） | `.bin.xz` を `std::string` に全展開 → 8 バイト境界のバッファへ**もう一度コピー** → Verifier → `Owned*Resources::BuildFromRoot` | 展開とコピーで一時的に展開後サイズ（16.5〜28.1 MiB）の 2 倍を確保する。Python 側でもファイル全体を `bytes` で読み、`bytes(data)` でさらにコピーしている（`_native.py` の `NativeEngine.__init__`）。mmap なし |
| 推論（`Engine::AnalyzeJson`） | UTF-8 検証 → `NormalizeAndRewrite`（`icu::Edits`）→ `Analyze` → `PredictAccents` → トークン抽出 → JSON | 1 回ごとに lattice・文字列・vector を新規確保。読みだけ欲しい用途でも全トークン情報と JSON を作る |
| C ABI | 1 文ずつの `mecari_engine_analyze_json`（JSON）。バッチ・ストリーミング・中断の API はない | ABI v1。追加 API は ABI 互換に足せる（関数を足すだけなら既存の利用者は壊れない） |
| Python バッチ（`Analyzer.analyze_batch`） | `list(texts)` で入力を全部保持 → `ThreadPoolExecutor.map` → 結果を全部 `list` で返す | 入力件数に比例してメモリが増える。スレッドごとに ctypes 呼び出し + `json.loads` + dataclass 構築があり、GIL を取り合う |
| 軽量 API（`reading` / `g2p` ほか） | どれも内部で `analyze()` の完全な結果を作ってから一部を返す | 不要な dataclass・オフセット変換・モーラ分割をしている |
| ユーザー辞書・読みの強制指定 | なし（→ マイナー 3 で追加） | 上流の lattice 構造の調査が必要（A01/A02） |
| ベンチマーク（`benchmarks/`） | 単文 p50/p95/p99、`analyze_batch` 1〜8 スレッド、初期化、RSS、OpenJTalk 系との比較、精度 | 段階別の内訳、大規模（10^5〜10^7 文）、CPU 使用率、定常 RSS、長時間稼働がない |

### 0.4 事前に報告されていた値の扱い

依頼時に示された値（Linux x86_64 の p50 0.315 ms / 0.767 ms、初期化 874 ms、RSS 77.7 MiB など）は
[BENCHMARKS.md](BENCHMARKS.md) の CI の値（GitHub-hosted runner、1 回の実行）です。runner の CPU は実行ごとに変わるため、
**改善の基準にはしない**。基準は §2 の同一マシン・同一条件のベースラインとする。

## 1. 進め方

| Phase | 内容 | 状態 |
|---|---|---|
| 0 | 現状調査・未実装項目の確認・計画（この文書） | ✅ |
| 1 | ベースライン測定・プロファイリング・メモリ分析 | ✅ |
| 2 | C++ 推論・マルチスレッド・モデルロードの最適化 | 🚧 S03 / S05〜S09 は ✅。S02（PGO は未計測）と S04 が残り |
| 3 | マルチプロセス・ストリーミング・大規模データ処理 | 🚧 S10 / S13 は ✅。S11・S12 が残り（24 時間試験は対象外） |
| 4 | 機能拡張（ユーザー辞書、CLI）・品質改善 | 🚧 A06 / A11 は ✅。ほかは実装済みで検証中、または未着手 |
| 5 | デモ・ドキュメント・公開準備 | 🚧 例・ノートブック・API サイトは作成済み。Pages の公開と次のリリースは未実施 |

§0 の表（ブランチ・PR の状態）は着手時の記録で、その後は更新していない。

### 1.1 計測の約束

- **同じマシンで変更前後を交互に**（A B A B …）測り、中央値とばらつき（最小〜最大）を出す。
  変更前のライブラリは `PYMECARI_NATIVE_LIB` で切り替える。
- 出力を変えない最適化は、変更前後で**出力の完全一致**を確かめる（ゴールデンテスト 4 モデル × 391 文、
  公式 CLI 比較、合成コーパス 10 万文の JSON をバイト比較）。
- GitHub-hosted runner の値は傾向の確認だけに使い、小さな差で採否を決めない。
- 環境情報（OS、CPU、コア数、メモリ、Python、コンパイラ、ビルドフラグ、pymecari と上流の SHA、
  モデルの版と SHA256、コーパスの版と SHA256）を結果の JSON に残す。

### 1.2 計測環境

| 名前 | 内容 |
|---|---|
| `local-win` | AMD Ryzen 9 5900X（12 コア / 24 スレッド）、64 GiB、Windows 11 Education 23H2（10.0.22631）、clang-cl（Visual Studio 18 同梱） |
| `local-wsl` | 同じマシンの WSL2 Ubuntu 24.04.3（カーネル 6.18.58.1-microsoft-standard-WSL2、24 論理 CPU、メモリ 31 GiB 割り当て）、Ubuntu clang 18.1.3、perf（linux-tools 6.8.0-155） |

## 2. タスク一覧

各タスクの詳細（調査結果・実装・測定・テスト・変更ファイル・採否・残課題）は §3 以降に追記する。

### 優先度 S（性能）

| ID | 内容 | 状態 | 依存 |
|---|---|---|---|
| S01 | プロファイリング（段階別の内訳、perf） | ✅ Python 側の内訳とスレッドスケーリング（PERFORMANCE_PROFILE.md §2）、C++ の段階別の内訳と perf（§5.1）を実測。推論の時間の約 6 割は、特徴量の fingerprint から番号への検索（gloop の Elias-Fano） | — |
| S02 | C++ 推論の高速化（O3 / LTO / PGO / 確保の削減 / バッファ再利用） | 🚧 `-O3` / `-march=x86-64-v3` / ThinLTO を同条件でビルドして A/B。出力は 4 通りとも一致、速度は `-O3`・v3 で差なし、ThinLTO は中央値 +3.9%（WSL、6 往復）で採用見送り（[PERFORMANCE_PROFILE.md](PERFORMANCE_PROFILE.md) §5）。特徴量検索の結果の共有キャッシュと 1 回で済む検索（`patches/0006`）で、1 スレッドは `prons_pitch` −31%、`prons` −28%、Python の `analyze()` は `prons_pitch` で平均 −28%、一括処理は 24 スレッドで +32%（出力は完全一致、§5.1）。単文 −50% には未達。PGO と確保の削減は未着手 | S01 |
| S03 | ネイティブバッチ API（C++ 側のスレッドプール） | ✅ `mecari_engine_analyze_batch`（PR #19 で develop に統合、gtest・6 プラットフォームの wheel テスト） | S01, S08 |
| S04 | マルチスレッド性能の最大化（1〜32 スレッド、既定値の設計） | 🚧 1〜32 スレッドを実測（PERFORMANCE_PROFILE.md）。既定は使える CPU 数（affinity・cgroup・`PYMECARI_NUM_THREADS`） | S03 |
| S05 | mmap によるモデルロード | ✅ PR #20 で develop に統合。WSL・Windows で 4 モデルの出力一致（CI の Windows x64 / arm64 でも mmap のテストが通過） | S06 |
| S06 | 初期化の高速化（展開済み .bin のキャッシュ、コピー削減） | ✅ `prons_pitch` の初期化 813 / 835 ms → 66 / 71 ms（WSL）、910 / 1,410 → 224 / 192 ms（Windows）（[MEMORY_OPTIMIZATION.md](MEMORY_OPTIMIZATION.md)） | S01 |
| S07 | モデルメモリの共有（同一プロセス・複数プロセス） | ✅ 8 プロセスの PSS 合計 −62%（WSL）、USS 合計 −59%（Windows）、単一プロセスのピーク −51% / −44% | S05 |
| S08 | JSON 処理の高速化（最小 JSON / バイナリ / 構造体） | ✅ compact JSON（PR #19）。従来の JSON は変更前とバイト単位で一致 | S01 |
| S09 | 用途別の軽量 API（reading / pronunciation / accent / g2p と各 batch） | ✅ pron 出力と `*_batch`（PR #19） | S08 |
| S10 | ストリーミングバッチ（`analyze_iter`、有界キュー、順序保持） | ✅ `analyze_iter`（PR #19） | S03 |
| S11 | マルチプロセスの最適化（fork / spawn / forkserver、モデル共有） | 🚧 K プロセス × T スレッドを実測（[DATASET_PREPROCESSING.md](DATASET_PREPROCESSING.md) §4、`benchmarks/bench_multiprocess.py`）。全結果は 4×6 で 3,161 件/秒（1×24 の +36%）。分け方の手順を文書化 | S05, S07 |
| S12 | 大規模データセットのベンチマーク（10^3〜10^7 文） | 🚧 100 万文（1 プロセス、366.5 s、最大 RSS 144 MiB）と 1,000 万文（4 プロセス、3,866 s、各プロセスの最大 RSS 約 100 MiB）を `pymecari preprocess` で処理し、エラー 0（WSL、[DATASET_PREPROCESSING.md](DATASET_PREPROCESSING.md) §4.0）。他の CPU・OS は未計測 | S01 |
| S13 | 長時間稼働・メモリ安定性（ASan / LSan / UBSan / TSan、24 時間試験） | ✅ gtest（バッチ API・NO_COPY・4 モデルを含む 26 件）が ASan / UBSan / TSan で通過、警告 0（WSL、clang 18）。`patches/0006` 入りでは 37 件が TSan（警告 0）と ASan（エラー 0）で通過（PERFORMANCE_PROFILE.md §5.1）。連続稼働は約 2 時間 14 分まで確認（8,069 秒、1,383 万文、エラー 0、出力ハッシュ 69/69 一致、RSS は 30 分以降 139〜141 MiB で横ばい。実行環境のメモリ不足で停止。[PERFORMANCE_PROFILE.md](PERFORMANCE_PROFILE.md) §6）。24 時間試験は、メンテナが不要と判断したため対象外（2026-12-17） | S03, S10 |

### 優先度 A（機能・品質）

| ID | 内容 | 状態 |
|---|---|---|
| A01 | ユーザー辞書 | 🚧 `UserDictionary`（表層 → 読み［→ アクセント型］、TSV 読み込み、左優先・最長一致）を A02 の制約として適用。`analyze_with(dictionary=...)` と CLI の `--user-dict`（一致した文だけ解析し直す）。辞書を lattice に足す方式（追加の語に学習済みの重みがない）は採らなかった |
| A02 | 読み・アクセントの強制指定 | 🚧 C ABI マイナー 3（`mecari_engine_analyze_markup` / `_corpus`）と `Analyzer.analyze_with`。全トークンに読みを付けた mcorpus 記法を制約付きで解析する。公式 CLI（`--apply_markup_constraints`、`--ignore_markup_pitch_accent` の有無）と 4 モデル × mcorpus / LTSV でバイト一致（WSL、テスト文から作った 407〜779 行）。ランダム入力 3 シード × 6,000 文 × 2 モデルで想定外の例外 0 |
| A03 | `mecari_pron_aligner.bin` 対応 | 🚧 C ABI マイナー 4（`mecari_pron_aligner_*`）と `pymecari.PronAligner`（`align`、`to_pron`）。モデルは初回に取得し SHA256 を検証。gtest と結合テストで、上流 README の例（`千温の`、`武井`、`女王`）と同じ出力を確認（WSL） |
| A04 | 不正入力・長文・特殊文字への対応強化 | 🚧 シード固定のランダム入力テストを追加（`tests/integration/test_random_inputs.py`）。NUL・制御文字・非文字・私用領域・絵文字・結合文字などを含む。WSL では 3 シード × 2 万件 × 4 モデルで例外 0、不変条件と、一括・ストリーミング・単発の出力の一致を確認 |
| A05 | 処理中断・エラーからの復旧 | 🚧 CLI のチェックポイントと `--resume`、SIGINT / SIGTERM / SIGKILL からの再開を実測（出力はバイト単位で一致） |
| A06 | JSONL / TSV / CSV 一括変換 CLI（`pymecari preprocess`） | ✅ `pymecari preprocess` / `analyze` / `download` / `info`（PR #21） |
| A07 | Hugging Face Datasets 連携サンプル | 🚧 `examples/hf_datasets.py`（`Dataset.map(batched=True)`、`--num-proc`）と、ノートブックの Datasets のセル。2026-12-17 の develop で、2,000 行を 2 プロセスで処理して parquet に書けることを確認（WSL、Python 3.12、datasets）。CI では動かしていない |
| A08 | 処理済みデータのキャッシュ | 🚧 `pymecari preprocess --cache FILE`（SQLite、文の SHA-256 と結果に影響する設定をキーにする）。WSL で 15 万行（うち 5 万行が重複）を `pron` と `pron,accent,tokens,prosody` で処理し、キャッシュなし・初回・2 回目の出力がバイト単位で一致することを確認。速度（30 万行、異なる文は 120,819 件、8 スレッド、3 回の中央値、WSL）: `--fields pron` はキャッシュなし 118 秒、初回 72 秒、2 回目（全件ヒット）5.0 秒。`pron,accent,tokens,prosody` は 289 秒、364 秒、185 秒（[DATASET_PREPROCESSING.md](DATASET_PREPROCESSING.md)） |
| A09 | 未知文に対する精度評価の拡充 | 🚧 JSUT basic5000 と自作の hard_readings で、読みとアクセントを評価済み（[BENCHMARKS.md](BENCHMARKS.md)）。学習データと重ならない評価セットの追加は未着手 |
| A10 | CI による性能退行検知 | 🚧 `benchmark.yml` に `regression` ジョブを追加。基準の wheel と測る wheel を同じランナーで交互に測り（`benchmarks/ab_regress.py`）、時間の比の中央値が 1.25 を超えたら失敗にする。WSL で 2 つの開発版 wheel を使い、スクリプトが最後まで動くことを確認（24 時間試験と同時に動かしたので数値は記録しない）。CI の手動実行（main の wheel を基準）で最後まで動き、判定は ok（[BENCHMARKS.md](BENCHMARKS.md#性能退行の検知ci)）。main への push での自動実行は、このジョブが main に入った後に確かめる |
| A11 | Python 3.13t / 3.14t / 3.15t（free-threaded）対応 | ✅ wheel のインストールテスト（6 種類の wheel）に 3.15 と 3.13t / 3.14t / 3.15t を追加（PR #27）。すべて通過し、import と推論の後も GIL は無効のまま。3.16.0a3 / 3.16.0a3t は参考ジョブ（linux-x86_64）で通過 |
| A12 | 既存ライブラリ・他実装との比較 | 🚧 pyopenjtalk / pyopenjtalk-plus との速度・メモリ・精度の比較（3 OS、[BENCHMARKS.md](BENCHMARKS.md)）。ほかの実装との比較は未着手 |

### 優先度 B / C

| ID | 内容 | 状態 |
|---|---|---|
| B01 | Hugging Face Spaces 向け Gradio デモ | 🚧 `examples/gradio_demo.py`（ローカルの Web デモ）。2026-12-17 の develop で起動し、ページの応答（HTTP 200）と `gradio_client` からの `/analyze` 呼び出しを確認（WSL）。Hugging Face Spaces への公開はしていない |
| B02 | Colab / Jupyter サンプル | 🚧 `examples/colab_quickstart.ipynb`（1 文、一括、`analyze_iter`、Hugging Face Datasets、CLI）。WSL の Jupyter カーネル（nbclient、Python 3.12.3）で全セルの実行を確認。PyPI の 0.1.0 には `reading_batch` / `analyze_iter` / CLI が無いので、Colab での確認は 0.1.0 の次のリリース後 |
| B03 | API リファレンスサイト | 🚧 mkdocs（Material）と mkdocstrings で `docs/` とドキュメント文字列からサイトを作る（`mkdocs.yml`、`--strict` でビルド成功を確認、Windows 11 / Python 3.12）。CI（`docs.yml`）で毎回ビルドする。GitHub Pages への公開は、リポジトリ設定で Pages を有効にしてから（変数 `PYMECARI_PAGES`） |
| B04 | `mecari_foreign_to_kana.bin` 対応 | 🚧 別ファイルは使わず、解析モデルに埋め込まれたものを `Analyzer.foreign_to_kana` で単独で呼べるようにした（C ABI マイナー 4、`mecari_engine_foreign_to_kana`）。tenji モデルには無い（NOT_FOUND） |
| B05 | モデル圧縮・量子化・小型化の調査（出力が変わるので通常の高速化と分けて評価） | ⏸ 上流の README によると、配布モデルは 8 ビットのコードブックに量子化済みで、重みの 25% を刈り込み済み。追加の圧縮は出力が変わるため未着手 |
| C | `mecari_tenji.bin`、追加学習、学習・評価の Python API、小型派生モデル、用途特化モデル | 将来（[ROADMAP.md](ROADMAP.md)） |

## 3. タスクごとの記録

### 3.0 上流コードの調査結果（2026-12-17、上流 commit `8c688b8`、コードを読んだだけで未計測）

パスは `third_party/mecari/` からの相対。上流の依存 `subako_nlp`（Trie、FeatureIndexer、アリーナ、Viterbi）は
ソースがローカルに無く、内部は確認できていない。以下の「推定」は計測（S01）で確かめる。

**モデルの読み込み（S05 / S06 / S07 に関係）**

- `Owned*Resources::BuildFromRoot` は Verifier を呼ばない（`mecari/japanese_analyzer_linear_resources.h:48-69`）。
  バッファは所有しないので、呼び出し側がエンジンより長く生かす必要がある（pymecari は `Engine::Impl` で保持済み）。
- 辞書（hamlex Trie）、発音リスト、数詞の読み上げ、金額・タイムゾーン（marisa の `map()`）は**バッファのビュー**で、全件ループは見当たらない。
- ヒープに独自の表を作る処理: アクセント特徴抽出器の `BuildEdgeWeightCache`（`mecari/pitch_accent/japanese_accent_feature_extractor.cc:819-862`、
  文字列の組み立てと indexer 参照のループ）、ICU `Transliterator::createInstance`（`mecari/foreign_script/icu_transliterator_to_latin.cc:65-120`）、
  `FeatureIndexer::New`（subako_nlp、中身は未確認）、外来語→かなの辺重み表（`mecari/foreign_script/foreign_to_kana/foreign_to_kana.cc:75-113`）。
  `*_pitch` モデルの初期化が読みだけのモデルより約 300 ms 遅い（BENCHMARKS.md）のは `BuildEdgeWeightCache` が一因と推定。
- 実行時にバッファへ書き込むコードは無い（`GetMutable` / `mutate_` / `const_cast` はツールとテストだけ）。要求されるアラインメントは 8 バイト
  （`force_align: 8`）。**未圧縮 `.bin` を読み取り専用で mmap して使える見込み**（ページ境界から始まるので 8 バイト境界を満たす）。
- `foreign_to_kana` は別ファイルではなく、モデル内（lattice populator のネスト field 7）にあり、既に自動で読み込まれている
  （`mecari/japanese_lattice_populator_resources.h:63-72`）。B04 は「別モデルとして読み込む」作業ではなく、効いているかの確認が中心になる。

**1 文あたりの処理（S01 / S02 に関係）**

- 段階: 正規化（`mecari/input_normalization.cc`）→ `SetText` → lattice 構築（辞書の PrefixSearch を全位置で、未知語、数詞、記号類）→
  特徴抽出（`mecari/japanese_feature_extractor.h:758-1017`）→ 線形スコア → Viterbi（subako_nlp）→ アクセント予測（`*_pitch` のみ）。
- 1 回ごとのヒープ確保: lattice のアリーナ、辞書ヒットごとの `std::string`、特徴抽出でのノードごとのキー文字列と
  `flat_hash_set`、アクセントのモーラ分割の `vector<std::string>`。**特徴キーの文字列生成とハッシュ参照**（`mecari/feature_adder.h:50-70`）が
  主なホットスポットと推定。
- lattice には `ClearData()` があり再利用できる可能性があるが、上流の推論コードは毎回作り直している。再利用は出力の完全一致を確かめてから。
- `Analyze` / `PredictAccents` は const で、実行時コードに `mutable` / `thread_local` / ミューテックスは無い。上流 CLI も 1 つの analyzer を
  CPU 数の fiber で共有している（`mecari/mecari_analyze_main.cc:205-215`）。ICU `Transliterator` の共有時のスレッド安全性は ICU の仕様で確認する。
- 上流のビルド設定は `-c opt`（clang の既定で `-O2`）、`-march` / LTO / PGO の指定なし、tcmalloc は使っていない（`.bazelrc:27-60`、`MODULE.bazel:101-110`）。
  → S02 で O3 / ThinLTO / PGO / アロケータを比べる余地がある。

**ユーザー辞書・読みの強制指定（A01 / A02）**

- 上流には推論時にも使える**制約付き解析**がある: `Analyze(const AnnotatedSentence&)`（`mecari/base_analyzer.h:67-73`）、
  CLI の `--apply_markup_constraints`。`JapaneseAnnotationPopulator`（`mecari/japanese_annotation_populator.h:71-232`）が、
  読みを指定したトークンについて、辞書由来のノードを発音の近さで残し、無ければ注釈ノードを挿入する。デコードは制約付き探索
  （`mecari/path_constraint.h:383-574`）。アクセントも oracle で trellis を制約できる
  （`mecari/pitch_accent/japanese_analyzer_with_linear_accent_scorer.h:268-341`）。
- 方針案: **読みの強制（A02）は制約方式**で実装する（文字列置換ではない）。正規化後のテキストを、自由区間と読み指定区間からなる
  `AnnotatedSentence` にして解析する。正規化前後のオフセットの写像に注意。
- **ユーザー辞書（A01）**は 2 案。(a) 上流の辞書ビルダーで追加辞書を作りマージする、(b) lattice 構築の後にノードを足してから
  特徴抽出・スコア・Viterbi を呼ぶ。どちらも、新しい表層・読みには学習済みの重みが無い（未知の特徴は捨てられる）ので、
  追加した候補が選ばれる保証は無い。確実に効かせたい語は (A02) の制約として扱う、という二段構えが妥当。要検証。
- 注意: 平文の経路と `AnnotatedSentence` の経路で、後処理（`PostProcess`、`MakeTraversable`）の有無が違う
  （`mecari/base_japanese_analyzer.h:76-79`、`mecari/japanese_annotation_populator.h:91-92`）。制約の無い文で出力が変わらないかを確かめる。

**pron_aligner（A03）**: 実行時に使っているのは web demo だけ（`mecari/web_demo/mecari_web_demo_core.cc:618-628, 719-854`）。
Verifier を通したバッファのビューで、API は `mecari/output_annotation/non_trivial_spans.h:98-125`。web demo の実装を参考にできる。

### 3.1 S01 プロファイリング

- 目的: 1 文あたりの処理時間を段階ごとに分け、最適化の対象と順番を決める。
- 実装（このブランチ）:
  - `native/src/engine.{h,cc}`: `Engine::Create` / `Engine::AnalyzeJson` に省略可能な `CreateProfile*` / `AnalyzeProfile*` を追加。
    `nullptr`（通常の経路、C ABI から呼ぶとき）では時計を読まない。出力は変わらない。C ABI は変更しない。
  - `native/tools/mecari_profile`（Bazel ターゲット `//pymecari_native/tools:mecari_profile`、wheel には入らない）:
    C++ だけで初期化の段階別時間、1 文ごとの段階別時間、レイテンシ分布、N スレッドのスループットを測る。`--no-stages` で計測無しの経路（perf 用）。
  - `benchmarks/profile_python.py`: Python から見た 1 回の内訳（encode / ctypes 呼び出し / JSON デコード / dataclass 構築 / 音素変換）。
  - `benchmarks/gen_corpus.py`: 決定的な合成コーパス（版 `synth-v1`）。
- コーパス（`synth-v1`、seed 0）:

  | 文数 | 文字数 | SHA256 |
  |---|---|---|
  | 10,000 | 424,694 | `e0aeabdb9c86b5a71282591a0afa5efc865f96997c6e7fcef140a2bb8cd56de5` |
  | 100,000 | 4,184,679 | `edf467e6bd5193dcee03b97e8c19896d304c6ff7484ae19910763a5255589e54` |
  | 1,000,000 | 41,632,871 | `e7580290528f1984a8e2e63df3f1fa91b6e4b1768ddaf9f5205a362cfb4b9c4c` |

- 測定結果: [PERFORMANCE_PROFILE.md](PERFORMANCE_PROFILE.md)。

### 3.2 Phase 2 以降の設計方針（ベースラインの計測から決めたこと）

ベースライン（PERFORMANCE_PROFILE.md §2）で分かったこと:

1. `analyze_batch` は 24 論理 CPU のマシンでも 4〜8 スレッドで頭打ちになる（`prons_pitch` 約 2,600 文/秒）。
2. 1 文あたり、ネイティブ呼び出しの外で GIL を持ったまま走る処理（JSON デコード + 結果の dataclass 構築）が約 290〜350 µs ある。
   スレッドをいくら足しても上限は約 1 / 0.3 ms ≒ 3,000 文/秒で、実測の頭打ちと一致する。
3. したがって **C++ 側を速くするだけでもネイティブバッチを足すだけでもバッチは伸びない**。
   GIL の下でする Python の処理を減らすこと（S08 / S09）と、C++ 側での並列化（S03）を組み合わせる必要がある。

この順で進める（各段で出力の完全一致と A/B 計測を行う）:

| 順 | タスク | 内容 | 期待する効果（未計測の見込み） |
|---|---|---|---|
| 1 | S09 + S08 | 用途別の軽量 C API（`pron` だけ、モーラ列、アクセント句）を足し、Python では小さな結果だけを受け取る。完全な結果用には JSON よりデコードの安いバイナリ形式（文字オフセット・モーラ分割・アクセント句を C++ 側で計算済み）を足す | 読み・発音・g2p のバッチが GIL の制約から外れ、コア数に近く伸びる |
| 2 | S03 | ネイティブバッチ API（1 回の呼び出しで N 文、C++ のスレッドで並列、入力順の結果、文ごとのエラー、中断フラグ） | ctypes の呼び出し回数と Python 側のスレッド切り替えがなくなる |
| 3 | S10 | `analyze_iter`（有界キュー、チャンク、順序保持、途中終了・中断） | 入力件数に比例しないメモリ |
| 4 | S06 / S05 / S07 | 展開済み `.bin` のキャッシュと mmap、コピーの削減、モデル共有 | 初期化時間と、複数プロセス時の物理メモリ |
| 5 | S02 | C++ の最適化（確保の削減、lattice の再利用、O3 / ThinLTO / PGO の比較） | 1 文あたりの C++ 時間 |

C ABI の追加方針:

- 関数の追加だけで、既存関数の意味と JSON スキーマは変えない（`MECARI_CAPI_ABI_VERSION` は 1 のまま）。
  追加分の有無は新しい関数 `mecari_capi_abi_minor_version()` で判定し、古いライブラリ（`PYMECARI_NATIVE_LIB` で古い版を指したとき）では
  Python 側が従来の経路に戻る。
- バッチの結果は「状態コードの配列 + オフセットの配列 + 1 つのバイト列」を持つ不透明ハンドルで返し、専用の破棄関数で解放する
  （所有権を明確にし、ctypes からは 1 回のコピーで読めるようにする）。
- スレッドは C++ 標準の `std::thread` だけを使う（WASM ではスレッド 1 本で同じ API が動くようにする）。

## 4. Python・OS 対応範囲の拡充（2026-12-17 追加）

方針:

- Python の正式対応範囲を **3.11〜3.15** にする。3.13t / 3.14t / 3.15t（free-threaded）にも対応する。3.16 は CI での先行検証のみ。3.10 以下は対象外。
  - CPython 3.15.0 は 2026-10-09 に正式リリース済み（python.org）。
  - wheel は ctypes で C ABI を呼ぶだけで CPython の ABI に依存しない（`py3-none-<platform>`）。版ごとの wheel は要らない。
    確かめるべきは「その版の Python でインストールでき、テストが通るか」と、free-threaded での Python 側の排他（`NativeEngine` のロック、`lru_cache`、共有 Analyzer の辞書）。
- 既存の 6 種類の wheel は維持する。Linux はディストリビューションごとに wheel を作らず、manylinux / musllinux の規格で賄う。
- 各環境の状態は [PLATFORMS.md](PLATFORMS.md) で「ビルド成功」「インストール成功」「実推論成功」を分けて記録する。未検証の環境を対応済みと書かない。

| ID | 内容 | 状態 | 備考 |
|---|---|---|---|
| P01 | `pyproject.toml` の classifiers に 3.15 / free-threaded を追加、CI と install test の matrix に 3.15 / 3.13t / 3.14t / 3.15t / 3.16（先行、失敗許容）を追加 | ⏸ | `ci.yml` / `build-wheels.yml` / `.github/actions/install-test` を触る。PR #13 / #18 と同じファイルなので、それらの扱いが決まってから |
| P02 | free-threaded での安全性の確認（Python 側の共有状態、並列の analyze、close との競合） | ⏸ | ローカルで uv の 3.13t / 3.14t / 3.15t を使って先に確認できる |
| P03 | musllinux_1_2 x86_64 / aarch64 の wheel | ⏸ | Alpine の clang で上流がビルドできるか（gloop、tcmalloc の扱い）が未確認。`build-wheels.yml` の matrix 追加は PR #13 の後 |
| P04 | ディストリビューション別のインストール・推論確認（Ubuntu 22.04 / 24.04 / 26.04、Debian 12 / 13、Rocky / AlmaLinux 8・9、Alpine、Raspberry Pi OS 64bit） | ⏸ | ローカルの Docker（x86_64 と qemu による arm64）で manylinux wheel を入れて確認する。Raspberry Pi OS は実機が無いので、Debian arm64 コンテナでの確認は「エミュレーション」と明記する |
| P05 | WSL2、Docker、Apptainer | ⏸ | WSL2 は `local-wsl` で確認できる。Apptainer は WSL 内に入れて確認する |
| P06 | HPC 向け: オフラインインストール、モデルの事前ダウンロード、共有ストレージからの読み込み、複数プロセス間のメモリ共有、CPU 割り当て（affinity / cgroup）の遵守、Slurm での大量処理 | ⏸ | CPU 割り当ての遵守は S04（既定スレッド数）と関係する。Slurm は単一ノードのコンテナで手順を確認する |

## 5. uMecari・他言語への展開で守ること

- 言語非依存の C ABI を維持し、C++ 内部と公開 C ABI を分ける（`engine.{h,cc}` は内部、`mecari_capi.h` が契約）。
- 追加は ABI 互換（関数の追加）を優先する。既存の JSON API は残す。非互換の変更では `MECARI_CAPI_ABI_VERSION` を上げる。
- メモリの所有権（誰が `mecari_free` するか）と、各関数のスレッド安全性をヘッダに書く。
- WebAssembly ではスレッドと mmap を前提にしない（フォールバックを用意する）。
- uMecari 側で必要になる変更は §6 にまとめる。uMecari リポジトリ自体は変更しない。

## 6. uMecari・他言語のバインディングで必要になる変更（ABI v1 マイナー 1〜4）

uMecari のリポジトリは変更しない。以下は、uMecari 側で取り込むときに必要な作業の覚え書き。

- **機能の有無の判定**
  - 古いライブラリには `mecari_capi_abi_minor_version` のシンボルがない。
  - 動的に読み込む（`dlsym` / `GetProcAddress` / P/Invoke の `EntryPointNotFoundException`）か、`mecari_capi_abi_version() == 1` を確かめたうえでシンボルの有無を見る。
  - シンボルがあって値が 1 以上なら、新しい関数を使ってよい。
- **`mecari_engine_analyze(engine, text, len, format, &out, &out_len, &err)`**
  - 所有権は `mecari_engine_analyze_json` と同じ。`out` と `err` は `mecari_free` で解放する。
  - `MECARI_OUTPUT_PRON` は JSON を介さずに読みだけを返す。読みだけが要る場面（字幕・ルビ・TTS の前段）では、JSON を解析するコストがなくなる。
  - `MECARI_OUTPUT_COMPACT_JSON` は、配列の位置で値を表す形式（ヘッダのコメントが仕様）。文字オフセットはコードポイント単位。C# / Unity（UTF-16）では、サロゲートペアを含む文字列だと位置がずれる。UTF-16 の位置が要る場合は、バイト位置から自分で計算する。
- **`mecari_engine_analyze_batch(engine, texts, lens, n, format, num_threads, cancel_flag, &batch, &err)`**
  - `batch` は `mecari_batch_destroy` で解放する（`mecari_free` ではない）。
  - `mecari_batch_view` が返すポインタは、`destroy` までだけ有効。
  - 呼び出しの中でスレッドを作り、返る前にすべて終わらせる。常駐するスレッドは残らない。
  - Unity のメインスレッドから呼ぶと、そのバッチが終わるまで止まる。ワーカースレッド（`Task.Run` など）から呼び、取り消しは `cancel_flag`（ピン留めした `int32`）で行う。
  - WebAssembly（スレッドなし）では `num_threads=1` を渡す。呼び出したスレッドだけで処理し、スレッドは作らない。
  - ただし、スレッドのない WebAssembly 向けにこのライブラリをビルドできるかは確かめていない。<!-- TODO(verify): wasm ビルド -->
- **変わらないもの**
  - 既存の 12 関数と JSON スキーマは変えていない。
  - 既存の uMecari は、何も変えずにそのまま動く（ABI v1 のまま）。
- **マイナー 2: `mecari_engine_create_ex(data, len, max, flags, &engine, &err)`**
  - `flags = 0` は `mecari_engine_create` と同じ。
  - `MECARI_CREATE_NO_COPY` を渡すと、生の `.bin`（XZ でない FlatBuffer）で 8 バイト境界なら、バイト列をコピーせずに使う。
    呼び出し側は `mecari_engine_destroy` までそのバイト列を生かし、変更しない。
  - Unity では、`.bin` を `MemoryMappedFile` で開いて `SafeMemoryMappedViewHandle` のポインタを渡すか、
    `NativeArray<byte>`（Persistent）に読み込んで渡せば、マネージドの `byte[]` とネイティブ側の二重持ちがなくなる。
    `GCHandle` でピン留めした `byte[]` を渡す場合も、エンジンを破棄するまでピンを外さない。
  - `.bin` の SHA256 は呼び出し側で確かめる（ネイティブ側は FlatBuffers Verifier だけで、CRC がない）。
    固定値は `src/pymecari/models.py` の `bin_sha256` と [MODELS.md](MODELS.md#sizes)。
  - Android の `StreamingAssets` のように圧縮された APK 内のファイルは mmap できないので、
    一度展開して永続領域に置いてからマップする。<!-- TODO(verify): uMecari 側での実装と計測 -->
- **マイナー 3: 読みの強制指定（`mecari_engine_analyze_markup` / `mecari_engine_analyze_markup_corpus`）**
  - 入力は上流の mcorpus 記法 1 行（`今日{こんにち}は{わ}`、アクセントは `今日(^こ!んにち)`）。CR / LF は不可。
    出力の所有権は `mecari_engine_analyze` と同じ（`mecari_free`）。スレッド安全性も同じ（1 つのエンジンを複数スレッドから呼べる）。
  - 注釈のない部分は、JSON 版では注釈の周りとして通常どおり解析される。`_corpus` 版は公式 CLI と同じく解析しない（読み `*`）。
  - 一部だけ読みを変えたいときは、Python の `Analyzer.analyze_with` と同じく、まず普通に解析して全トークンに読みを付け、
    変えたい区間だけ読みを差し替えた記法を渡す。オフセットは記法から注釈を除いたテキストに対するものなので、
    呼び出し側で元のテキストへ写し直す（空白の連続は注釈の前で 1 つの空白になる）。手順は `src/pymecari/_markup.py`。
  - C# では記法の特殊文字 `{}()[]<>#\` を `\` でエスケープする。
- **マイナー 4: 補助モデル（`mecari_engine_foreign_to_kana`、`mecari_pron_aligner_*`）**
  - `mecari_engine_foreign_to_kana(engine, text, len, &out, &out_len, &err)`: 空白・タブ区切りの語ごとに
    `[{"surface": ..., "pron": "かな" | null}]` の JSON を返す。初回の呼び出しで変換器を作る（スレッド安全）。tenji モデルでは
    `MECARI_STATUS_NOT_FOUND`。
  - `mecari_pron_aligner_create(data, len, flags, &aligner, &err)` は `mecari_pron_aligner.bin`（生の FlatBuffer、
    XZ も可）から作る。`flags` は `0` か `MECARI_CREATE_NO_COPY`（エンジンと同じく、破棄までバイト列を生かす）。
    破棄は `mecari_pron_aligner_destroy`。作成後は不変で、複数スレッドから呼べる。
  - `mecari_pron_aligner_align(aligner, surface, len, pron, len, flags, ...)` は `{"cost": n | null, "alignment": [[s, p], ...]}`、
    `flags` に `MECARI_ALIGN_ROBUST`。`mecari_pron_aligner_to_pron(..., flags, ...)` は発音の UTF-8 文字列で、
    `flags` に `MECARI_TO_PRON_TENJI`。出力はどちらも `mecari_free` で解放する。
  - SHA256 は呼び出し側で確かめる（固定値は `src/pymecari/models.py` の `AUX_MODELS`）。
