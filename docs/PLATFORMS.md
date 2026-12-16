# Supported platforms

pymecari is an **unofficial, community-maintained** Python binding for
[Google Mecari](https://github.com/google/mecari). This page lists the platforms pymecari builds wheels for
and the CI runs behind each mark in the README.

Legend: ✅ Verified / 🚧 Being verified / ❌ Not supported

| Platform | Wheel platform tag | Wheel builds | Install test (Python 3.11–3.14) | Matches official CLI |
|---|---|---|---|---|
| Linux x86_64 | `manylinux_2_27_x86_64.manylinux_2_28_x86_64` | ✅ | ✅ | ✅ |
| Linux aarch64 | `manylinux_2_27_aarch64.manylinux_2_28_aarch64` | ✅ | ✅ | ✅ |
| macOS arm64 | `macosx_11_0_arm64` | ✅ | ✅ | 🚧 |
| macOS x86_64 | `macosx_11_0_x86_64` | ✅ | ✅ | 🚧 |
| Windows x86_64 | `win_amd64` | ✅ | ✅ | 🚧 |
| Windows arm64 | `win_arm64` | ✅ | ✅ | 🚧 |

musllinux (Alpine etc.) and 32-bit platforms: ❌ no wheels.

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

Same run, 20 jobs = 5 platforms × CPython 3.11 / 3.12 / 3.13 / 3.14.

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
2. runs `tests/integration` (495 passed in every job; any skip counts as a failure),
3. repeats the smoke test with `PYMECARI_OFFLINE=1` from the cache,
4. checks that `PYMECARI_OFFLINE=1` with an empty cache raises `ModelNotFoundError`.

<!-- TODO(verify): the Linux wheels carry manylinux_2_27 / 2_28 tags, but the install tests ran only on Ubuntu 26.04 (x86_64) and 24.04 (aarch64) runners; test on an older glibc distribution. -->
<!-- TODO(verify): the macOS wheels target macOS 11.0, but the install tests ran only on macOS 15 runners. -->

### Windows arm64

Install-tested since PR #6 (commit `23163a7`), which runs the install test at the end of the macOS and Windows
wheel jobs.

- [Build wheels run 49697610921](https://github.com/ayutaz/pymecari/actions/runs/49697610921) passed on
  Python 3.11 / 3.12 / 3.13 / 3.14 (arm64 CPython, runner image `windows-11-vs2026-arm64`)
  with the same `install_test.py` steps.
- 504 passed in each version, including the golden-output test.
- The job is still marked experimental in the workflow (a failure there does not fail the run).

### Python versions

CPython 3.11, 3.12, 3.13 and 3.14 — ✅ verified by the install tests above (standard GIL builds from
`actions/setup-python`). Free-threaded builds (`3.13t` / `3.14t`) — 🚧 not tested yet.
<!-- TODO(verify): add free-threaded CPython to the install-test matrix. -->

## Embedded ICU data

ICU data is embedded in the native library (same approach as the upstream web demo), so results do not depend on
the ICU version installed on your OS.

- `build_info()["icu_data"]` was `"embedded"` in all 20 install-test jobs (5 platforms × Python 3.11–3.14) of
  [Build wheels run 49481571125](https://github.com/ayutaz/pymecari/actions/runs/49481571125).
- On Windows arm64 it was `"embedded"` too (Python 3.11–3.14,
  [Build wheels run 49697610921](https://github.com/ayutaz/pymecari/actions/runs/49697610921)).

## Source-tree CI

[CI run 49481571287](https://github.com/ayutaz/pymecari/actions/runs/49481571287) also passed:
ruff + mypy, unit tests on Python 3.11–3.14, native build + gtest on Linux x86_64, integration tests with models,
and offline mode without models.

## Matches the official CLI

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
