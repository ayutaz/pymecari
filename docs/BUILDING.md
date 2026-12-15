# Building pymecari from source

pymecari is an **unofficial, community-maintained** Python binding for
[Google Mecari](https://github.com/google/mecari). Until wheels are published on
PyPI, building from source (or downloading a wheel from the GitHub Actions
artifacts) is the way to install it.

Status legend: ✅ Verified / 🚧 Being verified / ❌ Not supported.
Every procedure in this document is currently 🚧 Being verified. Concrete
versions, times and sizes marked `TODO(verify)` will be replaced with measured
values.

See also: [Architecture](ARCHITECTURE.md) (why the build works this way),
[Troubleshooting](TROUBLESHOOTING.md), [Releasing](RELEASING.md).

## 1. Prerequisites

| Tool | Requirement | Notes |
|---|---|---|
| Git | any recent | The upstream source is a git submodule. |
| [Bazelisk](https://github.com/bazelbuild/bazelisk) | any recent | Bazel itself is selected by `.bazelversion`, which `build_native.py` writes into `build/ws/` (Bazel 9.x, matching upstream CI). |
| Clang | C++20-capable | **Required.** Upstream Mecari is clang-only because of its dependency on [Gloop](https://github.com/abseil/gloop). GCC and MSVC (`cl.exe`) are not supported. <!-- TODO(verify): minimum clang version that builds the pinned upstream commit. --> |
| Python | 3.11 or newer | For `scripts/build_native.py` and the package. |
| Disk / time | — | First build downloads and compiles all Bazel dependencies (ICU, abseil, protobuf, ...). 🚧 <!-- TODO(verify): measured first-build time and disk usage (build/ws + Bazel output base + repository cache) per OS. --> |

## 2. Get the source

```bash
git clone --recursive https://github.com/ayutaz/pymecari.git
cd pymecari
# if you cloned without --recursive:
git submodule update --init
```

`third_party/mecari` is pinned to upstream commit
`8c688b865ea15adec1c7d8a7454d5dee6aa8ea95`. Do not move it as part of an
unrelated change.

## 3. Build the native library

```bash
python scripts/build_native.py
```

What it does (see [ARCHITECTURE.md §11](ARCHITECTURE.md#11-build-why-an-overlay-bazel-workspace)):

1. `git archive` the submodule into `build/ws/`.
2. Apply `patches/*.patch` in lexical order.
3. Copy `native/` to `build/ws/pymecari_native/`.
4. Write `build/ws/.bazelversion` and run
   `bazelisk build -c opt //pymecari_native:mecari_capi` inside `build/ws`.
5. Copy the shared library to `src/pymecari/_lib/`:

| OS | File |
|---|---|
| Linux | `libmecari_capi.so` |
| macOS | `libmecari_capi.dylib` |
| Windows | `mecari_capi.dll` |

Options:

| Option | Meaning |
|---|---|
| `--config opt` | Compilation mode (default `opt`). |
| `--with-cli` | Also build the official CLI `//mecari:mecari_analyze_main` into `build/bin/mecari_analyze_main[.exe]` (used by the compatibility tests). |
| `--out-dir DIR` | Where to copy the library (default `src/pymecari/_lib`). |
| `--bazel PATH` | Bazel launcher to use (default `bazelisk`). |

<!-- TODO(verify): scripts/build_native.py is still being written; sync this table with `python scripts/build_native.py --help` (it may also gain --extra-config, --test, --bin-dir, --ws-dir, --bazel-arg, --skip-sync). -->

Environment variables:

| Variable | Meaning |
|---|---|
| `PYMECARI_BAZEL_DISK_CACHE` | Passed to Bazel as `--disk_cache` (used by CI caching; also speeds up local rebuilds). |
| `PYMECARI_NATIVE_LIB` | At **run time**, load this library file instead of `pymecari/_lib/...`. Useful to test a library built elsewhere. |
| `PYMECARI_NATIVE_VERSION` | Version string compiled into the library (`pymecari_native_version` in `mecari_build_info()`). Without it, `build_native.py` uses, in order: `src/pymecari/_version.py` (written by setuptools-scm in wheel builds), `setuptools_scm` if importable, `PKG-INFO` of an unpacked sdist, `git describe --tags` of the pymecari checkout itself (never an enclosing repository), else `0.0.0+unknown`. |

## 4. Install the Python package

Editable install for development:

```bash
python -m pip install -e .
python -c "import pymecari; print(pymecari.__version__)"
```

<!-- TODO(verify): pyproject.toml does not exist yet; confirm the editable-install command, the dev extras name (e.g. `.[dev]`), and that editable installs pick up src/pymecari/_lib/. -->

The first call that needs a model downloads it (about 15–26 MB per model) to the
cache directory. To stay offline, see [MODELS.md](MODELS.md).

## 5. Build a wheel

The wheel contains the native library, so it is platform-specific but
Python-version-independent: it is tagged `py3-none-<platform>` (one wheel per
platform serves CPython 3.11–3.14).

```bash
python -m build --wheel
```

<!-- TODO(verify): confirm the wheel build command and the resulting file name / platform tag for each OS. -->

Release wheels are built in GitHub Actions and post-processed per platform:

| Platform | Build environment | Post-processing |
|---|---|---|
| Linux x86_64 / aarch64 | manylinux container via cibuildwheel | `auditwheel` |
| macOS arm64 / x86_64 | macOS runner | `delocate` |
| Windows x86_64 | Windows runner | dependency check (`dumpbin /dependents` equivalent) |

All rows are 🚧 Being verified.
<!-- TODO(verify): manylinux image tag (manylinux_2_28?), macOS deployment target, Windows toolchain; fill from the CI workflow once it is green. -->

## 6. Platform notes

### Linux 🚧

- Build inside a manylinux container for distributable wheels; a plain host
  build is fine for local development.
- The manylinux images ship GCC; Clang must be installed in the container.
  <!-- TODO(verify): how CI installs clang inside manylinux (package name / LLVM version). -->

### macOS 🚧

- Use the Apple Clang from Xcode Command Line Tools (`xcode-select --install`).
- Upstream `MODULE.bazel` uses GNU `sed -i` in `patch_cmds`, which fails with
  BSD `sed`. `patches/` removes those commands (they only matter for WASM
  builds).
- The minimum macOS version of the produced library is set by the deployment
  target. <!-- TODO(verify): MACOSX_DEPLOYMENT_TARGET used for release wheels, and whether x86_64 is built natively or cross-compiled on arm64. -->

### Windows 🚧

- Clang is required: use LLVM's `clang-cl` (Visual Studio "C++ Clang tools" or
  a standalone LLVM install). MSVC `cl.exe` cannot build upstream.
  <!-- TODO(verify): exact Bazel flags / toolchain selection used on Windows (e.g. --compiler=clang-cl). -->
- `patches/` contains the minimum changes needed for Windows (the upstream
  `patch_cmds` require `bash` and GNU `sed`).
- Bazel output paths are long. Enable long paths, or set a short output root
  (`--output_user_root`, e.g. `C:\b`). <!-- TODO(verify): which workaround CI uses. -->

## 7. Running the official CLI and tests

```bash
python scripts/build_native.py --with-cli
python -m pytest tests/unit
```

<!-- TODO(verify): confirm test commands, markers and how compatibility tests (tests/compatibility) locate build/bin/mecari_analyze_main and the models. -->

If something fails, see [TROUBLESHOOTING.md](TROUBLESHOOTING.md).
