# Platform and distribution audit for 0.5.0

Status: **incomplete; no 0.5.0 release candidate is approved**.

This audit separates the published 0.4.0 evidence from the 0.5 development
work. The initial snapshot at `0c0592e86e0f60f841790991fd89cb92f7d3a538`
was an unbuilt historical checkpoint; it must not be read as the current build
state. One local checkpoint is `2d8f223`, where the Linux native library,
CLI, native tests, and actual-model integration subsets have run successfully.
The [e7354d1 run](https://github.com/ayutaz/pymecari/actions/runs/51709441395) passed all six development wheel targets. See [the current verification record](remaining-scope.md) for subsequent
Windows, sanitizer and scale tests.
Source changes must still be rechecked after the Mecari/Tenji submodules and
model manifest are frozen.

The first candidate hosted runs were cancelled before their
matrices completed: [CI 51618336703](https://github.com/ayutaz/pymecari/actions/runs/51618336703),
[compatibility 51618336576](https://github.com/ayutaz/pymecari/actions/runs/51618336576),
and [Build wheels 51618349044](https://github.com/ayutaz/pymecari/actions/runs/51618349044).
They are recorded as incomplete runs, not as passed coverage.

The subsequent `a89fc0f` [Linux compatibility run](https://github.com/ayutaz/pymecari/actions/runs/51620069133)
passed on both architectures. The [macOS ARM64 build](https://github.com/ayutaz/pymecari/actions/runs/51620069100/job/159557673676)
exposed Linux CPU-set APIs in TCMalloc. Commit `f0a237a` guards the Linux
headers and selects the portable CPU count on macOS. Its [Linux comparison](https://github.com/ayutaz/pymecari/actions/runs/51626243800) passed on both architectures. Track its
[wheel matrix](https://github.com/ayutaz/pymecari/actions/runs/51626243798)
separately from the [local sdist rebuild](sdist-verification.md).

The local Windows [worker failure](security-audit.md) is a separate release blocker.

## Published 0.4.0 evidence

The release workflow run [51548630087](https://github.com/ayutaz/pymecari/actions/runs/51548630087)
completed successfully for `96d81b5`. Its artifacts contain these six wheels
plus one sdist:

| Target | Wheel tag in the published release | CI status |
|---|---|---|
| Linux x86_64 | `manylinux_2_27_x86_64.manylinux_2_28_x86_64` | ✅ build and install test |
| Linux aarch64 | `manylinux_2_27_aarch64.manylinux_2_28_aarch64` | ✅ build and install test |
| macOS arm64 | `macosx_11_0_arm64` | ✅ build and install test on macOS 15 arm64 |
| macOS x86_64 | `macosx_11_0_x86_64` | ✅ build and install test on macOS 15 Intel |
| Windows x86_64 | `win_amd64` | ✅ build and install test on Windows Server 2025 |
| Windows arm64 | `win_arm64` | 🚧 build job was experimental (`continue-on-error`) |

The release assets are publicly listed at the [v0.4.0 release](https://github.com/ayutaz/pymecari/releases/tag/v0.4.0),
published at `2026-12-24T12:23:29Z`. The install-test composite action creates
isolated environments and tests CPython 3.11, 3.12, 3.13, 3.14, 3.15 and
free-threaded 3.13t, 3.14t and 3.15t. It also checks that the native library
comes from site-packages and that importing pymecari does not re-enable the GIL
on free-threaded interpreters. The 0.4 release run passed these checks for the
Linux wheels and for the host-built macOS/Windows wheels.

The same action deliberately installs the base wheel and test requirements,
and normally omits the optional `pyarrow` extra. The Windows x64 CPython 3.12 job additionally checks Arrow IPC worker output before and after installing pandas, following core-only smoke tests. Therefore the six-wheel
pass does not prove Parquet/Arrow execution on every target. `pyproject.toml`
keeps `pyarrow>=15` and `zstandard>=0.22` optional; the source CI installs
Arrow explicitly for unit tests. The release smoke test also predates the
0.5 Tenji conversion and auxiliary model paths.

## Current matrix and build conditions

The source of truth is [build-wheels.yml](../../.github/workflows/build-wheels.yml),
with the reusable [install-test action](../../.github/actions/install-test/action.yml):

| Area | Current behavior | Audit result |
|---|---|---|
| Required Python | `requires-python >=3.11`; classifiers 3.11–3.15 | ✅ existing, must retain |
| Free-threaded Python | 3.13t–3.15t install and GIL-state checks | ✅ existing; rerun for 0.5 |
| Python 3.16 | 3.16/3.16t informational Linux x86_64 job with `continue-on-error` | 🚧 experimental only |
| Linux x86_64/aarch64 | pinned manylinux 2.28 containers; auditwheel repair | ✅ existing |
| macOS arm64/x86_64 | macOS 15 runners, deployment target defaults to 11.0, delocate repair | ✅ build/install on runner; older macOS runtime not exercised in CI |
| Windows x86_64 | Windows Server 2025, clang-cl, no repair tool | ✅ existing |
| Windows arm64 | Windows 11 Arm runner, special `windows_arm64` config | Required by the build matrix and `check_dist.py`. Passed at `e7354d1` before enforcement. |
| musllinux/Alpine | no wheel or CI job | ❌ outside 0.5 formal support |
| Android/iOS/BSD/PyPy/WASM | no wheel or CI job | ❌ outside 0.5 formal support |
| PyArrow/zstd | Additional installed tests on CPython 3.12 after core-only checks, excluding Windows ARM64 | 🚧 verify results per build |

### Local free-threaded evidence (2026-12-24)

uv installed CPython **3.14.7+freethreaded** for Windows x86_64 in the
isolated `.cache/v050/free-threaded-env` environment. At runtime,
`sys._is_gil_enabled()` returned `False`, and importing the source package with
`PYTHONPATH=src` succeeded. The environment contained pytest 9.2.0, PyArrow
27.0.0, zstandard 0.26.0, psutil 7.2.2 and setuptools-scm 10.3.4.

After the dataset/Tenji changes were frozen, the complete unit run passed with
**753 passed, 7 skipped in 100.25 seconds**. SHA-256 manifests for 84 Python
and JSON source/test files were identical before and after the run. The skips
were the expected optional `datasets` dependency, POSIX-only fork tests, the
POSIX default model location and POSIX symlink cases. No native library was
loaded in this run, so this is core Python evidence only and does not establish
native or Tenji free-threaded support.

The install-test workflow is configured to run eight interpreters per wheel:
CPython 3.11, 3.12, 3.13, 3.14, 3.15 and free-threaded 3.13t, 3.14t, 3.15t.
Its smoke sequence is online model acquisition, integration tests, offline
smoke using the populated cache, and an empty-cache `ModelNotFoundError` check.
The hosted matrix at `e7354d1` completed the eight-interpreter sequence. The local free-threaded result above covers unit
tests only and must not be promoted to native or wheel-level GIL evidence.

The native build is driven by `scripts/build_native.py` and the local
`.github/actions/build-native` action. The wheel is `py3-none-*`; the C ABI is
loaded through `ctypes`, so the wheel does not depend on the CPython ABI. The
native artifact still has OS/architecture-specific ABI and runtime constraints,
which are checked by `check_wheel.py` and `check_native_deps.py`. Linux uses
static C++ runtime configuration by default, macOS checks the deployment target,
and Windows exports are checked against the C header.

## 0.5 checks to repeat on the final candidate

1. Freeze the new Mecari commit, Tenji commit, model release, and auxiliary
   model filenames first. The current worktree has consolidated
   `scripts/ci/fetch_models.py` onto the source manifest and requests
   `models-20261223`; CI cache keys and native test setup now use this release,
   as tested at `e7354d1`. The final run must verify
   every raw `.bin`/legacy `.bin.xz` asset with size and SHA-256 and include the
   separate `google-tenji` cache namespace.
2. Run the installed-wheel smoke test with all five analyzer models,
   `foreign_to_kana`, `PronAligner`, and the Tenji converter. Each phase must be
   run online once, then offline from the exact verified cache. A missing model
   must fail before inference with the documented exception. The smoke test must
   confirm no source-tree or `PYMECARI_NATIVE_LIB` override is being used.
3. Add a small optional-dependency job or an explicit per-platform matrix for
   `pyarrow` and zstd. Record deselection separately when upstream wheels do not
   exist (notably free-threaded and Windows ARM combinations). A six-wheel base
   install remains useful, but cannot be recorded as Arrow coverage.
4. Keep official CLI compatibility on Linux only. The CLI is not known to build
   on macOS or Windows because of its upstream gloop/InitGoogle dependency. The
   compatibility workflow should compare all five Mecari models on Linux. Tenji
   must run with `--predict_accents=false` and compare plain `mcorpus`/`ltsv`
   output; it must not require or invent pitch-accent metrics. Markup tests stay
   limited to pitch-capable models.
5. Require the Windows ARM64 build, clean install and native dependency checks.
   Record optional Arrow coverage separately from the core and Tenji tests.
6. Build and install the 0.5 sdist in a clean directory with no checkout on
   `sys.path`, then repeat the six wheel checks. Compare wheel contents, native
   exports, ICU loading, model cache layout, license files and SHA-256 manifests.
   Keep separate results for build success, install success, inference success,
   and optional dependency success.

## Explicit exclusions and remaining evidence

The following are investigation items rather than formal 0.5 wheel targets:

- Alpine/musllinux would require a separately validated musl Bazel/C++
  toolchain and a new wheel job.
- Android, iOS, BSD, PyPy and WASM require upstream/toolchain work and have no
  current distribution path.
- Raspberry Pi, Graviton, Ampere, Grace, Slurm and Apptainer are not covered by
  GitHub's arm64 runner. The aarch64 CI result must be described as runner
  evidence, not general arm64 hardware coverage.
- macOS 11 and glibc 2.28 runtime compatibility is inferred from wheel tags and
  prior manual checks; the release install tests run on current hosted images.
  A 0.5 release note must not turn those tags into a fresh runtime measurement.

No 0.5 platform claim is complete until the final pinned source SHA, model
manifest, wheel assets and all required CI run IDs are recorded together.

## Additional installed coverage

The core smoke tests run with Bazel runfile overrides removed and `ICU_DATA`
pointing at a missing directory. After core-only checks the CPython 3.12 jobs
install PyArrow 27.0.0 and zstandard 0.26.0, except on Windows ARM64,
where the PyArrow wheel was unavailable. Windows x64 additionally reruns
Arrow-to-Arrow processing after installing pandas 3.1.2. This configuration
does not extend optional coverage to every interpreter.

## Hosted development results at `129ff52`

[Build wheels](https://github.com/ayutaz/pymecari/actions/runs/51782912708)
passed all six required targets. For each wheel the job logs reported
eight successful interpreters (3.11 through 3.15 and 3.13t through 3.15t),
with online, offline and empty-cache checks for each. Each core run
reported 738 integration cases with zero disallowed skips. These counts
exclude the separate optional tests and informational prerelease job.
See [the per-platform job IDs](distribution-129ff52.json).

| CPython 3.12 target | PyArrow and zstandard cases | Additional pandas case |
|---|---:|---:|
| Linux x86-64 and aarch64, each | 8 | None |
| macOS x86-64 and arm64, each | 8 | None |
| Windows x64 | 8 | 1 |
| Windows arm64 | Excluded | None |

The optional cases used installed wheels. The earlier local
[Windows crash](security-audit.md) remains open.
<!-- TODO(verify): repeat the full matrix for the release candidate. -->
