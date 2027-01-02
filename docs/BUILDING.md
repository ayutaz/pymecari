# Building pymecari from source

How to build the native library and the wheel of pymecari, an **unofficial,
community-maintained** Python binding for [Google Mecari](https://github.com/google/mecari).
It is for contributors, and for anyone who needs pymecari on a platform without
a wheel on PyPI (see [PLATFORMS.md](PLATFORMS.md)).

Status legend: ✅ Verified / 🚧 Being verified / ❌ Not supported. The local
build procedure below is 🚧; per-platform status is in [PLATFORMS.md](PLATFORMS.md).
See also: [ARCHITECTURE.md §5](ARCHITECTURE.md#5-overlay-build) (why the build
works this way) and [TROUBLESHOOTING.md](TROUBLESHOOTING.md#building-from-source).

## Quick start

**Prerequisites**

| Tool | Requirement | Notes |
|---|---|---|
| Git | any recent | The upstream source is a git submodule. |
| [Bazelisk](https://github.com/bazelbuild/bazelisk) | any recent | `build_native.py` writes `build/ws/.bazelversion` (`9.x`), so Bazelisk picks Bazel 9. |
| Clang | C++20-capable | **Required.** Upstream Mecari is clang-only (its dependency [Gloop](https://github.com/abseil/gloop)). GCC and MSVC `cl.exe` are not supported. Known to build: Xcode clang 17 (macOS), clang-cl 22.1.3 (Windows), AlmaLinux clang 22.x (manylinux_2_28). <!-- TODO(verify): minimum clang version that builds the pinned upstream commit. --> |
| Python | 3.11 or newer | For `scripts/build_native.py` and the package. |
| Disk / time | — | The first build downloads and compiles all Bazel dependencies (ICU, abseil, protobuf, ...). 🚧 <!-- TODO(verify): measured first-build time and disk usage (build/ws + Bazel output base + repository cache) per OS. --> |

**Build and install**

```bash
git clone --recursive https://github.com/ayutaz/pymecari.git
cd pymecari                         # without --recursive: git submodule update --init
python scripts/build_native.py      # builds the native library into src/pymecari/_lib/
python -m pip install -e ".[dev]"   # editable install + pytest, ruff, mypy
python -c "import pymecari; print(pymecari.__version__)"
```

**Where the library ends up** (`src/pymecari/_lib/`, change with `--out-dir`):

| OS | File |
|---|---|
| Linux | `libmecari_capi.so` |
| macOS | `libmecari_capi.dylib` |
| Windows | `mecari_capi.dll` |

- `pip install` (editable or not) runs `build_native.py` by itself when the
  library is not in `src/pymecari/_lib/` yet. Set `PYMECARI_SKIP_NATIVE_BUILD=1`
  to skip that (for example when you only change Python code and point
  `PYMECARI_NATIVE_LIB` at a library built elsewhere).
- The first call that needs a model downloads it (about 15–26 MB per model) to
  the cache directory. To stay offline, see [MODELS.md](MODELS.md).
- `third_party/mecari` is pinned to upstream commit
  `4c44452e73ad097f327999efd3e6e4d7a26811dd` for the v0.7 candidate. Do not move it as part of an
  unrelated change.

## What `build_native.py` does

1. Exports the submodule with `git archive` into `build/ws/` (in an sdist, or
   without git, the tree is copied; the pinned commit is read from
   `native/UPSTREAM_COMMIT`).
2. Applies `patches/*.patch` in lexical order (see [patches/README.md](../patches/README.md)).
3. Copies `native/` to `build/ws/pymecari_native/`.
4. Writes `build/ws/.bazelversion` and runs
   `bazelisk build --config=opt //pymecari_native:mecari_capi` inside `build/ws`.
5. Copies the shared library to `src/pymecari/_lib/` (and, with `--with-cli`,
   the official CLI to `build/bin/`).

### Patch audit

For the v0.7 candidate, apply 0001, 0002, 0004, 0007 and 0009 through 0019 to
`4c44452e`. The 0013 hunk is aligned with the updated subako-nlp include block,
0016 covers XZ and marisa-trie, and 0017 supplies the Windows CRT file predicates.
Patch 0018 reuses boundary features and accent keys within one sentence.
At `277d9a3`, patch 0018 also calls the grouped lookup interface in 0013.
Patch 0019 builds on both patches. It resolves shared boundary features
once and avoids repeating dictionary span checks for the same spelling.
For a comparison without 0018, also omit 0019. To isolate the original memo table, bypass
only its slot reads and writes after the filter check in `LookupMemo`.
Removing the entire patch would also remove the grouped resolver and
filter. The [earlier cache experiment](benchmarks/v0.7.0-perf.md#independent-cache-check)
used `b547bac`, before this dependency was introduced.
The [training kit](TRAINING.md) is built separately on Linux x86_64 and aarch64.
See the [release checks](RELEASING.md) for validation with an installed wheel.

### Optional training kit acquisition

Import and inference never download training tools.  On Linux x86_64 or aarch64, an
explicit `pymecari train --auto-tools ...` downloads the pinned
`pymecari-training-linux-<arch>.tar.gz` release asset, verifies its SHA-256
sidecar and manifest, and extracts only the expected regular files into the
training-kit cache.  Set `PYMECARI_TRAINING_KIT_URL` when testing a trusted
mirror.  `PYMECARI_TRAINING_KIT_CACHE_DIR` selects the cache root.

Set `PYMECARI_OFFLINE=1` or pass `--offline` to use a previously verified
archive without network access.  Missing or corrupt files fail before a tool
is executed.  The kit is supported on Linux x86_64 (including WSL2) and aarch64. Native
Windows and macOS training remain outside the supported release path.
In the [macOS ARM64 trial](https://github.com/ayutaz/pymecari/actions/runs/52750469205/job/163265885818)
the training target required a Gloop futex implementation that includes
`syscall.h`. The [Intel macOS trial](https://github.com/ayutaz/pymecari/actions/runs/52750469205/job/163265886029)
failed at the same include. The [Windows x64](https://github.com/ayutaz/pymecari/actions/runs/52755019349/job/163295071563)
and [Windows ARM64](https://github.com/ayutaz/pymecari/actions/runs/52755019349/job/163295071241)
trials stopped at Gloop's `poll.h` and `timeval` dependencies, respectively.
Changing headers alone cannot provide these platforms with Linux process and
synchronization semantics. The [Gloop futex implementation used in those trials](https://github.com/abseil/gloop/blob/ecf1492b40015f1958f4cf2f66a25ed0c64ddc4b/gloop/base/futex.h)
has fatal non-Linux wait paths, and [process state](https://github.com/abseil/gloop/blob/ecf1492b40015f1958f4cf2f66a25ed0c64ddc4b/gloop/base/process_state.cc)
uses POSIX signals and resource limits. A port needs a working backend or a
trainer without these dependencies, followed by end-to-end output comparison.
These failures affect training targets. The inference build uses separate targets.
Experimental builds for another host must be produced and tested separately
with `scripts/prepare_training_tools.py` and the archive checks before any
claim of support is made.

For 0.5.1, patches 0001, 0002, 0004, 0007 and 0009 through 0015 apply to
`651b2de4`. Version 0.6.0 uses the same pin and adds 0016. See the [overlay list](../patches/README.md).

#### Historical check (2026-12-25)

The ten tracked overlay patches (`0001`, `0002`, `0004`, `0007`–`0013`)
apply to a clean Mecari archive at
`e6e47b6bf48fe26dff37d8eb224374674626a676`. The effective Gloop nested order
is `gloop_emscripten.patch`, `gloop_sysinfo_wasm.patch`,
`gloop_portable.patch`, `gloop_windows.patch`,
`gloop_linux_old_headers.patch`, `gloop_windows_extra.patch`, then
`gloop_android.patch`; all seven apply to clean Gloop
`22bea88fbe1a557c0da05cbd032b3e9c1cec2d5f`. The TCMalloc nested order
(`tcmalloc_emscripten.patch`, `tcmalloc_portable.patch`,
`tcmalloc_windows.patch`) also applies at its pinned commit. The earlier
standalone Gloop failure was a test-order error: it omitted the two upstream
Gloop patches that precede `gloop_portable.patch` in the Bzlmod override.
Android remains outside pymecari's supported distribution; `0004` is retained
only as an isolated upstream/uMecari overlay.

For this audit, the outer overlays were applied with `git apply --no-index` to
a `git archive` of the pinned Mecari tree. Bazel's repository rule applies the
inner `git_override.patches` entries through `ctx.patch`; the order above is
the order recorded in the generated `MODULE.bazel`, not lexical order of the
embedded filenames.

### Options

Matches `python scripts/build_native.py --help`.

| Option | Meaning |
|---|---|
| `--config {opt,dbg,fastbuild}` | Compilation mode config (default `opt`). |
| `--extra-config NAME` | Additional `--config=NAME` (repeatable), e.g. `pymecari_static_cxx`, `asan`. |
| `--with-cli` | Also build the official CLI `//mecari:mecari_analyze_main` into `build/bin/mecari_analyze_main` (used by the compatibility tests). **Linux only**: the CLI uses Linux-only Gloop code, and the script refuses on other OSes. |
| `--test` | Also run the native gtest suite (`bazel test //pymecari_native/tests:all`). |
| `--test-arg ARG` | Extra argument for `bazel test` only (repeatable). |
| `--out-dir DIR` | Where to copy the library (default `src/pymecari/_lib`). |
| `--bin-dir DIR` | Where to copy the CLI (default `build/bin`). |
| `--ws-dir DIR` | Bazel workspace directory (default `build/ws`). |
| `--bazel PATH` | Bazel launcher (default `bazelisk`, or `$BAZEL`). |
| `--bazel-arg ARG` | Extra argument passed verbatim to `bazel build` / `bazel test` (repeatable). |
| `--macos-min VERSION` | macOS deployment target, passed as `--macos_minimum_os` (default `$MACOSX_DEPLOYMENT_TARGET`; otherwise Bazel uses the host version). |
| `--prepare-only` | Only (re)create the Bazel workspace; do not run Bazel. |
| `--skip-sync` | Do not recreate the workspace; only re-copy `native/`. |

### Environment variables

| Variable | Used by | Meaning |
|---|---|---|
| `PYMECARI_BAZEL_DISK_CACHE` | `build_native.py` | Passed to Bazel as `--disk_cache` (speeds up rebuilds). |
| `BAZEL` | `build_native.py` | Default for `--bazel`. |
| `MACOSX_DEPLOYMENT_TARGET` | `build_native.py` | Default for `--macos-min`. |
| `MECARI_TEST_MODEL_DIR` | `build_native.py --test` | Forwarded to `bazel test` with `--test_env`; the model-dependent gtests skip without it. |
| `PYMECARI_NATIVE_VERSION` | `build_native.py` | Version string compiled into the library (`pymecari_native_version` in `mecari_build_info()`). Without it, in order: `src/pymecari/_version.py` (written by setuptools-scm in wheel builds), `setuptools_scm` if importable, `PKG-INFO` of an unpacked sdist, `git describe --tags` of the pymecari checkout itself (never an enclosing repository), else `0.0.0+unknown`. |
| `PYMECARI_SKIP_NATIVE_BUILD` | `setup.py` | `1` = `pip install` / `python -m build` do not run `build_native.py`. |
| `PYMECARI_NATIVE_LIB` | pymecari at **run time** | Load this library file instead of `pymecari/_lib/...`. |

## Build a wheel

```bash
python -m pip install build
python -m build --wheel
```

The wheel contains the native library, so it is platform-specific but
Python-version-independent: it is tagged `py3-none-<platform>` (one wheel per
platform serves CPython 3.11–3.15 and the free-threaded builds).

Release wheels are built by `.github/workflows/build-wheels.yml` (called by
`release.yml` with read-only build caches by default; `no-cache: true` disables them). Each wheel is checked with
`scripts/ci/check_wheel.py` and `scripts/ci/check_native_deps.py --strict-exports`,
then install-tested on Python 3.11–3.15 and 3.13t–3.15t.

`build-wheels.yml` selects the platforms. Each call to `wheel-platform.yml`
builds one wheel, uploads its native evidence and starts its own installation
jobs. Apple Silicon tests run on the build host in two concurrent groups
(3.12/3.11/3.13/3.14 and 3.15/3.15t/3.13t/3.14t) to avoid waiting for
another Mac. Both groups must pass. Other platforms use four fresh hosts
for 3.12 alone, 3.11/3.13/3.14, 3.15/3.15t and 3.13t/3.14t.
Each interpreter gets a clean environment. Python 3.12 also handles optional
Arrow and worker checks where available. Two input formats can be checked
concurrently. Recovery and IPC repetitions still run separately. The Windows
worker-matrix report records `duration_seconds` for the complete run and
`phase_durations_seconds` for `matrix`, `recovery`, and `ipc`; use these fields
to distinguish matrix work from the stability probes when investigating a slow
wheel job. The core matrix is intentionally run before installing pandas and
the pandas matrix afterwards, so those independent-dependency checks are not
merged or run concurrently in the same virtual environment.
Inspect **Build wheels OK** and all groups for each selected platform.
The Benchmark workflow can request builds without installation tests.

For a same-repository `release/*` to `main` PR, the library build can save
its Bazel disk cache under the PR merge ref. It is unavailable to the release
build. Only pushes to `main` or `develop` save large repository archives.
Record runner queue time separately from build and test time when investigating
slow runs. A cache miss can still require a full native compilation.

| Wheel | Runner | Build environment | Post-processing |
|---|---|---|---|
| Linux x86_64 / aarch64 | `ubuntu-24.04` / `ubuntu-24.04-arm` | `manylinux_2_28` container, clang from `dnf`, `--extra-config pymecari_static_cxx` | `auditwheel repair --plat manylinux_2_28_*` |
| macOS arm64 / x86_64 | `macos-15` / `macos-15-intel` (both native) | Xcode clang, `MACOSX_DEPLOYMENT_TARGET=11.0` | `delocate-wheel` |
| Windows x64 | `windows-2025` | clang-cl bundled with Visual Studio | none (wheel copied as is) |
| Windows arm64 | `windows-11-arm` | clang-cl bundled with Visual Studio, `--extra-config windows_arm64` | none |

Repository variables (`PYMECARI_LINUX_*`, `PYMECARI_MACOS_*`, `PYMECARI_WINDOWS_*`)
can override these defaults; see the comments in `build-wheels.yml`.

## Platform notes

### Linux 🚧

- A plain host build is fine for local development. Bazel runs actions with a
  different `PATH`, so give it an absolute clang, as CI does:
  `CC="$(command -v clang)" python scripts/build_native.py`.
- For a distributable wheel, build inside a `manylinux_2_28` container. The
  image ships GCC only; CI installs clang with `dnf install -y clang lld llvm`,
  sets `CC=/usr/bin/clang`, and adds `--extra-config pymecari_static_cxx`, which
  links libstdc++ and libgcc statically (`libstdc++.a` of the image's
  gcc-toolset, preinstalled), so the library does not need `libstdc++.so.6` or
  `libgcc_s.so.1` ✅ (x86_64 and aarch64, see
  [ARCHITECTURE.md](ARCHITECTURE.md#5-overlay-build)). Outside such an image
  the config needs a `libstdc++.a` for the GCC installation clang selects
  (`clang -print-file-name=libstdc++.a`; e.g. `libstdc++-static` on
  Fedora/RHEL). `scripts/ci/check_native_deps.py` rejects a Linux wheel that
  links the C++ runtime dynamically unless `--allow-dynamic-cxx` is given.

### macOS 🚧

- Use the Xcode clang (Xcode or Command Line Tools, `xcode-select --install`);
  Bazel's default Apple toolchain picks it up.
- Pass `--macos-min 11.0` (or set `MACOSX_DEPLOYMENT_TARGET`) to match the
  release wheels; without it the library targets the host macOS version.
- Upstream `MODULE.bazel` uses GNU `sed -i` in `patch_cmds`, which fails with
  BSD `sed`. `patches/0001` replaces those commands with equivalent patch files.

### Windows 🚧

- Clang is required: use LLVM's `clang-cl` (Visual Studio "C++ Clang tools", or
  a standalone LLVM in `C:\Program Files\LLVM`). MSVC `cl.exe` cannot build
  upstream. CI sets `BAZEL_LLVM` to the LLVM directory and `BAZEL_SH` to Git Bash
  (`C:\Program Files\Git\bin\bash.exe`).
- The clang-cl flags come from `build:windows` in the workspace `.bazelrc`
  (`patches/0002`, plus `native/pymecari.bazelrc`, which links the MSVC runtime
  statically so no VC++ redistributable is needed).
- Bazel output paths are long. CI adds `startup --output_user_root=C:/_bzl` to
  the user `.bazelrc`; do the same, or enable long paths.

## Tests and the official CLI

```bash
python -m pytest tests/unit                                 # no native library needed
python scripts/build_native.py --with-cli                   # Linux only
MECARI_CLI=build/bin/mecari_analyze_main \
MECARI_TEST_MODEL_DIR=/path/to/models \
python -m pytest tests/compatibility                        # skipped unless both are set
```

`MECARI_TEST_MODEL_DIR` is a directory containing `mecari_<name>.bin` (legacy
`.bin.xz` files are accepted). All
test commands are in [CONTRIBUTING.md](../CONTRIBUTING.md#tests). If something
fails, see [TROUBLESHOOTING.md](TROUBLESHOOTING.md).

### Independent CLI comparison

`--with-cli` builds the CLI and library from the same patched source. A change
in shared code can affect both. To check patch 0018 on Linux, use two clean
pymecari checkouts with initialized submodules. Build the reference CLI at
`8e94802` and the candidate library at `b547bac`. Both pin Mecari `4c44452e`
and include patch 0013. Keep the reference build directory intact.
For the [grouped lookup comparison](benchmarks/v0.7.0-perf.md#single-call-throughput)
use `b547bac` as the reference and `277d9a3` as the candidate.
For [resolved features](benchmarks/v0.7.0-perf.md#serial-kana-with-resolved-features)
compare `24db6a7` and `6d1c757`. Keep the CLI beside its runfiles directory
and manifest so ICU can find the transliteration data.

To repeat the [serial wheel comparison](benchmarks/v0.7.0-perf.md#quality-preserving-serial-trials)
on Linux, install each wheel into a separate target directory, cache the
same prons model and choose one available logical CPU. Supply 128 warm-up
sentences and 1,000 different JSUT sentences as UTF-8 files, one per line.
Run the same command with 512 Wikipedia sentences and a new output path
for the second corpus.

```bash
python benchmarks/bench_serial_kana.py --cpu 6 --reference old --candidate new \
  --warmup warm.txt --input jsut.txt --out serial.json
```

The runner starts a fresh process for each measurement. It rejects
overlapping inputs, mismatched output digests, changes to the model or
binaries during measurement and unexpected library paths. Check both
sets and the independent CLI results before accepting a change.

From the candidate checkout, using a Python environment with the test dependencies, run the following commands.

```bash
export REFERENCE=/absolute/path/to/reference
export MECARI_TEST_MODEL_DIR=/absolute/path/to/models-20261226
(cd "$REFERENCE" && python scripts/build_native.py --with-cli)
python scripts/build_native.py --test
export MECARI_CLI="$REFERENCE/build/bin/mecari_analyze_main"
export PYMECARI_NATIVE_LIB="$PWD/src/pymecari/_lib/libmecari_capi.so"
PYMECARI_OFFLINE=1 PYTHONPATH=src python -m pytest -rs tests/compatibility/test_cli_compat.py
```

Check that all five model comparisons ran. A skipped test leaves that model
unverified. Check compact JSON, candidate order and diagnostics separately
as described in the [comparison record](benchmarks/v0.7.0-perf.md#correctness-and-remaining-costs).

## API reference site

The site (`mkdocs.yml`; guides from `docs/`, the reference generated from the docstrings with
mkdocstrings) needs no native library:

```bash
python -m pip install -r scripts/ci/requirements-docs.txt
python -m mkdocs build --strict      # writes build/site/ and build/site/ja/
python -m mkdocs serve               # http://127.0.0.1:8000/
```

English pages use `name.md`. Place the Japanese version beside each page as
`name.ja.md`. Update both titles in `mkdocs.yml` when changing the navigation.
The build checks that both files exist for every navigation entry and verifies
the main language links, search indexes and social cards.
For pages that summarize a longer record, link to the original with its language
clearly marked.

Links from `docs/` to files outside it (`../README.md`, `../examples/...`) point at the
repository on the site (`scripts/mkdocs_hooks.py`). The `Docs site` workflow (`docs.yml`) builds
it with `--strict` when its documented path filters match (`docs/`, package sources,
MkDocs configuration/hooks/requirements and the workflow). Matching pushes to `main`
also publish it to GitHub Pages: the
repository variable `PYMECARI_PAGES` is `true` and Pages uses GitHub Actions as its source. Pull
requests build the site without deploying it. A merge to `develop` does not repeat the PR jobs.

### Which checks run?

[The selector](../.github/ci/scope.py) combines the checks for all changed paths.
It considers both sides of a rename. CI fails when a selected job fails or is skipped.

| Change in a PR to `develop` | Automatic checks |
| --- | --- |
| README or skills alone | None |
| Pages content, images, styles, MkDocs configuration or docs dependencies | Strict site build |
| Unit test modules only | Lint and the changed modules on Linux. Fixtures, deletions and mixed changes run the full unit suite. |
| Benchmark or training probe scripts | Syntax, lint and unit tests. The native lookup benchmark also needs wheels. |
| Examples or notebooks | Lint, unit tests, a Linux library and the adoption and demo checks |
| Python runtime | Lint, unit tests on three operating systems, Linux integration and demos, plus docs for docstrings |
| Native, upstream, packaging or training inputs | Full CI and both Linux wheels. The official CLI comparison follows `compatibility.yml`. |
| Platform files | macOS exports or the Windows verification script select that OS. Windows patches also run Linux staging. |

Use `full-ci` on a develop PR for all six wheels. Other labels cannot start
wheel jobs or cancel an active build. The label stays effective on subsequent
commits. A package release PR to `main` uses all six platforms. After the
squash, the standalone main wheel build supplies the README badge and
Benchmark artifacts. Only Release builds wheels for a version tag.

Workflow checks validates Actions syntax and exercises the matrix selector.
Run `python -m unittest discover -s .github/ci` with Git, Bash, jq and either
Ruby or PyYAML to check routing locally. Use a manual CI run without options
for the standard suite. Selecting `native-review` or `training-platforms` runs
only those extra jobs. The manual `tenji-reference` option runs the independent
reference and upstream tests alone. Verify the ordinary comparison separately.

On 2027-01-01, the [Pages deployment](https://github.com/ayutaz/pymecari/actions/runs/53153263870)
published the illustrated guide and benchmark charts. The live site was checked
at desktop and mobile widths, including the illustration, benchmark details
and search index.

### Isolate the lookup memo on 0.7

Keep the model cache and grouped resolver in every build. In a separate worktree for the control,
disable memo allocation in the constructor, allow the membership filter to be built without a memo,
and fall through to the decoder after the filter when the memo is absent. Retain the validated-key
and fingerprint-zero guards. Disabling both allocations is a second control, with a different
memory footprint. Verify all full results and kana digests before comparing throughput. See
[the cache measurements](benchmarks/v0.7.0-perf.md#lookup-controls).
