# Dependency security review

Reviewed 2026-12-24 against the repository declarations, the exact CI
requirements files, and a **temporary local `uv.lock` resolution generated
during this session**. The temporary lock was not adopted or retained. Its
recorded versions below are local resolution evidence, not the CI source of truth. This is a
declaration and applicability review; it is not a scan of
the final wheels or of the Bazel-resolved native graph. The subsequent Linux configured-dependency and ELF checks are recorded in
[the dependency audit](dependency-audit.md); final multi-platform artifact
verification remains open.


## Development artifacts at `93422ce`

The [development audit](wheel-audit-93422ce.json) covers the six CI
wheels and an sdist built locally from their source revision. Validation
with spdx-tools 0.8.5 passed for all seven individual SPDX documents and
the aggregate. It previously failed on the undefined liblzma LicenseRef.
Each document now includes the applicable backend versions. The sdist
records the contained Mecari source separately from the dependencies of
a native build. We verified the 590 vendored files, 11 patches and 17
license files against the reviewed hashes.

All 64 registry archive occurrences matched the declared SHA-256 digests.
An empty inventory or missing digest now stops the audit. The recorded OSV
queries cover the pinned revisions and direct Python backend versions.
They do not determine the effects of local patches or compiler runtimes.

The linker maps leave three repositories without separately identified
objects on Linux and macOS (FlatBuffers, TCMalloc and zlib). Windows has
the first two. Independent inspection found FlatBuffers names in the code
sections of both ELF files (78 symbols each) and both Mach-O files (93
each). Both Windows binaries contained type-name strings, weaker evidence
than a symbol in a code section. Absence of a symbol cannot exclude
inlining. Keep all configured notices. Windows runtime archives are
identified by name only.

The SPDX files passed format validation. The inventory is still partial.
<!-- TODO(verify): Review the retained code, toolchain binaries, patched sources and runtime licenses on the release set. -->

## Development artifacts at `795ad4d`

