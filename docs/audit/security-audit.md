# Security audit (v0.5.0 integration)

Status: **not release-ready**. This is a source-level audit of the working
tree on 2026-12-24. It records checked controls, concrete findings, and tests
that are still required. It is not a claim that the native library is safe for
untrusted models or arbitrarily large input.

See the [RC2 follow-up](rc2-stability.md) for converter concurrency,
sanitizer results and the Windows worker mitigation. The tables below
describe the earlier audit.

## Native checks at `4b4f362` (2026-12-26)

The [test record](native-4b4f362.json) identifies the local development
sdist by SHA-256. Its 38 native, patch and build/fuzz driver files matched the
checkout. On Ubuntu WSL2 x86-64 (Ryzen 9 5900X, Clang 18, CPython 3.12.16)
we built and tested both source trees with the pinned upstream revision.
Each row includes malformed weights, malformed static lookup data and the
per-model cases. Counts are completed tests with no skips or failures.

| Build | Git C API | Git Tenji | sdist C API | sdist Tenji |
|---|---:|---:|---:|---:|
| Optimized | 57 | 6 | 57 | 6 |
| ASan with leak detection | 57 | 6 | 57 | 6 |
| TSan | 57 | 6 | 57 | 6 |

The optimized and ASan tests disabled Bazel test-result caching. For TSan
we passed `--copt=-fsanitize=thread` and `--linkopt=-fsanitize=thread` to
both targets, checked for TSan symbols and ran each executable with
`TSAN_OPTIONS=halt_on_error=1`. The flags apply to target compilation,
including dependencies. System libraries and build tools are outside
this check.

The [bounded harness](fuzz-testing.md) ran separately with ASan and UBSan.
Each invocation used a 90-second budget. The default mode completed
1,991,183 executions from Git and 2,318,767 from the sdist. The fixed
`prons_pitch` text mode used `-max_len=128` and completed 10,730 and
11,904 respectively. Neither mode reported sanitizer errors. These counts
measure executions. Exhaustive coverage of malformed data for every model
and the aligner remains unverified. Repeat the checks on
the release snapshot and its own sdist before publication.

## Open Windows worker crash (2026-12-25)

One Windows x64 installed-wheel run failed in the Arrow IPC file to Arrow
IPC file test. The child covering rows [200, 300) exited with access violation
`0xC0000005`. The parent reported the failed shard and required a resume.
The Windows event and local dump place the fault in `ntdll!RtlAllocateHeap`
during module loading. Both the native library and PyArrow were loaded.
This is insufficient to identify the cause. No dump or machine-specific
paths are included here.

The [reproduction record](p0-verification.json) includes all three commands.
Eight isolated reruns passed, as did 12 native dataset tests in a separate
environment without pandas. These passes do not resolve the crash. Repeat
with the final Windows build, diagnostics enabled and both dependency sets.
Keep the full-suite failure visible until the cause or a fix is established.

### Windows diagnostics at `4b4f362`

