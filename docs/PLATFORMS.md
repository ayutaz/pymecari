# Supported platforms

pymecari is an **unofficial, community-maintained** Python binding for
[Google Mecari](https://github.com/google/mecari). This page lists the platforms pymecari builds wheels for
and the CI runs that verified them.

Legend: ✅ Verified / 🚧 Being verified / ❌ Not supported

## v0.7.0 candidate support and distribution audit

The candidate keeps the v0.6.0 inference matrix. The configured wheel targets
are Linux x86_64 and aarch64, macOS arm64 and x86_64, and Windows x64 and
arm64. The install matrix covers CPython 3.11--3.15 and free-threaded
3.13t--3.15t. Python 3.16 and 3.16t are Linux x86_64 informational jobs and
are not part of the support promise until that Python release is supported by
the package and its dependencies.

The table records the [`6b0a334` distribution tests](audit/v070.md).
Patch 0018 came later. Its [local tests](benchmarks/v0.7.0-perf.md#native-feature-reuse)
cover Linux x86_64 under WSL2. On Windows only patch application was checked.
<!-- TODO(verify): Repeat the distribution matrix and training checks with 0018. -->

| Capability | Candidate status | Boundary |
|---|---|---|
| Inference wheels | [Candidate verified](audit/v070.md) | Six development wheels passed 48 install tests. Tag builds still require separate verification |
| Free-threaded Python | [Candidate verified](audit/v070.md) | All 18 free-threaded interpreters retained the disabled GIL |
| Optional Arrow / Parquet | 🚧 platform-dependent | The optional dependency is not required by the base install. Windows ARM64 remains excluded where no compatible Arrow wheel exists |
| Training kit | [Linux candidate verified](audit/v070.md) | Training and reload passed on x86_64 and aarch64. Windows and macOS training are unsupported |
| musllinux / Alpine | ❌ | No musllinux wheel or validated source build is provided |

The v0.7 candidate pins Mecari `4c44452e`, Gloop
`22bea88fbe1a557c0da05cbd032b3e9c1cec2d5f`, and Subako NLP
`44921e5e8d7a62875551f6dbada50edb667d1943`. The native catalog contains 17
reviewed components, their license identifiers and notice digests. The CI
release evidence scripts bind the catalog to the Bazel module lock, configured
link inputs, packaged native library and per-archive SPDX reports. The [candidate audit](audit/v070-platform-audit.md) covers six wheels and a
matching sdist. Static-link attribution remains partial.

The candidate has not been published. Do not treat the inherited v0.6.0
release links below as v0.7 evidence.

## v0.6.0 release evidence

The [Release workflow](https://github.com/ayutaz/pymecari/actions/runs/53086910439)
for `9151e785835917625d07e78793386ed6cff4a664` tested six wheels on
Linux x86_64 and aarch64, macOS arm64 and x86_64, and Windows x64 and arm64.
Each passed installation on CPython 3.11–3.15 and 3.13t–3.15t.
All 48 combinations passed online retrieval, offline reuse and missing-model checks.
The 18 free-threaded combinations kept the GIL disabled. Optional Arrow on
Windows ARM64 was excluded. The macOS Intel job for 3.13t and 3.14t passed
on retry after interpreter setup failed on the first attempt.

See the [publication record](RELEASING.md#060-publication-record) and
[compatibility checks](audit/v060.md#pr-117).

## 0.6 training kit

The optional x86_64 kit was tested on Ubuntu 24.04 x86_64 and Ubuntu 24.04
under WSL2. It requires the glibc loader, glibc, libgcc_s and libstdc++.
The released x86_64 kit references symbols up to GLIBC_2.27, GLIBCXX_3.4.21 and
CXXABI_1.3.11. These are ELF requirements. Older distributions have
not been qualified. The manylinux tags apply only to inference wheels.
See the
[kit and wheel checks](audit/v060.md) for the tested builds and the
[offline example](TRAINING.md) for setup. Inference requires no training tools.
The separate Linux aarch64 archive passed offline training on Ubuntu 24.04 ARM64. Its
[ELF requirements](TRAINING.md) differ from the x86_64 archive. Native
Windows and macOS training are outside this release.

## v0.5.1 release evidence

The [Release workflow](https://github.com/ayutaz/pymecari/actions/runs/52457614139)
for `1d6aba14b0e800b41540cf39a4d3fad8f0c82ae1` built six wheels and passed
all 48 installation checks. Each platform ran CPython 3.11 through 3.15
and free-threaded 3.13t through 3.15t. Each interpreter passed online
model retrieval, offline reuse and the empty-cache error check. The
free-threaded checks also verified that the GIL stayed disabled.

| Platform | x86_64 job | Arm64 job |
|---|---|---|
| Linux | [8 passed](https://github.com/ayutaz/pymecari/actions/runs/52457614139/job/162320641931) | [8 passed](https://github.com/ayutaz/pymecari/actions/runs/52457614139/job/162320641932) |
| macOS | [8 passed](https://github.com/ayutaz/pymecari/actions/runs/52457614139/job/162281189999) | [8 passed](https://github.com/ayutaz/pymecari/actions/runs/52457614139/job/162281189940) |
| Windows | [8 passed](https://github.com/ayutaz/pymecari/actions/runs/52457614139/job/162281189946) | [8 passed](https://github.com/ayutaz/pymecari/actions/runs/52457614139/job/162281189927) |

[CI](https://github.com/ayutaz/pymecari/actions/runs/52417739837)
and the [five-model CLI comparison](https://github.com/ayutaz/pymecari/actions/runs/52417739771)
on Linux x86_64 and aarch64 passed on the same revision.
See the [publication record](RELEASING.md#051-publication-record) for the PyPI checks.

## v0.5.0 release evidence

The [tagged Release workflow](https://github.com/ayutaz/pymecari/actions/runs/52296159070)
at `ca3a925328664001b4d806c8dd187228ac892ca5` passed all six wheel builds
and 48 installation checks. Each linked job tested CPython 3.11, 3.12,
3.13, 3.14, 3.15, 3.13t, 3.14t and 3.15t. Each interpreter passed online
model retrieval, offline reuse, empty-cache errors and Tenji conversion.
The three free-threaded interpreters per platform kept the GIL disabled.

| Platform | Installation results | Optional PyArrow matrix on CPython 3.12 |
|---|---|---|
| Linux x86_64 | [8 passed](https://github.com/ayutaz/pymecari/actions/runs/52296159070/job/161810131134) | Passed |
| Linux aarch64 | [8 passed](https://github.com/ayutaz/pymecari/actions/runs/52296159070/job/161810130983) | Passed |
| macOS arm64 | [8 passed](https://github.com/ayutaz/pymecari/actions/runs/52296159070/job/161735654777) | Passed |
| macOS x86_64 | [8 passed](https://github.com/ayutaz/pymecari/actions/runs/52296159070/job/161735654750) | Passed |
| Windows x86_64 | [8 passed](https://github.com/ayutaz/pymecari/actions/runs/52296159070/job/161735654864) | Passed with and without pandas |
| Windows arm64 | [8 passed](https://github.com/ayutaz/pymecari/actions/runs/52296159070/job/161735654764) | No PyArrow 27 wheel for this configuration |

[CI](https://github.com/ayutaz/pymecari/actions/runs/52262921152) and the
[five-model official CLI comparison](https://github.com/ayutaz/pymecari/actions/runs/52262921103)
also passed on the same source revision. The CLI comparison covered Linux
x86_64 and aarch64. See [Releasing](RELEASING.md) for published checksums
and [migration notes](MIGRATING_0_5.md) for the Windows and macOS caveats.

## v0.4.0 release evidence (2026-12-24 checkpoint)

v0.4.0 is published. The release source is
`96d81b5d3769f8b4b081f01579017b19441270f9`; [Releasing](RELEASING.md) records
the publication and checksum evidence. Successful release checks are tied to
that source commit:

- [Release workflow run 51548630087](https://github.com/ayutaz/pymecari/actions/runs/51548630087)
  completed successfully. Its six wheel jobs and installation checks passed,
  including CPython 3.11–3.15 and 3.13t–3.15t checks, golden outputs and
  free-threaded GIL-state checks.
- The six wheels and sdist in the public release match the GitHub assets, PyPI
  SHA256 digests and `SHA256SUMS.txt`.
- [CI run 51204365734](https://github.com/ayutaz/pymecari/actions/runs/51204365734),
  `3763257`: Linux 3.11–3.14 and Windows/macOS 3.12 unit tests passed;
  the unit jobs require optional Arrow support.
- [Official CLI comparison 51087612146](https://github.com/ayutaz/pymecari/actions/runs/51087612146),
  `5f7b27c`: both Linux architectures passed the four-model comparison.
- Local Windows 11 and WSL2 Linux x86_64 runs cover real-native columnar
  multiprocessing, output equality and restart. See the
  [development ledger](design/v0.4.0-status.md) and
  [measured environments](benchmarks/2026-12-22/README.md).

The 0.4.0 wheel install tests used the base package and test requirements.
Optional Arrow tests could be deselected. Thus the six-wheel release pass does
**not** establish native columnar or memory-planner coverage on all six platforms.
Native Arrow coverage remains explicitly limited to the environments recorded in
the [v0.4.0 benchmark report](benchmarks/2026-12-22/README.md). Hosted demos,
musllinux and other unlisted environments are outside this release's verified
scope.

## v0.5.0 candidate coverage (2026-12-25 checkpoint)

The six wheel targets include CPython 3.11–3.15 and free-threaded
3.13t–3.15t installation tests. The [Linux reference comparison](https://github.com/ayutaz/pymecari/actions/runs/51626243800)
passed on x86_64 and aarch64 at `f0a237a`. Check the [platform audit](audit/platform-compatibility.md)
for wheel coverage and the [Windows worker incident](audit/security-audit.md)
before relying on a candidate build.

Local evidence is narrower and is recorded separately in
[the v0.5 audit](audit/platform-compatibility.md) and
[the remaining-scope record](audit/remaining-scope.md):

- Windows CPython 3.12 unit tests passed, and a Windows free-threaded unit run
  confirmed that the GIL remained disabled. These are Python-only checks.
- Linux native tests and the five-model/Tenji integration checks passed in an
  isolated build, but this does not substitute for an installed wheel matrix.
- An isolated development wheel passed the online/offline Tenji smoke path;
  the artifact is not a release candidate and has not been published.

## Historical platform evidence

The matrix below records the established wheel targets. The dated runs that follow
are historical evidence, not newly executed tests of every v0.4.0 path.

| Platform | Wheel platform tag | Wheel builds | Install test (Python 3.11–3.15, 3.13t–3.15t) | Matches official CLI |
|---|---|---|---|---|
| Linux x86_64 | `manylinux_2_27_x86_64.manylinux_2_28_x86_64` | ✅ | ✅ | ✅ |
| Linux aarch64 | `manylinux_2_27_aarch64.manylinux_2_28_aarch64` | ✅ | ✅ | ✅ |
| macOS arm64 | `macosx_11_0_arm64` | ✅ | ✅ | 🚧 |
| macOS x86_64 | `macosx_11_0_x86_64` | ✅ | ✅ | 🚧 |
| Windows x86_64 | `win_amd64` | ✅ | ✅ | 🚧 |
| Windows arm64 | `win_arm64` | ✅ | ✅ | 🚧 |

musllinux (Alpine etc.) and 32-bit platforms: ❌ no wheels (why, and what to use instead:
[Alpine Linux / musl](#alpine-linux--musl-musllinux)).

Linux aarch64 is verified on GitHub's arm64 runners only, not on Graviton / Ampere / HPC hardware; see
[ARM64 (aarch64)](#arm64-aarch64).

Unless noted otherwise, the evidence below is from commit `879bfaf`, merged to `main` in PR #1 (2026-12-15).

## Wheel builds

[Build wheels run 49481571125](https://github.com/ayutaz/pymecari/actions/runs/49481571125):
all six wheels were built on GitHub-hosted runners:

- Linux in the pinned manylinux_2_28 container,
- macOS with `MACOSX_DEPLOYMENT_TARGET=11.0`,
- Windows arm64 on `windows-11-arm`.

They were repaired with auditwheel / delocate on Linux / macOS, and checked for the expected platform tag and
native library dependencies.

## Install test

Same run, 20 jobs = 5 platforms × CPython 3.11 / 3.12 / 3.13 / 3.14. That was the first run; since
PR #27 every wheel is tested on 3.11–3.15 and 3.13t–3.15t (see [Python versions](#python-versions)).

Runner images: Ubuntu 26.04 x86_64 via `ubuntu-latest`, Ubuntu 24.04 arm64, macOS 15 arm64, macOS 15 x86_64,
Windows Server 2025.

How the test works:

- The job checks out only `tests/`, `scripts/ci/` and `pyproject.toml` (no `src/`).
- `scripts/ci/install_test.py` creates a fresh venv and installs only the wheel plus pytest.
- It sets `PATH` to the venv's scripts directory, so that no C/C++ compiler
  (`cc`, `c++`, `gcc`, `g++`, `clang`, `clang++`, `cl`, `clang-cl`) can be found.

In that environment it:

1. downloads the official models (SHA256-checked) and runs a smoke test that requires the package and the native
   library to load from site-packages,
2. runs `tests/integration` (495 passed per job in that first run, unexpected skips fail the job),
3. repeats the smoke test with `PYMECARI_OFFLINE=1` from the cache,
4. checks that `PYMECARI_OFFLINE=1` with an empty cache raises `ModelNotFoundError`.

Checks start separately for each platform. The macOS arm64 build host runs
two groups concurrently. Other platforms download their wheel on four fresh
hosts. Python 3.12 handles the extra columnar tests where available. Python 3.16
and 3.16t remain informational on Linux x86_64. See the
[wheel build procedure](BUILDING.md) for the full matrix.

Older glibc
(2.28, Rocky / AlmaLinux 8) was checked by hand; see
[the manual checks](#linux-distributions-and-python-versions-manual-checks).
<!-- TODO(verify): an older glibc distribution in CI; arm64 hardware with glibc 2.28 (only QEMU so far). -->
<!-- TODO(verify): the macOS wheels target macOS 11.0, but the install tests ran only on macOS 15 runners. -->

### Windows arm64

Install-tested since PR #6 (commit `23163a7`), which runs the install test at the end of the macOS and Windows
wheel jobs.

- [Build wheels run 49697610921](https://github.com/ayutaz/pymecari/actions/runs/49697610921) passed on
  Python 3.11 / 3.12 / 3.13 / 3.14 (arm64 CPython, runner image `windows-11-vs2026-arm64`)
  with the same `install_test.py` steps.
- 504 passed in each version, including the golden-output test.
- The job was experimental at that checkpoint.

### Python versions

CPython 3.11, 3.12, 3.13, 3.14 and 3.15, and the free-threaded builds 3.13t, 3.14t and 3.15t — ✅ verified
by the install tests above on all six platforms (interpreters from `actions/setup-python`; first run in
PR #27, 2026-12-17). On the free-threaded interpreters the install test also checks that importing
pymecari and analyzing a text leave the GIL disabled (`sys._is_gil_enabled()` is `False`).

| Python | CI (install test, 6 wheels) | Notes |
|---|---|---|
| 3.11 – 3.15 | ✅ | |
| 3.13t / 3.14t / 3.15t (free-threaded) | ✅, GIL stays disabled | also checked by hand on Linux x86_64 ([manual checks](#linux-distributions-and-python-versions-manual-checks)) |
| 3.16 (pre-release) | 3.16.0a3 / 3.16.0a3t pass on linux-x86_64 (informational job, may fail without failing CI) | not supported until 3.16 is released |

The wheel is `py3-none` and the native library is loaded with `ctypes`, so it does not depend on the CPython ABI.
The free-threaded builds are marked `Free Threading :: 2 - Beta` in the package metadata: the integration tests
(including the threading tests) pass on them, but they have been in CI for a short time only.

Performance on the free-threaded builds was measured on one machine only (WSL2 Ubuntu 24.04, AMD Ryzen 9 5900X,
CPython 3.13.18t / 3.14.11t / 3.15.3t against 3.13.18 / 3.14.11 / 3.15.3, 2026-12-18; details and tables in
[BENCHMARKS.md](BENCHMARKS.md#free-threaded-python313t314t315tの性能)):

- `analyze()` called from many Python threads sharing one `Analyzer` is faster without the GIL: 4,951 texts/s
  with 24 threads on 3.14t, 1.7× the best GIL configuration (2,924 texts/s, 8 threads). On 3.13t and 3.15t the
  gain is 1.3–1.4×.
- The native-thread batch APIs (`analyze_iter`, `reading_batch`, `pymecari preprocess`) are not faster without the
  GIL; on 3.13t they are 20–30 % slower. `analyze_batch` / `accent_batch` / `g2p_batch` use Python threads when
  the GIL is disabled (+23–43 % at 24 threads in the same measurements).
- Without the GIL, one process uses more memory (peak RSS 263 MiB vs 153 MiB for 24 threads calling `analyze()`
  on 3.14t / 3.14).
- 3.14t or later is recommended over 3.13t for multi-threaded use.
- The thread-safety stress tests (`tests/integration/test_thread_safety.py`: concurrent batch calls, `close()`
  while busy, cancelling `analyze_iter`, shared analyzers) pass on 3.13t, 3.14t and 3.15t on that machine.
  They are also part of the integration suite run by the successful six-wheel
  candidate install tests linked above. These checks are not a proof of freedom
  from races under every workload.

## Linux distributions and Python versions (manual checks)

Checked on 2026-12-17 with the Linux wheels of PR #19 at commit `66ec55a`
([Build wheels run 49852886408](https://github.com/ayutaz/pymecari/actions/runs/49852886408); both Linux wheel
jobs passed, the run was cancelled later), version `0.0.1.dev74`, using
[`scripts/platform_check/`](../scripts/platform_check/run_matrix.sh) in Docker on a Windows 11 PC
(AMD Ryzen 9 5900X) with WSL2 (Ubuntu 24.04, kernel 6.18.58.1). aarch64 images ran under QEMU user-mode
emulation, not on arm64 hardware.

Each check creates a fresh venv, installs only the wheel (`pip install --no-index` for system Pythons,
`uv pip install` for uv-managed ones), and runs `smoke.py` offline (`PYMECARI_OFFLINE=1`) against a model cache
mounted **read-only** (the committed script is a tidied copy of the one used; the checks are the same). With `prons_pitch` and `readings` it checks:

- a known pronunciation,
- that `analyze_batch` / `analyze_iter` / `reading_batch` equal per-text `analyze()`,
- that the fast path equals the original JSON path,
- that 8 Python threads sharing one `Analyzer` get identical results.

Build = the CI wheel build for that architecture (manylinux_2_28 container), so it is the same for every row.

| Environment | Arch | glibc | Python | Install | Inference |
|---|---|---|---|---|---|
| Ubuntu 22.04 | x86_64 | 2.35 | 3.11.15 (uv) | ✅ | ✅ |
| Ubuntu 24.04 | x86_64 | 2.39 | 3.12.13 (uv) | ✅ | ✅ |
| Ubuntu 26.04 | x86_64 | 2.43 | 3.14.7 (uv) | ✅ | ✅ |
| Debian 12 | x86_64 | 2.36 | 3.12.13 (uv) | ✅ | ✅ |
| Debian 13 | x86_64 | 2.41 | 3.13.15 (uv) | ✅ | ✅ |
| Rocky Linux 8 | x86_64 | 2.28 | 3.12.13 (uv) | ✅ | ✅ |
| Rocky Linux 9 | x86_64 | 2.34 | 3.12.13 (uv) | ✅ | ✅ |
| AlmaLinux 8 | x86_64 | 2.28 | 3.12.13 (uv) | ✅ | ✅ |
| AlmaLinux 9 | x86_64 | 2.34 | 3.12.13 (uv) | ✅ | ✅ |
| `python:3.11-slim` (Debian 13) | x86_64 | 2.41 | 3.11.18 | ✅ | ✅ |
| `python:3.15-slim` (Debian 13) | x86_64 | 2.41 | 3.15.3 | ✅ | ✅ |
| Ubuntu 24.04 | aarch64 (QEMU) | 2.39 | 3.12.3 (system) | ✅ | ✅ |
| Debian 12 | aarch64 (QEMU) | 2.36 | 3.11.2 (system) | ✅ | ✅ |
| Rocky Linux 8 | aarch64 (QEMU) | 2.28 | 3.12.16 (`python3.12` package) | ✅ | ✅ |
| `python:3.13-slim` (Debian 13) | aarch64 (QEMU) | 2.41 | 3.13.18 | ✅ | ✅ |
| WSL2, Ubuntu 24.04 (no container) | x86_64 | 2.39 | 3.11.15, 3.12.16, 3.13.14, 3.14.7, 3.15.3 (uv) | ✅ | ✅ |
| WSL2, Ubuntu 24.04 (no container) | x86_64 | 2.39 | 3.13.18t, 3.14.11t, 3.15.3t (uv, free-threaded) | ✅ | ✅ |
| Alpine 3.22 (musl) | x86_64 | — | system `python3` | ❌ no musllinux wheel | — |

Not checked yet (🚧): Raspberry Pi OS 64-bit and other arm64 hardware (only QEMU so far), Apptainer /
Singularity, Slurm, and a real shared file system across machines.
<!-- TODO(verify): Raspberry Pi OS 64-bit on hardware, Apptainer, Slurm. -->

What these checks show for HPC-style use:

- **Offline install:** `pip install --no-index <wheel>` works with no network or compiler.
- **Models prepared in advance:** the models can be downloaded beforehand and used offline from a read-only
  cache (`PYMECARI_CACHE_DIR` + `PYMECARI_OFFLINE=1`).
- **Docker:** every row above ran in a container.

## ARM64 (aarch64)

What was verified, and where (Linux aarch64 wheel, `manylinux_2_28_aarch64`):

| Check | Where it ran | Status |
|---|---|---|
| Wheel build | `ubuntu-24.04-arm` runner, in the manylinux_2_28 aarch64 container ([Wheel builds](#wheel-builds)) | ✅ every pull request and push |
| Install test: Python 3.11–3.15, 3.13t–3.15t, `tests/integration` incl. the golden-output test, offline mode | `ubuntu-24.04-arm` runner (Ubuntu 24.04, glibc 2.39) ([Install test](#install-test)) | ✅ every pull request and push |
| Same output as the official CLI (`mcorpus` / `ltsv`, 4 models × 411 units) | `ubuntu-24.04-arm`, CLI built for aarch64 ([Compatibility run 49804702188](https://github.com/ayutaz/pymecari/actions/runs/49804702188)) | ✅ |
| Ubuntu 24.04, Debian 12, Rocky Linux 8 (glibc 2.28), `python:3.13-slim` | Docker under QEMU user-mode emulation on an x86_64 PC ([manual checks](#linux-distributions-and-python-versions-manual-checks)) | ✅ (emulated, not arm64 hardware) |
| Speed and memory on aarch64 | `benchmark.yml` has a `linux-aarch64` job on `ubuntu-24.04-arm` (added after these checks) | 🚧 no result yet |
| AWS Graviton, Ampere Altra, NVIDIA Grace, Raspberry Pi and other arm64 hardware outside GitHub Actions | — | 🚧 not checked |
| HPC nodes (Slurm, Apptainer / Singularity, shared file systems) on arm64 | — | 🚧 not checked |
<!-- TODO(verify): first linux-aarch64 result of benchmark.yml (numbers go to BENCHMARKS.md with the runner's CPU). -->
<!-- TODO(verify): Graviton / Ampere / Grace / Raspberry Pi hardware; Slurm and Apptainer on arm64. -->

The `ubuntu-24.04-arm` runner is a GitHub-hosted virtual machine. Its benchmark numbers are for reference only, like
the other GitHub-hosted runners: they do not predict the speed on a dedicated arm64 server.

## Alpine Linux / musl (musllinux)

❌ No musllinux wheel. On Alpine (or any musl-based distribution) pip cannot use the manylinux wheels, so it falls
back to the source distribution, and building that fails with the default setup.

Why there is no wheel yet (checked 2026-12-19):

- The native library is built with Bazel 9 through bazelisk. The Bazel release binaries that bazelisk downloads are
  linked against glibc: the `linux-x86_64` binary of Bazel 9.4.0 has the ELF interpreter
  `/lib64/ld-linux-x86-64.so.2` and needs `GLIBC_2.3.4`–`GLIBC_2.9` symbols. Alpine has no glibc loader, so Bazel does
  not start in a `musllinux_1_2` build container.
- Alpine packages Bazel only in the `edge/testing` repository (`bazel` 9.3.3 for x86_64 on 2026-12-19), which is
  not part of a stable Alpine release or of the `musllinux_1_2` images.
- The upstream build also pulls in a hermetic Python toolchain (`rules_python`) and other Bazel modules that have not
  been tried on musl. Cross-compiling for musl from a glibc host would need a musl C++ toolchain for Bazel
  (a musl sysroot for clang, or a zig-based toolchain) that this project does not have.

Possible paths, none tried yet (🚧):

- Build in an Alpine `edge` container with `bazel` from `edge/testing` and clang, and repair with
  `auditwheel repair --plat musllinux_1_2_x86_64`.
- Cross-compile the shared library for `x86_64-linux-musl` / `aarch64-linux-musl` from the manylinux build with a
  musl Bazel toolchain.
<!-- TODO(verify): either path; a musllinux_1_2 wheel in build-wheels.yml once one works. -->

What to do instead:

- **Use a glibc-based image**, for example `python:3.13-slim` (Debian): the manylinux wheels are tested there
  ([manual checks](#linux-distributions-and-python-versions-manual-checks)).
- **Build from source on Alpine** (untested): install Bazel 9 from `edge/testing` and clang, then build with
  `BAZEL=bazel` so that `scripts/build_native.py` uses that Bazel instead of bazelisk
  (see [BUILDING.md](BUILDING.md)). 🚧 Not tried.
  <!-- TODO(verify): building from source on Alpine with the edge/testing bazel package. -->
- `gcompat` (glibc compatibility layer) with a manylinux wheel: not tried and not recommended.

## Embedded ICU data

ICU data is embedded in the native library (same approach as the upstream web demo), so results do not depend on
the ICU version installed on your OS.

- `build_info()["icu_data"]` was `"embedded"` in all 20 install-test jobs (5 platforms × Python 3.11–3.14) of
  [Build wheels run 49481571125](https://github.com/ayutaz/pymecari/actions/runs/49481571125).
- On Windows arm64 it was `"embedded"` too (Python 3.11–3.14,
  [Build wheels run 49697610921](https://github.com/ayutaz/pymecari/actions/runs/49697610921)).

## Source-tree CI

For the 0.6 candidate see [CI and wheel evidence](audit/v060.md#pr-117).
The following early runs document how the checks were introduced.

[CI run 49481571287](https://github.com/ayutaz/pymecari/actions/runs/49481571287) also passed:
ruff + mypy, unit tests on Python 3.11–3.14, native build + gtest on Linux x86_64, integration tests with models,
and offline mode without models.

## Matches the official CLI

The [0.6 comparison](audit/v060.md#pr-117) covers five models. The following
runs predate the addition of Tenji.

[Compatibility run 49510446754](https://github.com/ayutaz/pymecari/actions/runs/49510446754)
(PR #2, commit `9c15783`, Linux x86_64 in the manylinux_2_28 container):

- For all four models, pymecari and the official `mecari_analyze_main` built from the same upstream commit
  produced byte-identical `mcorpus` and `ltsv` output for all 379 test units of `tests/data/test_sentences.tsv`.
- Tokenization, pronunciations, accent nuclei, phrase boundaries and normalized text matched in every unit.
- The only reported difference, `info:tokenization_exact=2`, is the documented merge of `㈱`-style tokens in the
  JSON API.

[Compatibility run 49804702188](https://github.com/ayutaz/pymecari/actions/runs/49804702188)
(PR #12, commit `e27bb63`) ran the same comparison on Linux x86_64 (`ubuntu-24.04`) and Linux aarch64
(`ubuntu-24.04-arm`), each in its manylinux_2_28 container, with the CLI built for that architecture:

- On both architectures, for all four models, `mcorpus` and `ltsv` output was byte-identical for all 411 test units
  of `tests/data/test_sentences.tsv`, and every compared field matched in 411/411 units. (14 sentences that are
  empty or contain LF have no single CLI line; they are only checked for pymecari errors.)
- The only reported difference was again `info:tokenization_exact=2` (the `㈱`-style merge above).

The official CLI can only be built on Linux (it uses gloop fibers), so the other rows stay 🚧.

<!-- TODO(verify): macOS / Windows can only be compared indirectly (the CLI does not build there). -->

## Same output on every platform

The benchmark run showed one JSUT sentence where Windows x64 differed from Linux / macOS.

- **Cause:** a Windows-only bug in the upstream dependency subako_nlp. Dictionary entries were decoded from the
  wrong offset because the evaluation order of function arguments is unspecified, and clang-cl evaluates right
  to left.
- **Fix:** `patches/0005-subako-nlp-entry-decoder-eval-order.patch`. With the fix, Windows x64, Linux x86_64 and
  macOS arm64 produced identical output for 5,359 sentences × 3 models
  ([probe run 49516968925](https://github.com/ayutaz/pymecari/actions/runs/49516968925)).
- The benchmark numbers quoted in the README come from
  [Benchmark run 49734974940](https://github.com/ayutaz/pymecari/actions/runs/49734974940) (commit `353bfc5`,
  with the fix): all predictions were identical on Linux x86_64, macOS arm64 and Windows x64. The previous run
  ([49481571197](https://github.com/ayutaz/pymecari/actions/runs/49481571197), before the fix) differed in one
  sentence on Windows; the accuracy figures were the same on all three platforms in both runs.
  See also [BENCHMARKS.md](BENCHMARKS.md) (Japanese).

### Golden-output test

A golden-output test (`tests/integration/test_golden_outputs.py`, 4 models × 391 sentences) now runs in the
install test. With the fix it passed on Linux x86_64 / aarch64, macOS arm64 / x86_64 and Windows x64 ×
Python 3.11–3.14 ([Build wheels run 49519496060](https://github.com/ayutaz/pymecari/actions/runs/49519496060),
PR #2, commit `668b6c2`).