The [wheel audit](wheel-audit-795ad4d.json) covers six wheels from the
[same build](https://github.com/ayutaz/pymecari/actions/runs/52159938648).
The packaged library matched the mapped binary byte for byte in each
archive. An independent binary inspection agreed with the direct imports
in every wheel's SPDX document. The recorded sdist and its build backend
versions came from a local build of the same revision.

| Target | Configured inputs with map evidence | Attributed archive members | Verified registry archives | Direct imports |
|---|---:|---:|---:|---:|
| Linux x86_64 | 477 | direct objects | 11 | 5 |
| Linux aarch64 | 477 | direct objects | 11 | 5 |
| macOS x86_64 | 192 | 500 | 11 | 5 |
| macOS arm64 | 191 | 495 | 11 | 5 |
| Windows x64 | 190 | 463 | 10 | 3 |
| Windows arm64 | 189 | 462 | 10 | 2 |

- On each Windows target, 14 short names had multiple candidate libraries.
  Public symbols unique to individual COFF archives confirmed contributions
  from those archives. This does not assign every shared definition.
- The 10 additional macOS x86_64 origins and 9 arm64 origins were SDK
  text stubs. The loader resolves actual library versions on the host.
- On each Linux target, the audit hashed four startup objects and the
  selected libgcc, libgcc_eh and libstdc++ archives. SPDX records these as
  static inputs and records the OS imports separately as dynamic links.
- The 64 archive checks count the same dependencies across targets.
  All cache hits matched independently verified registry metadata.
  The 20 OSV queries returned no matches for the recorded revisions and
  Python build packages. They do not cover arbitrary patched sources,
  the complete toolchain or the end user's runtime.

The SPDX documents remain partial. Final review must cover inline code,
shared definitions, runtime and toolchain versions, patches and notices.
<!-- TODO(verify): Reconcile the frozen release artifacts and review residual risks. -->

## Development artifacts at `2b7c65d`

The [wheel audit](wheel-audit-2b7c65d.json) binds each map digest to its
build report and to the library bytes in the repaired wheel. The build
records only normalized references. It discards raw paths and symbols.
The following counts refer to the [six development wheels](https://github.com/ayutaz/pymecari/actions/runs/52087600233).

| Target | Configured inputs | Inputs with map evidence | Archive members attributed to those inputs |
|---|---:|---:|---:|
| Linux x86_64 | 982 objects | 477 | direct objects |
| Linux aarch64 | 981 objects | 477 | direct objects |
| macOS x86_64 | 273 archives | 192 | 500 |
| macOS arm64 | 273 archives | 191 | 495 |
| Windows x64 | 271 libraries | 175 | 444 |
| Windows arm64 | 271 libraries | 174 | 443 |

Linux counts nonempty input sections. Darwin counts origins of live symbols.
Windows counts origins of mapped symbols and leaves 14 ambiguous origins per
target out of the totals. Windows also lists runtime members from libcmt,
libcpmt, libucrt and libvcruntime. Linux lists startup objects and libgcc,
libgcc_eh and libstdc++ members. The macOS maps have 10 and 9 additional
unattributed origins on x86_64 and arm64 respectively. An absent entry
cannot exclude inlined code, merged sections or header contributions.
Keep the reviewed notices for all configured components.

A separate Linux x86_64 replay used the patched workspace from the earlier
`4b4f362` sdist with the new native BUILD file. All 11 registry source
digests and all 51 patch and overlay digests matched the new reports.
The replay checked archive bytes against the declared SHA-256 values
and applied 39 overlays, 12 registry patches and four workspace patches
for ICU and XZ. The re2 and googleapis module files matched the locked
registry versions. All 31,248 expected ordinary files matched the local
Bazel trees. The manifest digest covers a compact sorted JSON object of
relative filenames and SHA-256 values. This comparison excludes symlinks,
extra generated files, Git overrides and hosted runner workspaces.

The six configured SPDX documents contain 17 native components per Unix
wheel and 16 per Windows wheel, plus the wheel itself. OSV returned no
matches for the 17 upstream revisions and three build-tool versions
queried. Patch integrity does not establish advisory coverage.
<!-- TODO(verify): resolve remaining origins, runtime versions and header contributions, then repeat the full distribution review on frozen release artifacts. -->

## Development artifacts at `4b4f362`

The [six wheels](distribution-4b4f362.json) have matching RECORD entries
and hashes, expected architectures and 37 exported C functions each.
The audit compared 100 configured repository-to-wheel mappings with
bundled notices across 17 repository groups. The two Windows builds
each omit zlib. The [component list](components-4b4f362.json) and
[SPDX file](configured-spdx-4b4f362.json) cover configured inputs.
The [OSV report](osv-4b4f362.json) recorded no matches for six direct
native commits, eleven upstream revisions associated with registry inputs
and three isolated build tools. This leaves registry and local patches,
compiler/runtime inputs and exact retained code to review.

The [Linux x86-64 link map summary](local-link-4b4f362.json) applies
only to the local sdist rebuild (Ubuntu WSL2, Ryzen 9 5900X, Clang 18,
CPython 3.12.16). Relinking with an LLD map produced an identical local
library hash. Of 982 configured objects, 477 had nonempty sections in the
map. None of the 15 zlib objects had such entries. Header contributions,
merged sections and other binaries require separate analysis. The summary
also lists additional startup and libgcc objects.

## Native advisory follow-up (2026-12-26)

The extended OSV check on the development inputs at `b5bf693` flagged
[zlib 1.3.2](https://osv.dev/vulnerability/CVE-2026-85091). Both Linux
link reports list the gzwrite object. The macOS reports list the archive.
This evidence cannot establish retention or reachability in a shipped binary.

The overlay now requires [zlib 1.4](https://github.com/madler/zlib/releases/tag/v1.4).
Its [revision](https://github.com/madler/zlib/commit/99623ef7097352da7993ba614161fd6a311e046e)
includes the [upstream correction](https://github.com/madler/zlib/commit/df84af25dc1942490e1d1c899a07619152a46148).
The catalog binds the registry metadata to the lock, and retains the
registry version for the component inventory. OSV lookups by upstream
commit do not cover registry patches, downstream changes or the host runtime.
Review the [release checks](../RELEASING.md) on each final distribution.

## Current declared and locked versions

The base package has no mandatory Python dependencies. `pyarrow` and
`zstandard` are optional, and `pytest`, `ruff`, and `mypy` are development
dependencies. The local resolution records `pyarrow 27.0.0`, `pytest 9.2.0`,
`ruff 0.17.8`, `mypy 2.5.0`, and `zstandard 0.26.0`; this does not replace the
CI pins. CI currently installs `ruff==0.17.7`, `mypy==2.4.1`, and
`pytest==9.2.0` from `scripts/ci/requirements-lint.txt` and
`scripts/ci/requirements-test.txt`. Build-system requirements are declared in
`pyproject.toml`, but setuptools and wheel are not represented in either the
local application lock or CI requirements; isolated build environments must
therefore be scanned separately.

| Component | Declaration | Locked/version evidence | Finding and decision |
| --- | --- | --- | --- |
| PyArrow | `pyarrow>=15` (`arrow`, `parquet`, `dev`) | 27.0.0 | OSV CVE-2026-25087 affects Arrow C++ 15.0.0–23.0.0 when the IPC **file** pre-buffering API is enabled. The advisory states that this API is not exposed by the Python binding. pymecari uses PyArrow through Python APIs and does not enable `RecordBatchFileReader::PreBufferMetadata`; applicability is therefore not demonstrated. Keep the optional floor for compatibility, but rescan and test the selected PyArrow build before accepting untrusted files. The lock is above the fixed 23.0.1 version. |
| PyArrow (R advisory) | same | 27.0.0 | CVE-2024-52338 is an Apache Arrow R-package issue in the queried record, not evidence of a Python binding vulnerability. Do not report it as a pymecari vulnerability. |
| pytest | `pytest>=9.0.3` | 9.2.0 | OSV GHSA-6w46-j5rx-g56g / CVE-2025-71176 affects pytest through 9.0.2 on UNIX because of predictable `/tmp/pytest-of-{user}` handling. The declared floor and lock are fixed. |
| wheel | `wheel>=0.46.2` (build) | not in `uv.lock` | OSV GHSA-8rrh-rw8j-w5fx / CVE-2026-24049 affects wheel through 0.46.1. The declared floor is fixed. Verify the isolated build environment selects at least 0.46.2 (prefer the current patched release) and record it in the release SBOM. |
| setuptools | `setuptools>=84.1.0` (build) | not in `uv.lock` | Older path traversal findings are above the declared floor. A new OSV/CVE-2026-145817 record says versions through 84.2.1 can bypass exclusion patterns for NFD filenames; the public records inspected on 2026-12-24 did not provide a fixed PyPI version. Do not raise the floor to an unverified version. Release builds must use a reviewed, explicitly recorded setuptools version and must verify the produced sdist/wheel file list, especially if NFD names are introduced. |
| Ruff / mypy | `ruff>=0.6`, `mypy>=1.11` | CI 0.17.7 / 2.4.1; local resolution 0.17.8 / 2.5.0 | No applicable OSV record was found in this review. These are test/lint tools and are not runtime wheel dependencies. |
| zstandard | `zstandard>=0.22` when needed | 0.26.0 | No applicable OSV record was found in this review. It remains optional and is imported only for compressed preprocessing. |

## Evidence and limits

Primary records inspected were the OSV entries for
[CVE-2026-25087](https://osv.dev/vulnerability/CVE-2026-25087),
[GHSA-6w46-j5rx-g56g / CVE-2025-71176](https://osv.dev/vulnerability/GHSA-6w46-j5rx-g56g),
[CVE-2026-24049](https://osv.dev/vulnerability/CVE-2026-24049), and
[CVE-2026-145817](https://osv.dev/vulnerability/CVE-2026-145817). The Arrow
advisory's binding-specific statement is material: a version range alone is not
proof that the Python API reaches the vulnerable C++ call.

The following checks remain open and are release gates:

- resolve and record the actual Bazel dependency graph, including statically
  linked native libraries;
- install the isolated build requirements in a clean environment and record
  exact setuptools/wheel versions;
- generate SPDX or CycloneDX SBOMs for sdist and every wheel, including native
  components and licenses;
- rescan the exact lock, build environment and final artifacts, then retain the
  scanner version, database timestamp and raw report;
- test malformed/untrusted Arrow inputs with the selected PyArrow version and
  retain the result separately from the source-level advisory applicability.

Until these checks are complete this review must not be described as a complete
dependency or supply-chain audit.