On Windows x64 (Ryzen 9 5900X, CPython 3.12.13), we installed the
[PR wheel](https://github.com/ayutaz/pymecari/actions/runs/51885438317)
and the [develop wheel](https://github.com/ayutaz/pymecari/actions/runs/51902065282)
in separate environments. Each used PyArrow 27.0.0 and zstandard 0.26.0,
with `PYTHONMALLOC=debug`, `PYTHONFAULTHANDLER=1` and cached models.
We ran ten fresh pytest processes without pandas and ten with pandas
3.1.2 per wheel. Each ran the Arrow file round trip and the IPC worker
count test in `test_preprocess_columnar.py`. All [40 cases per wheel](native-4b4f362.json)
passed. The earlier failure remains unexplained. Preserve the failing
shard, exit code and diagnostic trace on recurrence.

### Development wheel retest at `129ff52`

On Windows x64, Ryzen 9 5900X and CPython 3.12.13, the installed
[development wheel](distribution-129ff52.json) passed ten model-buffer,
columnar and staged-input tests with PyArrow 27.0.0 and zstandard 0.26.0.
After installing pandas 3.1.2 the eight columnar and staged-input tests
passed again. With pandas present, 12 more fresh pytest processes ran
the Arrow-to-Arrow case with `PYTHONMALLOC=debug` and
`PYTHONFAULTHANDLER=1`. All produced identical single-process and
two-worker output within each trial. Python allocator checks have limited
visibility into the native heap. The original crash remains unexplained.
<!-- TODO(verify): isolate the cause and verify a fix before closing the incident. -->

## Scope and evidence

The review covered:

- `src/pymecari/_native.py` (ctypes declarations, buffer ownership, ABI
  negotiation, engine lifetime, UTF-8 encoding);
- `src/pymecari/models.py` (download verification, cache markers, lock files,
  XZ staging and mmap sidecar creation);
- `native/src/mecari_capi.cc`, `native/src/engine.cc`, `native/src/batch.cc`,
  and `native/include/pymecari/mecari_capi.h` (C ABI validation, XZ limits,
  FlatBuffers verification, output ownership and resource bounds);
- `src/pymecari/_arrow_io.py` and `pyproject.toml` (untrusted columnar input
  boundary and optional dependency floors);
- `THIRD_PARTY_NOTICES.md` and the pinned Mecari `MODULE.bazel` dependency
  list (licenses and the stated native dependency audit).

The OSV queries below were made against `https://api.osv.dev/v1/query` on
2026-12-24. The C++ dependency names do not have a single OSV ecosystem that
maps reliably to the exact Bazel commits, so an empty package query is not
treated as a clean bill of health. A complete release gate still needs an
SBOM generated from the actual native build and an OSV/NVD scan of that SBOM.

## Findings

### F-01: verified-model marker integrity (fixed)

The previous implementation accepted a cache file when its size and `mtime_ns`
matched the JSON marker and the marker contained the expected SHA-256
(`src/pymecari/models.py:411-421`). It did not hash the file on that path.
Both the file and its timestamp are writable by the account that owns the
cache, so a same-size replacement could preserve the recorded timestamp and
make `_is_valid_cached()` return `True` without checking the bytes.

This is reproducible without a native build:

```text
create a 32-byte file containing A, write its verified marker,
replace it with 32 bytes containing B, restore the recorded atime/mtime,
call _is_valid_cached(path, spec)
```

Observed result before the fix: `_is_valid_cached(..., use_marker=True)` returned
`True`, while the
actual SHA-256 was `425ed4e4a36b30ea21b90e21c712c649e8214c29b7eaf68089d1039c6e55384c`,
different from the marker. This matters more for the uncompressed sidecar:
the non-mmap path previously passed the modified compressed bytes to the native
loader. The normal release download still checks the digest before the marker
is written, but the cache is not an authenticity boundary after that point.

The current implementation treats the marker only as metadata and rehashes
model paths before `ensure_model()` returns them; the mmap path also retains its
explicit mapped-byte hash. Marker metadata includes the artifact identity
(filename, release and project). `tests/unit/test_models.py` reproduces the
timestamp-preserving replacement and asserts that the default validation
rejects it. The marker is therefore not an integrity boundary, although the
cache directory remains writable by its owning local account.

### F-02: adversarial raw-model validation still needs fuzz/sanitizer evidence

The public C ABI documents that `flatbuffers::Verifier` checks structure but
not the encoded dictionaries, and that a deliberately or randomly modified raw
FlatBuffer can crash the process (`native/include/pymecari/mecari_capi.h:92-99`).
`Engine::Create()` now runs the FlatBuffers verifier and semantic checks for the
feature indexer, Elias--Fano keys, floating-point weights, quantized codebooks
and weight indices (`native/src/engine.cc`). The native regression tests mutate
the static lookup cache and weight tables and assert rejection before inference
(`native/tests/capi_test.cc`). These checks remove the previously demonstrated
out-of-range cache/weight cases, but they are not a proof that every
structurally valid, attacker-controlled model is safe.

Release disposition: **still open for the security gate** until a fuzz corpus
for all five model kinds and the aligner is run under ASan/UBSan with a
separate-process timeout/crash check. Existing sanitizer results for the normal
models and the new deterministic mutation tests do not cover the full raw-model
input space.

### F-03: C ABI resource bounds (fixed)

The C ABI now rejects a text length greater than `INT32_MAX` or a non-null
length with a null text pointer through `BadText()` in
`native/src/mecari_capi.cc`. Batch calls also reject more than
`pymecari::kMaxBatchItems` (currently `1 << 20`) before traversing caller-owned
arrays or allocating result vectors, returning `MECARI_RESOURCE_EXHAUSTED`.
The public header documents the text bound.

These bounds limit the directly controllable allocation surface. They do not
provide an OS-level memory quota for a caller that submits many valid,
near-limit requests. `native/tests/capi_test.cc` covers both the oversized text
length (using an invalid pointer to ensure it is rejected before dereference)
and the oversized batch count. Allocation-failure behavior still needs an
independent sanitizer/timeout test because the native build is configured
without C++ exceptions.

### F-04: redirects were not constrained to the configured transport (fixed in working tree)

`_download_url()` still allows `http`, `https`, and `file` URLs, preserving
explicit mirror behavior. `_fetch_once()` now inspects `response.geturl()` and
rejects an HTTPS URL that ends at HTTP (or another unsupported scheme). The
final SHA-256 check remains required for every artifact.

### F-05: no release SBOM or complete cross-platform native dependency scan

`THIRD_PARTY_NOTICES.md` records the pinned native components and license texts.
It also says that the symbol/dependency check covers only the Linux x86_64
build and leaves macOS and Windows verification as TODO. No SPDX/CycloneDX SBOM
was found in the repository or current working artifacts. Therefore the
license inventory is useful but does not prove the exact contents of every
wheel. The release gate must produce an SBOM from each final wheel/native
build, compare it with the notices, and scan the actual resolved graph.

## Dependency and advisory review

The runtime core has no required Python dependencies (`pyproject.toml:7-15`).
The following floors are optional or build/test dependencies and therefore do
not affect a core-only install, but they affect users who enable the features:

| Package / constraint | OSV result for the floor or representative version | Applicability / action |
| --- | --- | --- |
| `pyarrow>=15` | OSV returned `GHSA-rgxp-2hwp-jwgg` / `CVE-2026-25087` through 23.0.0, fixed in 23.0.1. OSV also attaches `PYSEC-2024-161` / `CVE-2024-52338`, whose advisory explicitly concerns the Apache Arrow **R** package, not ordinary Python bindings. | The 2026 Arrow advisory says the vulnerable pre-buffering API is not exposed by Python/Ruby bindings, so this is not a demonstrated Python binding vulnerability. Do not claim all PyArrow versions are vulnerable or raise the floor solely from this record; test the exact selected PyArrow build when accepting untrusted files and rescan if PyArrow exposes the affected API later. The local resolution is PyArrow 27.0.0, but it is untracked and CI does not use it as a lock. |
| `zstandard>=0.22` | No OSV record was returned for queried 0.22.0 or 0.24.0. | No finding from this query; keep the optional dependency and rescan the exact lock/wheel version. |
| `setuptools>=84.1.0` (build) | OSV returned CVE-2025-47273, fixed 78.1.1; CVE-2026-59890, fixed 83.0.0; and the Windows namespace path escape `GHSA-xmj3-9gf7-h52w`, fixed 84.1.0. A newer CVE-2026-145817 record covers versions through 84.2.1 for NFD exclusion-pattern bypass. | Build-time only. The new record has no verified fixed PyPI release in this review, so do not invent a higher floor. The release build must record the exact isolated version, inspect the sdist/wheel file list, and avoid claiming full safety for NFD-named inputs until an upstream fix is verified. |
| `wheel>=0.46.2` (build) | OSV returned CVE-2026-24049 / `GHSA-8rrh-rw8j-w5fx`, fixed 0.46.2. | Build-time only; the declared floor is fixed. The isolated build must record the selected version and include it in the release SBOM. |
| `pytest>=9.0.3` (dev/CI) | OSV returned CVE-2025-71176 / `GHSA-6w46-j5rx-g56g`, fixed 9.0.3. CI pins `pytest==9.2.0`. | Test-only; the declared floor and exact CI pin are fixed. |
| `ruff>=0.6`, `mypy>=1.11` | No OSV records for the queried floor versions. | No finding from this query; rescan resolved versions. |

The optional Arrow advisory links are [OSV CVE-2026-25087](https://osv.dev/vulnerability/CVE-2026-25087)
and [OSV CVE-2024-52338](https://osv.dev/vulnerability/CVE-2024-52338). The latter
must not be reported as a Python vulnerability without the R package path.
The pinned C++ license and component list is maintained in
[`THIRD_PARTY_NOTICES.md`](../../THIRD_PARTY_NOTICES.md); its cross-platform
binary scan remains incomplete as described above.

## Controls confirmed by source review

- `_native.py` gives exported functions explicit `argtypes`/`restype` and frees
  returned buffers in `finally` blocks (`src/pymecari/_native.py:101-288,
  355-374`). ABI major and optional minor symbols are checked before use.
- Python rejects lone surrogates before crossing the boundary, while native
  `ValidateUtf8()` rejects malformed UTF-8. Inputs use explicit lengths, so an
  embedded NUL is not silently treated as the end of the input.
- XZ decode uses a fixed decoder memory limit and a decompressed output cap
  (`native/src/engine.cc:830-885`); model FlatBuffers are verified before the
  selected resources are built (`native/src/engine.cc:1010-1078`).
- Downloads check declared/received size and SHA-256 and atomically replace the
  destination (`src/pymecari/models.py:494-582`); inter-process lock files
  serialize downloads (`src/pymecari/models.py:389-432`). Marker metadata is
  rehash-backed, so it is not used as a trust shortcut (F-01 is fixed).
- Arrow/Parquet is optional and lazily imported (`src/pymecari/_arrow_io.py:78-86,
  341-387`). The code processes batches rather than deserializing Python
  objects, but the parser and its native dependency still need adversarial
  malformed-file testing.

## Verification status

| Check | Result |
| --- | --- |
| Equal-size cache replacement with preserved `mtime_ns` | **Reproduced before fix**; the default path now rehashes and rejects it (F-01). |
| Download size/digest and atomic replacement review | **Source reviewed**; no bypass found in the normal download path. |
| ctypes ownership and close/in-flight review | **Source reviewed**; returned buffers are freed in `finally`; no sanitizer proof in this audit. |
| Semantic malformed-model mutation tests | **Passed in the native candidate**; lookup-cache and weight-table mutations are rejected by `Engine::Create()` (F-02). |
| Malformed raw-model fuzzing | **Not run in this audit**; still required for F-02. |
| C ABI oversized text and batch tests | **Passed in the native candidate**; `BadText()` rejects the invalid/oversized text case and `kMaxBatchItems` rejects the oversized batch before dereference/allocation (F-03). |
| ASan / UBSan on the pinned native gtests (before RSS measurement fix) | **Executed in isolated WSL workspace**: `53 passed`, `3 skipped`, `1 failed` out of 57. No ASan/UBSan report or crash occurred. The failure was the RSS regression test under the default ASan allocator (`120.99 MiB` growth in a direct rerun; the full run measured `48.57 MiB`), above its unsanitized-oriented `40 MiB` threshold. |
| ASan + LSan native gtests after sanitizer-aware RSS measurement | **Passed**: both `capi_test` and `tenji_test` passed with `ASAN_OPTIONS=detect_leaks=1`; no ASan/UBSan/LSan report. The RSS test reported `87.6 -> 91.2 MiB` (`3.6 MiB` growth) after `__sanitizer_purge_allocator()` was called only at measurement boundaries. |
| TSan or adversarial fuzz execution | **Not run** in this audit; the dedicated fuzz harness exists but requires a separate sanitizer build and corpus run. |
| SBOM and exact six-wheel dependency scan | **Not available**; release blocker F-05. |
| OSV query of listed Python packages | **Completed** on 2026-12-24; exact resolved CI lock versions still need scanning. |

## Required follow-up before RC

The sanitizer run used the pinned Mecari `e6e47b6bf48fe26dff37d8eb224374674626a676`,
the `models-20261223` assets, `/usr/bin/clang-18`, and the isolated WSL
workspace `build/ws-v050-asan`. The full command was:

```bash
python scripts/build_native.py --bazel bazelisk \
  --ws-dir build/ws-v050-asan --out-dir .cache/v050/asan-native \
  --extra-config asan --test --bazel-arg=--jobs=4
```

The memory-test isolation rerun used the same built test binary with
`ASAN_OPTIONS=quarantine_size_mb=0:detect_leaks=1` and
`--gtest_filter=CapiModelTest.CreateDestroyRepeatedlyDoesNotGrow`.
The final full run used the default ASan quarantine with
`ASAN_OPTIONS=detect_leaks=1`; the test source calls
`__sanitizer_purge_allocator()` only before the RSS baseline and after the
workload. The ordinary build keeps the original 40 MiB RSS assertion and does
not include the sanitizer header or call.

1. Keep the F-01 timestamp-preserving replacement regression test; marker
   metadata must never become an integrity shortcut again.
2. Run the raw-model fuzz corpus under ASan/UBSan with a separate-process
   timeout/crash check for F-02; the deterministic semantic checks are already
   present.
3. Keep the F-03 boundary tests and add allocation-failure/timeout coverage;
   the deterministic text and batch bounds are implemented.
4. Keep redirect downgrade rejection and test the final URL/scheme for F-04.
5. Verify and record optional/build dependency versions (raise a floor only
   when a fixed release and compatibility evidence exist), then scan the exact
   CI environment and final wheels.
6. Generate SPDX or CycloneDX SBOMs and complete native dependency/license
   checks for Linux x86_64, Linux aarch64, macOS, and Windows.
