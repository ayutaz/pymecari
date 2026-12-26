# 0.5.0 integration work record

Status: **not release-ready**. This is an active development record, not a
release announcement. No 0.5 tag or publication is authorized by this work.

## 残課題と実施順（2026-12-26 JST）

[開発版の検証記録](develop-b5bf693.md) は `develop` の `b5bf693` までを対象とする。0.5.0 の公開は別途判定する。
[台帳](v0.5.0-ledger.json) の35項目中、28項目は開発版の対象範囲で検証済み。残る7項目はすべて P0。
各項目には実装と受入試験の両方が含まれ、件数は進捗率を表さない。

### 開発ブランチの確認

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

### 公開前の残作業

最初に配布・安全性とデータ欠損につながる問題を確認する。修正後の版を固定し、精度と性能の再測定を経て最終監査を行う。

| 優先度 | 作業 | 台帳 ID | 完了条件と次の確認 |
|---|---|---|---|
| P0 | 安全性と依存関係 | DEP-01, SAFE-01, SAFE-02 | 最終版で ASan・TSan と不正モデルの試験を再実行。各配布物の実リンク・ライセンス・SBOM・脆弱性を照合する。 |
| P0 | 前処理と復旧 | DATA-01 | [Windows のアクセス違反](security-audit.md)の原因を切り分け、入出力形式とワーカー数の組み合わせで未検証の経路を確認する。 |
| P0 | 性能と省メモリ | PERF-01, PERF-02 | [Linux の同一モデル比較](develop-b5bf693.md#paired-checks-of-the-ci-wheels)を専用環境で再現し、ARM64 での変化と選択フィールドの生成コストを切り分ける。汎用CPU経路を維持し、SIMD 変更は出力一致と実機での効果を確認できた場合に限る。 |
| P0 | 最終監査 | FINAL-01 | macOS ARM64 で発生した Python 3.13t の停止原因を調査する。修正を取り込んだ最終SHAで公開API、上流、パッチ、モデル、wheel内容を再列挙し、差分を独立レビュー。最終配布物で sdist の再ビルド、各 wheel の比較、日英の手順と移行・復旧の試験を繰り返す。CIの対象SHAと配布物のハッシュを紐付けて公開可否を再判定する。 |

### 確認済みの範囲

- [開発版の選択フィールド](develop-b5bf693.md)（API-05）。5モデルの結果を照合し、転送量・シリアライズ時間・Pythonの割り当てを計測。旧ライブラリでの代替経路も確認した。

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
