# 0.5.0 integration work record

This records the development audit at `93422ce`. Its five incomplete items
remain visible in the ledger. For 0.5.0, track the historical Windows and
macOS failures and dedicated performance measurements as follow-up work.
Use the [release checklist](../RELEASING.md) for the final build, license
review, package verification and publication status.

The [upstream comparison](upstream-parity.md), [Python review](python-review.md)
and [threading checks](threading.md) document this historical baseline.
For 0.6 see the [current review](v060.md).

## 残課題と実施順（2026-12-28 JST）

[台帳](v0.5.0-ledger.json) の35項目中、**30項目を開発版の範囲で検証済み**。残る5項目はすべて P0。
最新の検証対象は [PR #104](https://github.com/ayutaz/pymecari/pull/104) を統合した `develop` の `93422ce`（`0.4.1.dev90`）。
0.5.0 の公開可否は公開用のソースと配布物で別途判定する。

### 開発ブランチの確認

- `93422ce` で [CI](https://github.com/ayutaz/pymecari/actions/runs/52200623166)、[公式 CLI 比較](https://github.com/ayutaz/pymecari/actions/runs/52200627263)、[6環境の wheel ビルドとインストール](https://github.com/ayutaz/pymecari/actions/runs/52200571576)、[文書](https://github.com/ayutaz/pymecari/actions/runs/52200571686)が成功。開発版の検証記録と配布物を独立レビューした。
- [前処理](dataset-matrix.md)は5環境で各250ケースと10万行の復旧を確認。Windows x64 は pandas の有無を分けて実施。Arrow 入力からテキスト出力する場合も処理前に配列変換を初期化するよう変更した。[ローカル試験](windows-93422ce.json)には時間切れや PR 版の終了異常も記録した。過去のアクセス違反との関連は未確認。
- [macOS ARM64 の 3.13t](https://github.com/ayutaz/pymecari/actions/runs/52200571576/job/161422766339) では GIL 無効で統合試験738件に成功。点字・並行処理41件を別プロセスで5回確認し、スレッド数を1と4に設定した並行バッチ試験も時間制限付きで実施した。過去の停止原因は未特定。
- [依存関係](dependency-security.md)と[配布物](wheel-audit-93422ce.json)を照合し、6 wheel とローカル sdist、集約版の計8件で SPDX の形式検証に成功。依存アーカイブ延べ64件のハッシュが一致した。リンクされたコードの帰属と実行環境の調査は継続する。
- [ネイティブ検証](native-93422ce.json)では Git とローカル sdist の双方で通常・ASan・TSan 各63件と時間制限付きのファズ試験2種類に成功。Git の TSan は初回に45分で時間切れとなり、同じバイナリで制限を延長して再試験した。公開 API・モデル・パッチを照合し、Linux x86_64 の CI 版と再ビルド版で日英 README の例、オフライン利用と移行手順を確認した。

#### 公開版 0.4.0 との比較

[GitHub Actions](https://github.com/ayutaz/pymecari/actions/runs/52218418103) の共有環境で PyPI の 0.4.0 と開発版の wheel をハッシュで固定し、実行順を交互に入れ替えて各12組を計測した。[全試行](paired-93422ce.json)で入力、実際に使用したモデルとバッチ出力のハッシュが一致した。Linux、CPython 3.12.16、`prons_pitch` で343文を1件ずつ3周、バッチは20周分をまとめて2スレッドで処理した。

| CPU | 1件ずつの時間比 | バッチ時間比 | 0.4.0 の PSS (KiB) | 開発版の PSS (KiB) |
|---|---:|---:|---:|---:|
| AMD EPYC 9V74 | 0.998 | 1.029 | 67,537.5 | 64,443 |
| ARM64（機種未取得） | 0.999 | 0.995 | 66,874.5 | 64,302 |

時間比は各組の経過時間（開発版 ÷ 0.4.0）の中央値。PSS はバッチ後の中央値で、ピークは未計測。x86_64 ではバッチの時間比が 1 を上回った。専用機を確保できていないため、性能の合否は保留している。
<!-- TODO(verify): 専用機での性能判定、過去の異常の原因調査、公開版の依存関係と最終監査を完了する。 -->

### 以前の開発版 `795ad4d`

- `795ad4d` で [CI](https://github.com/ayutaz/pymecari/actions/runs/52159995451)、[公式 CLI 比較](https://github.com/ayutaz/pymecari/actions/runs/52160001451)、[6環境の wheel ビルドとインストール](https://github.com/ayutaz/pymecari/actions/runs/52159938648) が成功。
- [配布物の監査](wheel-audit-795ad4d.json)では各 wheel の RECORD、対象 CPU、C API 37件、動的依存先と同梱ライセンスを照合。依存アーカイブは延べ64件のハッシュが一致した。[依存関係の調査](dependency-security.md)で、Windows の同名ライブラリと macOS の SDK 由来の入力を識別した。
- [前処理](dataset-matrix.md)では、最終チェックポイント直後にワーカーが異常終了しても成功扱いしないよう修正。5環境で各250通りの比較と10万行の復旧が成功した。Windows x64 では pandas の導入前後で両方の試験を実施した。
- [macOS ARM64 の 3.13t](https://github.com/ayutaz/pymecari/actions/runs/52159938648/job/161290334934) で GIL 無効のまま統合試験738件が成功。スレッドの合流待ちに時間制限を設け、点字・並行処理の41件を別プロセスで5回確認した。過去の停止と Windows のアクセス違反は原因未特定。
- 性能計測とサニタイザーの結果は下記の旧版で取得したもの。今回の開発版では再計測していない。

### 以前の開発版 `2b7c65d`

- `2b7c65d` で [CI](https://github.com/ayutaz/pymecari/actions/runs/52087675364)、[公式 CLI 比較](https://github.com/ayutaz/pymecari/actions/runs/52087679526)、[6環境の wheel ビルドとインストール](https://github.com/ayutaz/pymecari/actions/runs/52087600233) が成功。
- [配布物の監査](wheel-audit-2b7c65d.json)では、6環境ともリンク時と梱包後のライブラリがバイト単位で一致した。各 wheel の RECORD、CPU、C API 37件、動的依存先、同梱ライセンスを確認した。[リンクマップの集計と依存アーカイブの再検証](dependency-security.md)には未確定の範囲も記録した。
- [ネイティブ検証](native-2b7c65d.json)ではソースとローカル sdist の各々で通常・ASan・TSan の各63件、時間制限付きのファズ試験2種類が成功。Linux x86_64 の CI 版と sdist 再ビルド版で、日英 README、オフライン利用と移行手順を確認した。前回から公開名45件、C API 37件、モデル8件のサイズとハッシュ、パッチ11件と上流の固定先に変更はない。
- 5環境で各250通りの前処理と10万行の復旧を確認。Windows ARM64 は PyArrow 対象外。Windows 11 x64、Ryzen 9 5900X、CPython 3.12.13、PyArrow 27.0.0、`prons` の追加試験では、デバッグアロケーターを有効にし、pandas なし・3.1.2 ありの両方で各250通り、10万行の復旧、801行の Arrow IPC 反復各12回が成功した。
- [macOS ARM64 の 3.13t](https://github.com/ayutaz/pymecari/actions/runs/52087600233/job/161059200596) で GIL が無効のまま統合試験738件が成功。点字・並行処理の41件を別プロセスで5回確認した。Windows のアクセス違反と macOS の停止は再現せず、どちらも原因は未特定。
- [性能の比較](paired-2b7c65d.json)は同じモデルと入力で12往復ずつ実施した。共有環境の結果のため、専用機での判定は保留している。

#### 共有環境での性能計測

[GitHub Actions](https://github.com/ayutaz/pymecari/actions/runs/52099680901) では、[比較元](https://github.com/ayutaz/pymecari/actions/runs/51529906951)を `96d81b5` の開発版 wheel（`0.3.1.dev39`）に固定した。Linux、CPython 3.12.16、同一の `prons_pitch` モデルと343文を使用。1件ずつ3周、バッチは20回分の文をまとめて2スレッドで処理した。各回の処理時間の比（候補版 ÷ 比較元）の中央値とバッチ後の PSS 中央値を示す。全試行でモデルとバッチ出力のハッシュが一致した。

| CPU | 1件ずつ | バッチ | 比較元の PSS (KiB) | 候補版の PSS (KiB) |
|---|---:|---:|---:|---:|
| AMD EPYC 7763 | 1.006 | 1.041 | 67,449 | 64,520.5 |
| ARM64（機種未取得） | 1.012 | 1.054 | 67,028 | 64,324 |

別途、WSL2（Linux x86_64、Ryzen 9 5900X、CPython 3.12.16）では公開版 0.4.0 を比較元にし、1・2・4・8スレッドでのバッチ比は順に 0.914、0.930、0.940、1.007 だった。計測中に同じホストで別の試験も実施した。PSS は計測時点の値であり、ピークは未計測。
<!-- TODO(verify): 専用の x86_64 と ARM64 で同一条件の計測を繰り返し、退行の有無を判定する。 -->

### 以前の開発版 `4b4f362`

- 同じコミットで [CI](https://github.com/ayutaz/pymecari/actions/runs/51902083125)、[公式 CLI 比較](https://github.com/ayutaz/pymecari/actions/runs/51902085973)、[6環境の wheel](https://github.com/ayutaz/pymecari/actions/runs/51902065282)、[文書](https://github.com/ayutaz/pymecari/actions/runs/51902065205) が成功。CI の macOS 単体試験は実行枠不足で中止された後、再実行で成功した。
- [配布物](distribution-4b4f362.json)の6つの wheel で RECORD、対象 CPU、C API 37件、動的依存先を確認。CI の成果物19件はダウンロード時のハッシュを照合した。sdist は同じコミットからローカルで作成した。
- [公開 API・モデル・パッチ](surfaces-4b4f362.json)を再列挙。固定した上流は `e6e47b6`。モデル8件でサイズとハッシュが一致した。Linux x86_64 の CI 版 wheel と sdist から再ビルドした wheel で、日英 README それぞれの Python 例7件、CLI 例7件、移行ガイドの再試行例を確認した。
- [依存関係の監査](dependency-security.md)を受けて zlib を 1.4 に更新し、[OSV の照会](osv-4b4f362.json)を9件から20件に拡大。[部分的な SPDX 一覧](configured-spdx-4b4f362.json)には未確認の範囲が残る。

### 以前の開発版

PR #90〜#96 を統合した `b5bf693` で [CI](https://github.com/ayutaz/pymecari/actions/runs/51862900561)、[公式 CLI 比較](https://github.com/ayutaz/pymecari/actions/runs/51862903735)、[6環境の wheel 検証](https://github.com/ayutaz/pymecari/actions/runs/51862891723) が成功。[配布物](distribution-b5bf693.json)と[公開 API・モデル・パッチ](surfaces-b5bf693.json)を再確認した。
[依存関係の記録](components-b5bf693.json)はリンク時の入力までを扱う。
[SPDX](configured-spdx-b5bf693.json)は部分的な一覧であり、[OSV 照会](osv-b5bf693.json)の対象は9件に限る。

PR #88 の `e0619fb` で [CI](https://github.com/ayutaz/pymecari/actions/runs/51767256710)、
[公式 CLI 比較](https://github.com/ayutaz/pymecari/actions/runs/51767256772)、
[wheel](https://github.com/ayutaz/pymecari/actions/runs/51767257263)、
[文書](https://github.com/ayutaz/pymecari/actions/runs/51767256634)が成功。
同一ツリーを持つ develop の `129ff52` で
[6環境のビルドとインストール試験](https://github.com/ayutaz/pymecari/actions/runs/51782912708)、
[文書](https://github.com/ayutaz/pymecari/actions/runs/51782912723)が成功。
[配布物の記録](distribution-129ff52.json) は開発版 `0.4.1.dev49` のもの。
[依存関係の一覧](components-129ff52.json) はビルド時の入力に限られ、完全な SBOM は未作成。

PR #87 の `da69a3b` で[配布物](https://github.com/ayutaz/pymecari/actions/runs/51749332930)
と[文書](https://github.com/ayutaz/pymecari/actions/runs/51749332997)が成功。
この開発版 wheel の試験記録と公開版の最終判定を分ける。

[RC2 の対策と計測](rc2-stability.md) を含む PR #86 の `030f66a` で
[CI](https://github.com/ayutaz/pymecari/actions/runs/51692021212)、
[Linux 2環境の公式 CLI 比較](https://github.com/ayutaz/pymecari/actions/runs/51692021216)、
[wheel](https://github.com/ayutaz/pymecari/actions/runs/51692021196)、
[文書](https://github.com/ayutaz/pymecari/actions/runs/51692021215) が成功。
同じツリーを持つ develop の `e7354d1` では
[6環境の wheel とインストール試験](https://github.com/ayutaz/pymecari/actions/runs/51709441395)、
[文書](https://github.com/ayutaz/pymecari/actions/runs/51709441414) が成功。
公開の判定には最終 SHA で再検証する。

### 開発版の監査で残った作業

| 優先度 | 作業 | 台帳 ID | 次の確認 |
|---|---|---|---|
| P0 | 実リンクとライセンス | DEP-01 | [6環境のリンクマップ](wheel-audit-93422ce.json)を踏まえ、最終版でヘッダー由来のコード、複数のライブラリが定義するシンボル、ランタイムとツールチェーンの寄与を確認する。 |
| P0 | SBOM と脆弱性 | SAFE-02 | [wheel 別の部分的な SPDX 一覧](dependency-security.md)に未確定の入力を反映し、パッチと実行環境の差を含めて最終配布物ごとにライセンスと脆弱性を再照合する。 |
| P0 | 前処理と復旧 | DATA-01 | [5環境の組み合わせ試験](dataset-matrix.md)は成功。[Windows のアクセス違反](security-audit.md)の原因を特定し、最終版で修正を確認する。 |
| P0 | 性能と省メモリ | PERF-01 | [同一モデルの実測](paired-93422ce.json)を専用の x86_64 と ARM64 で繰り返し、速度とメモリの変化を判定する。 |
| P0 | 最終監査 | FINAL-01 | macOS ARM64 の Python 3.13t で過去に発生した停止の原因を調査する。公開用のソースと配布物を固定し、サニタイザー・ファズ試験、CI、API・上流・モデルの差分、再ビルド、利用・復旧手順とハッシュを再確認し、独立レビューを受ける。 |

### 確認済みの範囲

- [ネイティブの安全性試験](security-audit.md)（SAFE-01）。`4b4f362` とその [sdist](native-4b4f362.json) のそれぞれで通常・ASan・TSan の各63件と、2種類の時間制限付きファズ試験が成功。
- [CPU 別の探索処理](simd.md)（PERF-02）。Linux の x86_64 と ARM64 で参照実装と比較。各構成100万入力が一致し、製品の CPU 指定は維持した。

- [開発版の選択フィールド](#development-checks-at-b5bf693)（API-05）。5モデルの結果を照合し、転送量・シリアライズ時間・Pythonの割り当てを計測。旧ライブラリでの代替経路も確認した。

- `129ff52` の[配布物検査](artifact-verification.md)と[ソースからの再ビルド](sdist-verification.md)（DIST-02）。Linux のローカル版と CI 版は50ファイル中46件が一致。バイナリの同一性は確認できていない。
- [複数圧縮入力と IPC stream](dataset-matrix.md)（DATA-02）は CPython 3.12 の5環境で確認。Windows ARM64 は PyArrow の対象外。
- [日英 README、CLI、Notebook、ローカルデモと移行手順](artifact-verification.md)（DOC-01）。0.4.0 と開発版で各2,048行の再開結果が各版の一括処理と一致。外部へのデプロイは行っていない。

- `da69a3b` の[公開 API と上流差分](inventory-0.4-to-0.5.md)（INV-01）、[旧新 CLI とモデルの組み合わせ](cli-parity.md)（QUAL-01）、[開発用ターゲット](corpus-api.md)（TOOLS-01）と[カナ出力の比較](competitor-comparison.md)（COMP-01）。比較結果は精度や速度の順位を示さない。
- [メモリと再試行](dataset-matrix.md)（DATA-04）は1・2・4・8ワーカーで確認。予算は処理計画用であり OS の上限ではない。
- [モデルの読み込みと並行処理](rc2-stability.md)（MODEL-03、THREAD-01）は開発版で記載した検査の範囲に限る。macOS 3.13t の停止原因は未特定。公開前に最終バイナリで再検証する。

- `e7354d1` でパッチ適用後のビルド（PATCH-01）と6環境のインストール試験（DIST-01）が成功。Python 3.11〜3.15、3.13t〜3.15t を対象とし、free-threaded では GIL 状態も確認。[各 wheel のハッシュ・動的依存先・同梱文書](wheels-e7354d1.json) と[監査範囲](artifact-verification.md)を参照。追加の Arrow 検証は上記の5環境に限る。静的リンクの確認は継続中。

- モデル配布と旧形式（MODEL-01、MODEL-02）、5モデルと点字・位置対応（TENJI-01、TENJI-02、TENJI-03）。
- [コーパス変換とオプション](cli-parity.md)（API-01）、補助モデル（API-02）、診断（API-03）、辞書の保存・更新（API-04）、原文・正規化文との位置対応（MAP-01）。
- 障害時の復旧（DATA-03）、[点字のメモリと再開](../benchmarks/v0.5.0/tenji-memory.json)（DATA-05）、ラベル付き評価と差分分析（QUAL-02）、上流監視（MON-01）。評価完了は精度向上を意味しない。
- [Windows インストール試験](p0-verification.json) には再梱包した wheel と DLL の SHA-256、実行コマンド、検証件数を記録。
- [RC1 検証記録](rc1-verification.json) にローカルの配布物とテストの対象を記載した。Linux と Windows x64 の結果だけでは全環境の合格を判定できない。
- 大規模処理（SCALE-01）は固定 RC1 で確認。[100万件](../benchmarks/v0.5.0/real-preprocess-1m-rc1.json) は異なる文で逐次・並列・中断後の再開がバイト一致。
  [1,000万件](../benchmarks/v0.5.0/preprocess-stability-10m-rc1.json) は424文の反復による連続処理。再開と独立した逐次比較は100万件の試験に限る。
- 点字と通常解析の列を一度に指定する処理、標準入力からの途中再開、圧縮ファイルへの直接出力は現状 CLI が拒否する。対応する入力経路は[入出力表](dataset-matrix.md)を参照。
- 新規のGPU推論・学習基盤・別言語SDK・外部TTS統合・新規OSの正式サポートは今回の実装範囲外。公開には別途明示承認が必要。

### 追加の検証記録

- `a406c22` で ABI 1.9 を含む同じ Linux 試験を再実行。1,574件成功、Windows junction 専用1件をスキップ、fork 警告3件。後続の `47a7ce1` で文書とヘッダの同期テストも追加し単体で確認。

- `e2833a8` の Linux x86_64・CPython 3.12.16・PyArrow 27 環境で `python -m pytest tests --tb=short -q -rs` を実行。1,560件成功、Windows junction 専用1件をスキップ、fork 警告3件。後続の ABI 1.9 の結果とは区別する。

- [0.4.0 からの変更](inventory-0.4-to-0.5.md)、[実モデルと CLI の比較](cli-parity.md)、[点字数詞と補助モデル](auxiliary-reference.md)
- [ソース配布物からの再ビルド](sdist-verification.md)、[同時実行](concurrency.md)、[CPU 命令](simd.md)
- [点字1万件の復旧](../benchmarks/v0.5.0/tenji-preprocess-resume-10k-rc1.json)、[精度](../benchmarks/v0.5.0/quality-ita-jsut-20261225.md)、[Windows 実測](../benchmarks/v0.5.0/perf_windows_v040_rc1.md)

## Development checks at 4b4f362

### Paired Linux runs

The [paired record](paired-4b4f362.json) separates PR run `51885438317`
from develop run `51902065282`. Both used the public 0.4.0 Linux x86-64
wheel and the same offline `prons_pitch` model. The table shows develop
wall time divided by baseline wall time, taking the median of ten pairs
with alternating order per thread setting. Each fresh process warmed up
before measuring 343 sentences repeated three times for single calls and
twenty times in one batch. Model and batch output hashes matched throughout.

| Batch threads | Single-call loop | Batch |
|---:|---:|---:|
| 1 | 1.024 | 1.001 |
| 2 | 1.023 | 0.955 |
| 4 | 0.959 | 1.006 |
| 8 | 1.006 | 1.009 |

This was a shared Ubuntu WSL2 host (Ryzen 9 5900X, CPython 3.12.16)
with affinity fixed to logical CPUs 0, 2, 4, 6, 8, 10, 12 and 14.
RSS and PSS are snapshots after the batch. The dispersion between
rounds precludes a dedicated hardware verdict.

### macOS thread checks

On the develop wheel, CPython 3.13t on macOS ARM64 completed five fresh
processes with 41 cases each covering Tenji conversion, thread safety
and threading. The earlier stall remains unexplained. The separate
runner allocation cancellation in unit CI happened before tests started.

## Development checks at b5bf693

These checks cover the development tree. No 0.5 tag, release workflow
or package upload is included.

### Local integration

Before the inventory-only correction the integration tree was `a02daa94d0af19bde4995bd8d4c90ff5a3e4c838`.
It combines `e68e1ff`, `c992b13`, `a134d39`, `cef89b9`, `fe725e9` and `47c3dae`.
The Linux checks used WSL2 Ubuntu x86-64, Ryzen 9 5900X, Clang 18,
CPython 3.12.16 and PyArrow 27.0.0. The native code and the Python package were unchanged by subsequent test, audit and documentation edits.
The local shared library had SHA-256
`be02ec90d63bc181256679e1376be34d9ed09a9b59addd80cb0bc9f0033ff589`.

- `python -m pytest tests` passed 1,619 tests, then 1,621 after [PR #96](https://github.com/ayutaz/pymecari/pull/96). Three were skipped
  (setuptools-scm, optional Hugging Face datasets, Windows junction).
  Three fork warnings were emitted. The separate compatibility run passed
  all 30 tests with the official CLI.
- Optimized and ASan builds each passed 57 C API and 6 Tenji cases with
  all model fixtures, including malformed buffers. ASan leak detection was
  enabled. TSan passed the same cases with instrumentation limited to
  the adapter, Japanese analyzer sources and Subako feature indexer.
- Bounded ASan/UBSan fuzz runs completed 1,145,814 model-input iterations
  and 5,027 string-input iterations with a fixed prons_pitch model, each
  in 61 seconds. No finding was observed in these runs.
  <!-- TODO(verify): repeat with release sources and wider instrumentation. -->

### Preprocessing

The Linux check compared sequential output with 1, 2, 4 and 8 workers
for 81 generated records using `prons`, `--fields pron` and one thread
per worker. The inputs were TXT, JSONL, CSV, TSV, Parquet, Arrow IPC
file, IPC stream and JSONL compressed separately with gzip, XZ and zstd.
Each was written to JSONL, CSV, TSV, Parquet and Arrow IPC file.
All 200 worker outputs matched their respective sequential files byte for
byte. Text order and the expected ID columns were checked independently.
TXT has no ID. JSONL to CSV/TSV writes the text and generated fields only.
Parallel stdin, stdout and `--limit` were rejected without writing output.

The [PR #93 Windows x64 wheel](https://github.com/ayutaz/pymecari/actions/runs/51798738213)
(`0.4.1.dev54`, ABI 1.10) ran the same matrix under Windows 11 x64,
Ryzen 9 5900X, CPython 3.14.7 and PyArrow 27.0.0 with pandas 3.1.2.
All 200 comparisons passed and all 50 reference digests matched Linux.
The installed wheel passed 20 columnar, staging and selection tests
and ten repetitions of two IPC checks per dependency set, both without
pandas and with it (80 passes, no skips). The IPC checks include 801 rows
using up to eight workers. The PR wheel predates the merged recovery changes.
No repeat of the [earlier access violation](security-audit.md) was observed.
<!-- TODO(verify): root cause of the earlier Windows access violation remains unknown. -->

- `verify_real_preprocess.py` with 1,000,000 Japanese Wikipedia rows,
  `prons`, `pron`, 4 workers and 2 threads gave the same output SHA-256
  for sequential, parallel and killed-then-resumed processing
  (`a185b8c2b1882331f351741880b6e4f4c6422889bee27b0d5f2c26dc8b5ce190`).
  No checkpoints remained after resume.
- `bench_columnar.py` processed 10,000,000 repeated ITA rows with
  empty and concatenated variants in a single run with 4 workers, 2
  threads, batch size 256 and Parquet input/output groups of 1,000/10,000.
  The input columns and row order were preserved. There were zero input
  and processing errors. Peak sampled total PSS was 585,530,368 bytes
  (psutil 7.2.2, 0.5 s sampling). Other tests ran concurrently.
  This run does not compare all predicted values against a reference.

### Selected fields

For each of the five analyzer models, 396 inputs were compared with the
full projection. The selected outputs matched. ABI minor 10 adds a flat
parts representation for combinations without tokens. Tokens still use
compact input and skip assembly of unrelated aggregates. Earlier native
libraries fall back to existing formats.

The C++ profiler used the 64 synthetic inputs from
`benchmarks/bench_selected_fields.py` with `prons_pitch`, one thread,
one warmup and eight repetitions. The table gives medians of six runs in
alternating order. Stage times cover 512 calls. Payloads cover one pass.

| Format | Bytes per 64 inputs | Extraction (ms) | Serialization (ms) |
|---|---:|---:|---:|
| JSON | 403,408 | 1.696 | 2.820 |
| Compact | 101,872 | 1.736 | 4.126 |
| Parts | 38,720 | 1.659 | 1.641 |
| Pron | 6,144 | 1.919 | 0.262 |

In the Python benchmark, peak traced allocations were 41,666 bytes for
pron, 203,093 for accent, 106,722 for pron plus normalized, 1,551,215 for
tokens and 2,095,944 for full. The corresponding warm single-thread batch
medians over five runs were 47.86, 46.25, 44.40, 62.04 and 65.60 ms.
These measurements exclude native allocations from the traced totals.
The reduction in transfer size does not imply an equivalent speedup.

[PR #95](https://github.com/ayutaz/pymecari/pull/95) subsequently corrected
the reported sentence count in the comparison harness. It changed no
package code. Six benchmark tests passed in the combined tree.

### Local 0.4.0 comparison

After both large-data checks finished, the 0.4.0 manylinux wheel and a local
Linux development wheel (temporary build version `0.5.0rc3`) ran eight
alternating rounds on logical CPUs 0, 2, 4 and 6. Both loaded the same
`prons_pitch` file. The batch output digest matched across all runs.
The worker processed 343 nonempty sentences, repeated three times for
single analysis and four times for the two-thread reading batch. The
original report included two empty entries in the settings count.

| Measurement | Baseline median | Development median | Median paired time ratio (range) |
|---|---:|---:|---:|
| Single | 1.014 s | 0.971 s | 1.004 (0.855–1.603) |
| Batch | 0.497 s | 0.492 s | 0.986 (0.799–1.202) |

Median RSS after the batch was 73,194 / 70,672 KiB, PSS was
70,455 / 66,693.5 KiB. The host was shared with Windows checks.
The earlier three-round comparison during heavy jobs gave single and
batch ratios of 1.146 and 1.036. The variability limits speed claims.
<!-- TODO(verify): dedicated x86-64 and ARM64 repeats with dispatch controls. -->

### Concurrency diagnostics

On macOS ARM64 with Python 3.14t an early PR #94 run reached close before
the batch thread had completed any work. The test now waits up to a common
30-second deadline for a result from each API, then stresses concurrent
close and checks for leaks and hangs. Windows x64 CPython 3.14.7t with
the GIL disabled passed the eight thread tests and 20 repetitions of the
close test. The [updated wheel run](https://github.com/ayutaz/pymecari/actions/runs/51809003165)
passed on all six targets.

An earlier [PR #92 macOS ARM64 job](https://github.com/ayutaz/pymecari/actions/runs/51797010690/job/160201067910)
ran out of time during the CPython 3.13t integration suite. The last
completed module in the log was Tenji conversion. No traceback identified
the blocked call. The installed suite now prints case names and asks
pytest 9.2.0 to dump stacks and exit after 300 seconds in one test.
An isolated timeout probe exited with status 1 and a stack dump. A
subsequent pass cannot establish the original cause.
<!-- TODO(verify): triage any recurrence on macOS ARM64 with the stack dump. -->

### Source and archive checks at `b5bf693`

[Source revision](https://github.com/ayutaz/pymecari/commit/b5bf693a9148a4967729d6a755d00f935b8c6a6f)
is the development build `0.4.1.dev71`. [Inventory](surfaces-b5bf693.json)
compares it with v0.4.0. It covers 590 upstream files, 190 public headers,
37 C exports and the 45 names inventoried in the Python package initializer.
The upstream gitlink remains `e6e47b6`. The 10 patch digests are unchanged
from the previous inventory. The 468 mechanical changes include file
digests. Their count does not measure feature parity. The old inventory
parser assumed an XZ suffix even for raw binaries. The corrected inventory
tracks explicit filenames and the separate Tenji release. All eight raw
model files in the local cache matched their expected sizes and SHA-256.

A clean Windows checkout produced the sdist with `uv build --sdist` and
the no-local-version setting. The local archive SHA-256 was
`d60ccd0a49c3ba4d3d241654084ba4ceb869756af2ac7b3420b9e9e030b6fb2e`.
The archive had 995 regular files in 1,081 entries. Extraction rejected
links, absolute paths and parent traversal. All ten overlay patches matched
the source. The Linux rebuild used a fresh extraction without Git, Clang 18,
the Bazel disk cache and `--with-cli`. Local wheel SHA-256 was
`06bfd7e2a7cd91b370ee776f0a9a548b7292646d70cf4834851eefe32cbedd62`.

The installed local wheel passed offline smoke with native and runfiles
overrides unset and ICU_DATA pointing to an absent directory. With PyArrow
27.0.0, each README passed seven doctest examples, the analyzer block and
seven CLI commands on generated fixtures. Sequential and parallel files
were byte identical. The migration examples passed the Python converter,
corpus and Tenji commands and the reverse Parquet retry. Only the failed
row was returned, preserving the expected ID.

### Development distributions

The [CI run](https://github.com/ayutaz/pymecari/actions/runs/51862900561)
and [official CLI comparison](https://github.com/ayutaz/pymecari/actions/runs/51862903735)
passed on the same commit as the successful [wheel build](https://github.com/ayutaz/pymecari/actions/runs/51862891723).
The install matrix exercised CPython 3.11–3.15 and free-threaded 3.13t–3.15t. The [distribution record](distribution-b5bf693.json) lists each archive,
its SHA-256, the GitHub artifact digest for each wheel and link report,
the packaged library hash, exports, dynamic imports and license digests.
The sdist was built locally from the same source. All seven archives passed
the content and version checks. No tag was created.

All six downloaded wheels and their native input archives matched the
GitHub ZIP digests. Each recorded 19 matched license files. All 100
[configured repository mappings](components-b5bf693.json) across the six
wheels matched the reviewed catalog. The Python build hooks recorded
setuptools 84.2.1, setuptools-scm 10.3.4 and wheel 0.48.0 for each build.
The [partial SPDX inventory](configured-spdx-b5bf693.json) contains 24
packages, including the seven distributions. The [OSV responses](osv-b5bf693.json)
returned no IDs for the six native Git commit pins and those three Python
tools at the recorded query time. This excludes non-commit versions,
header-only code, build toolchains and the final linker retention analysis.
<!-- TODO(verify): complete the dependency closure and repeat the scan on release artifacts. -->

The local Linux wheel and CI manylinux x86-64 wheel contained the same
50 files. The version module, native library, WHEEL and RECORD differed.
The configured inputs, module and lock digests matched, but the link action
keys differed. These builds establish rebuildability only.

The installed manylinux x86-64 wheel passed 753 integration tests, offline
smoke, the examples in both READMEs and the migration checks. The 30 CLI comparisons
were run separately after supplying the comparison script. They all passed
with the official CLI's normal ICU lookup. Forcing ICU_DATA to a missing
directory also on the upstream CLI caused 10 preflight failures. The
missing-path isolation check applies to the installed library.

The installed Windows x64 wheel on CPython 3.12.13 and PyArrow 27.0.0
passed the same 80 checks as the earlier Windows trial, including the
pandas 3.1.2 and pandas-free repetitions. Its pandas-enabled
format matrix also passed all 200 worker comparisons. The 50 sequential
file digests matched the Linux matrix.

### Paired checks of the CI wheels

The local manylinux comparison used the same WSL2 host, prons_pitch file,
343 sentences, three single passes and 20 batch repetitions with two
threads. Both wheels loaded offline. The first eight rounds (logical
CPUs 0, 2, 4 and 6) gave median paired time ratios of 1.159 for single
analysis and 1.263 for batch. The batch result crossed the 1.25 threshold
in report-only mode. A repeat over 12 rounds on logical CPUs 12, 14, 16 and
18 gave 1.000 and 0.932. The batch time ratios ranged from 0.557 to 1.979
and 0.444 to 2.573 respectively. Model and batch output digests matched.
Both measurements are retained because the timing result is unstable.

The [hosted paired jobs](https://github.com/ayutaz/pymecari/actions/runs/51870468620)
used Linux CPython 3.12.16, six alternating rounds and the same batch settings.
Their [baseline build](https://github.com/ayutaz/pymecari/actions/runs/51529906951)
used the v0.4.0 source commit `96d81b5` before tagging. Its wheel version
was `0.3.1.dev39`. On each architecture the native library and generated
version module differed from the published 0.4.0 wheel. This comparison
is therefore specific to those builds. Each job checked both model and
batch output hashes before computing ratios.

| Shared runner | Median single time ratio | Median batch time ratio |
|---|---:|---:|
| x86-64, Intel Xeon 6975P-C | 1.004 | 1.030 |
| ARM64, processor reported as aarch64 | 1.007 | 1.037 |

[Paired measurements](paired-b5bf693.json) include the raw times, RSS,
PSS and baseline file digests. The hosted results stayed under the timing
threshold. Each runner was shared and timing enforcement was disabled.
A dedicated repeat and a separate CPU dispatch control are still needed.

### Review boundaries

Independent reviewers checked recovery and API behavior, the selected
field representation and ABI, distribution workflows, and the audit
records. This led to filtering unsuccessful benchmark runs and checking
explicit baseline provenance. The release checklist retains the unresolved
native dependency closure, release sanitizer checks, Windows access
violation, macOS stall and performance investigations.

## Historical checkpoints

The following dated notes describe earlier snapshots. Use the checklist above and the linked evidence for the current decision.

## Fixed starting points (2026-12-24)

- Published baseline: pymecari `v0.4.0`, source
  `96d81b5d3769f8b4b081f01579017b19441270f9`.
- Working branch: `feat/v050-integration`, created from that baseline.
- Baseline Mecari: `00416d6d72baf77b68d848cb88bb68dd93cab6fe`, models
  `models-20261217`, C ABI 1 minor 4.
- Investigated Mecari candidate: `e6e47b6bf48fe26dff37d8eb224374674626a676`.
  The range contains 15 commits and 108 changed files. This is a candidate,
  not evidence that the wrapper builds or is compatible with it.
- Investigated Tenji: `18dbfae69ce89557cf8c4c9a14490e8ce2849590`;
  its Mecari override is `ff0b7ea4807b7977d67d478d5ace3a0b55405b19`.
- No open pymecari PRs were returned at the initial check. PR #83 and the
  0.4 release are no longer pending.

## Evidence boundaries

[Model asset records](model-assets.json) contain locally measured sizes and
SHA-256 values checked against each project's official `SHA256SUMS.txt`.
All seven Mecari assets in `models-20261223` equal the decoded corresponding
assets in `models-20261222`. This establishes packaging equivalence only;
it does not establish inference compatibility with `models-20261217`.
The Tenji whitespace asset is recorded separately under google/tenji.

The installed 0.4 baseline, its models and existing benchmark evidence are
preserved. New model downloads are isolated from the baseline model cache.
Windows and WSL build/model directories must remain separate.

## Resume procedure

1. Inspect `git status --short --branch`, worktrees and this ledger before
   changing any files. Preserve in-flight work and model/build directories.
2. Verify the recorded starting SHA and candidate revisions. Do not silently
   advance the target while compatibility tests are running.
3. Inspect active task results and the specific unresolved test/build logs.
4. Run changed unit tests, then native tests with explicitly selected models.
   A skip due to a missing native library/model is not acceptance evidence.
5. Continue integration and the full release gates. Do not tag, publish a
   release, upload to PyPI or deploy a public demo without new authorization.

## Recovery checkpoint (2026-12-24)

The session restarted with working-tree edits preserved. The last full Windows
unit run recorded 702 passes, 2 failures and 4 skips in the local
`.cache/v050/unit-windows.log`. Both failures concerned the model marker
contract change. The targeted model/security rerun passed 60 tests with one
POSIX-only skip; a new complete run is still required after integration.

The working submodule and native/UPSTREAM_COMMIT now select
`e6e47b6bf48fe26dff37d8eb224374674626a676`. This candidate update is uncommitted
and does not establish build or inference compatibility. Portability patches
are being rebased before the isolated WSL build. Tenji result naming and
bounded Python model reads received additional review. Real-model acceptance
remains open, as do the machine-readable parent release gates.

Recovery/build scripts and logs are under `.cache/v050/`; preserve the
independent 0.4 wheel environment, old model cache and WSL checkout.


### Earlier verification checkpoint

The fixed-source Windows CPython 3.12.13 unit run passed 754 tests with six
platform-conditional skips. The source fingerprints before and after the run
matched (`7c592a33e61857aef9f69482264693ecff8135a49bac4158cb6e600994e73d60`).
Local evidence: `.cache/v050/unit-fixed-windows.{json,xml,log}`. This is not
a native-inference or installed-wheel result.

The first Linux native build reached the final compilation actions and exposed
a Tenji `nullptr_t` namespace portability error. Patch 0008 uses
`std::nullptr_t` with the existing `<cstddef>` include. The subsequent build
found two foreign-converter compilation errors (a C++ hex escape and an
ambiguous JSON helper); both were corrected. Native build and real-model
acceptance remain pending until the next run completes.

The Linux shared library and CLI subsequently built successfully. The real-model
Tenji/foreign conversion integration subset passed 28 tests (offline, CPython
3.12.16, Clang 18). Evidence: `.cache/v050/native-new-api.log` and the WSL
`.cache/v050/native-new-api.xml`. The full integration run and C++ tests remain
open: the latter exposed test-source compilation errors being repaired without
removing the malformed-model checks.

The fixed-source Windows CPython 3.14.7 free-threaded unit rerun passed 753 tests
with seven environment-conditional skips and GIL disabled. This proves the
Python-only unit scope, not native free-threaded inference. See
`platform-compatibility.md` for the evidence and remaining checks.

The first full Linux integration run completed with **697 passed and 16 failed**
(167.19 seconds; no skips). Failures are being classified against the official
CLI: four corpus-format assertions, legacy compressed-model/mmap assumptions,
old-model golden metadata/output, and two reading expectations. None has been
waived or counted as passing. Local evidence: `.cache/v050/integration-linux.log`.

After the fixes and reviewed golden update, the full Linux integration rerun
passed **722 tests, zero failures and zero skips** (177.05 seconds). Both C++
test targets passed: **60 cases passed, three skipped**. Two skips concern
Tenji cases that the test assumed were unsupported. The float-only fixture
was unavailable for the quantized models. Later checks use actual codebooks,
exercise Tenji pronunciation constraints and assert missing foreign data. A missing explicit cache
hash-multiplier field is recorded in XML rather than counted as a tested
zero-multiplier mutation. These remaining fixture coverage limits are explicit.
Evidence: `.cache/v050/integration-linux-updated.log`, `native-retest.log`,
`capi_test.xml`, and `tenji_test.xml`.

## Earlier handoff checkpoint

- Branch: `feat/v050-integration`; the latest integration checkpoint is
  `2d8f223` (independent Tenji reference comparison). Core integration,
  preprocessing, CI and test tooling are committed through the preceding
  checkpoints; documentation and reference evidence are still being
  consolidated. This is not a frozen RC.
- Linux full integration: 722 passed; four additional staged-input routes also
  passed their actual-model smoke. The dedicated regression test has been added.
- Native targets: 60 passed and three documented skips; zero failing targets.
  The additional allocation-error handling changes also passed both native
  targets and 28 actual-model API tests in `.cache/v050/native-checked-v2`,
  preserving binaries in active runs.
- An independent Tenji reference matched all 29 conversion cases and all
  411 structured analysis cases under the same braille normalization mode.
- Corrected development wheel includes the Tenji license and passes isolated
  offline installed smoke; see `artifact-verification.md`. It is not an RC.
- The pinned-binary 1M correctness/recovery run completed with full-record
  equality across sequential, parallel and resumed outputs. The separate
  [10M stability run](../benchmarks/v0.5.0/preprocess-stability-10m.json)
  used repeated ITA sentences and completed with zero errors.
- Both Linux native targets passed under ASan with leak detection enabled.
  See [the allocator measurement notes](security-audit.md).
- Windows x64 passed focused reruns of `CapiTest.NormalizeAndMoras` and
  `FilesystemTest.GetBinaryProtoTest` on the development build. The former
  now sequences C API output writes before reading the pointers, and the
  latter writes serialized bytes in binary mode.

## PR #85 validation at `863d985`

The [local verification record](rc1-verification.json) distinguishes the
development binaries used by the test suites from the RC-versioned Linux
build used for the CLI comparison. Windows x64 rebuilt in a fresh workspace
with the Bazel disk cache enabled. Native tests reported 60 passed and three
skipped, including a cached Tenji target. The Python smoke check passed.
On Linux x86_64, the combined unit and integration run reported 1,482 passed,
three skipped and three warnings. The Linux CLI comparison matched all 411
eligible units per model in mcorpus and LTSV. The 14 excluded units and
diagnostic tokenization differences remain separate from those byte checks.

The hosted [CI](https://github.com/ayutaz/pymecari/actions/runs/51618336703),
[compatibility](https://github.com/ayutaz/pymecari/actions/runs/51618336576)
and [wheel](https://github.com/ayutaz/pymecari/actions/runs/51618349044)
runs must be checked independently before release.
