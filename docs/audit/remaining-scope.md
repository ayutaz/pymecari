# 0.5.0 integration work record

Status: **not release-ready**. This is an active development record, not a
release announcement. No 0.5 tag or publication is authorized by this work.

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

## Required work still open

The [machine-readable ledger](v0.5.0-ledger.json) tracks parent requirements.
Child tests and evidence must be added as each implementation is inspected;
the initial parent list is not a claim of a complete semantic audit.

- Upstream/patch migration and six-platform clean builds.
- Five-model compatibility and semantic validation, including static cache data.
- Complete Tenji conversion and position mapping, auxiliary APIs and lifecycle.
- Native selectable output, profiling and verified parallel safety.
- Expanded preprocessing formats, error handling and full-output recovery.
- Independent official comparisons, quality and scale measurements.
- Sanitizers, fuzzing, dependency/SBOM review and installed RC verification.
- Documentation/example migration and independent final audit.

No open P0/P1 requirement is waived by this list. No unsupported feature is
relabeled complete. New platform support, a new training service, another
language SDK and integration into external TTS applications are outside the
requested implementation scope; their effects on existing paths still need
inspection.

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

## Priority adjustment (2026-12-24)

The user requested spending less time on low-return work and prioritizing the
critical path. Further API and audit-framework expansion is paused. Work now
focuses on successful native builds, actual five-model/Tenji behavior, data
integrity and resume, and installed artifacts. Existing unfinished checks remain
explicitly open; this change does not turn unexecuted tests into passes.


### Current verification checkpoint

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
Tenji capabilities it does not provide; the malformed float-weight fixture
was unavailable in the current quantized models. A missing explicit cache
hash-multiplier field is recorded in XML rather than counted as a tested
zero-multiplier mutation. These remaining fixture coverage limits are explicit.
Evidence: `.cache/v050/integration-linux-updated.log`, `native-retest.log`,
`capi_test.xml`, and `tenji_test.xml`.

## Active handoff checkpoint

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
