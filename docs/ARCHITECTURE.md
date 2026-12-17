# Architecture

pymecari is an **unofficial, community-maintained** Python binding for
[Google Mecari](https://github.com/google/mecari); it is not a Google product.
It calls the official Mecari C++ core **in-process**: a small native library
(`mecari_capi`) wraps the core behind a plain C ABI, and the Python package
loads that library with `ctypes`. Analysis results cross the boundary as JSON
and are turned into frozen dataclasses on the Python side. The native library
is built *inside* the pinned upstream source tree with Bazel, so upstream's
dependency overrides apply unchanged.

```
 Python API          pymecari: reading() / pronunciation() / accent() / g2p() / analyze()
 (src/pymecari/)     Analyzer, AnalysisResult, Token, PronPart, AccentPhrase
                     models (download, SHA256, cache)   phonemes (kana -> phonemes)
        |
        |  Python objects  (_convert.py: JSON dict -> dataclasses, byte -> str offsets)
        v
 ctypes binding      pymecari._native: load_library(), NativeEngine, normalize(), split_moras()
                     str <-> UTF-8 bytes, JSON -> dict, status code -> exception
        |
        |  C ABI: plain C99, UTF-8 + explicit length, JSON   (mecari_capi.h)
        v
 mecari_capi         libmecari_capi.so / libmecari_capi.dylib / mecari_capi.dll
 (native/)           native/src/mecari_capi.cc (C entry points), native/src/engine.{h,cc}
        |
        |  C++20, no exceptions
        v
 Mecari C++ core     third_party/mecari (git submodule, pinned 8c688b865ea15adec1c7d8a7454d5dee6aa8ea95)
                     + statically linked deps: abseil, gloop, subako_nlp, flatbuffers,
                       ICU (+ embedded data slice), xz/liblzma, re2, xxhash, marisa-trie,
                       libunibreak, libstdc++/libgcc (Linux), ...
```

The exact list of statically linked libraries and their licenses is kept in
[THIRD_PARTY_NOTICES.md](../THIRD_PARTY_NOTICES.md).
<!-- TODO(verify): confirm the final link set with `bazel cquery 'deps(//pymecari_native:mecari_capi)'` and update the box above. -->

This page describes the code as it is. Which platforms and Python versions are
verified is tracked in [PLATFORMS.md](PLATFORMS.md) and [ROADMAP.md](ROADMAP.md)
(legend: ✅ Verified / 🚧 Being verified / ❌ Not supported).

Related documents: [API reference](API.md), [Models](MODELS.md),
[Building from source](BUILDING.md), [Troubleshooting](TROUBLESHOOTING.md),
[Python API contract](design/python_api_contract.md),
[Accent semantics](design/accent_semantics.md),
[Windows native support](design/windows.md),
[Third-party notices](../THIRD_PARTY_NOTICES.md).

Contents:

1. [Python package](#1-python-package)
2. [ctypes binding](#2-ctypes-binding)
3. [C ABI](#3-c-abi)
4. [Native engine](#4-native-engine)
5. [Overlay build](#5-overlay-build)
6. [Model loading](#6-model-loading)
7. [Threading and the GIL](#7-threading-and-the-gil)
8. [Error handling](#8-error-handling)
9. [Text, UTF-8 and offsets](#9-text-utf-8-and-offsets)
10. [Other languages (future)](#10-other-languages-future)

## 1. Python package

```
src/pymecari/
  __init__.py      public API: reading(), pronunciation(), accent(), g2p(), analyze(), re-exports
  analyzer.py      Analyzer (with-statement, analyze_batch / analyze_iter / *_batch, analyze_with,
                   foreign_to_kana, close) and the shared per-model analyzers
  _native.py       ctypes loader + NativeEngine (the only module that calls the library; analyzer.py
                   only creates the ctypes cancel flag)
  _convert.py      native JSON -> types (byte -> str offsets, accent phrases); no ctypes, unit-testable
  _markup.py       forced readings and user dictionaries -> mcorpus markup (ReadingOverride, UserDictionary)
  aligner.py       PronAligner (upstream pronunciation aligner, an auxiliary model)
  models.py        model specs, download, SHA256 verification, cache, inter-process file lock, .bin for mmap
  types.py         frozen dataclasses (AnalysisResult, Token, PronPart, AccentPhrase, ModelInfo, ...)
  phonemes.py      kana -> phonemes, piper-plus prosody symbols (see PIPER_PLUS.md)
  errors.py        exception hierarchy
  cli.py           `pymecari` command (preprocess / analyze / download / info)
  __main__.py      `python -m pymecari`
  _result_cache.py SQLite cache for `pymecari preprocess --cache`
  _lib/            built native library (not in git)
  py.typed
```

`_markup.py`, `aligner.py`, `cli.py`, `__main__.py` and `_result_cache.py` are in
pymecari 0.2.0 or later.

The internal interfaces between these modules are fixed in
[design/python_api_contract.md](design/python_api_contract.md).

- **Module-level functions** use one lazily created, process-wide `Analyzer`
  per model: `reading()` uses `readings`, `pronunciation()` uses `prons`,
  `accent()` and `g2p()` use `prons_pitch`, `analyze(model=...)` defaults to
  `prons_pitch`. Creation is guarded by a lock, so concurrent first calls create
  one engine per model. They live until `pymecari.close_shared_analyzers()` (or
  process exit); a later call creates a new one.
- **No network at import time.** A model is fetched on first analysis or by
  `pymecari.download_model()`. See [MODELS.md](MODELS.md) for the cache
  location, `PYMECARI_OFFLINE` and `PYMECARI_MODEL_BASE_URL`.

Lifecycle of one analyzer:

```python
with pymecari.Analyzer("prons_pitch") as a:   # resolve model -> read bytes -> mecari_engine_create
    r = a.analyze("今日はいい天気ですね。")       # mecari_engine_analyze_json -> AnalysisResult
# __exit__ -> close() -> (after in-flight calls) mecari_engine_destroy
```

1. **Resolve the model.** `models.ensure_model()` returns a cached path whose
   size and SHA256 match, or downloads it (unless offline).
   `Analyzer(model_path=...)` loads a local `.bin.xz` / `.bin` file instead,
   with no download and no checksum.
2. **Create the engine.** The file is read into memory and passed to
   `mecari_engine_create()` (see [§6](#6-model-loading)).
3. **Analyze.** Any number of concurrent `analyze()` calls.
4. **Close.** `close()` is idempotent; later calls raise `PymecariError`. If
   `close()` is never called, `Analyzer` and `NativeEngine` both close in
   `__del__` (errors during interpreter shutdown are ignored).

## 2. ctypes binding

`src/pymecari/_native.py`:

- `load_library()` loads the library once (thread-safe). Search order:
  `$PYMECARI_NATIVE_LIB`, else `pymecari/_lib/<name>` where `<name>` is
  `libmecari_capi.so`, `libmecari_capi.dylib` or `mecari_capi.dll`.
- Every exported function gets explicit `argtypes` / `restype`.
- After loading, it compares `mecari_capi_abi_version()` with
  `EXPECTED_ABI_VERSION` (`1`) and refuses a mismatch with `NativeLibraryError`
  ("`<path>` has ABI version N, but this pymecari expects 1; reinstall pymecari
  or rebuild the native library"). A missing symbol is also a
  `NativeLibraryError`.
- Functions added in later ABI minor versions are used only when
  `mecari_capi_abi_minor_version()` is high enough (see [§3](#3-c-abi)). With an
  older library (e.g. one selected with `PYMECARI_NATIVE_LIB`), pymecari falls
  back to the older calls with the same output, or raises for features that
  need the newer library.
- Every returned buffer is copied into Python `bytes` / `str` and released with
  `mecari_free()` in a `finally` block, so no native pointer escapes into user
  code. On failure a partially produced output buffer is freed too.
- `NativeEngine` owns one `MecariEngine*` (see [§7](#7-threading-and-the-gil)).

Why a C ABI + ctypes rather than an extension module:

| Option | Decision |
|---|---|
| **C ABI + ctypes (chosen)** | The native library does not depend on the Python ABI, so one `py3-none-<platform>` wheel per platform can serve CPython 3.11–3.15, including free-threaded builds. The same `.so` / `.dylib` / `.dll` can be reused from Rust, Go and C# (Unity). ctypes releases the GIL for the duration of each foreign call. |
| pybind11 / nanobind | Needs one wheel per Python version (nanobind's stable-ABI mode requires 3.12+). Exception-centric designs fit badly with an upstream built with `-fno-exceptions`. Not reusable from other languages. |
| Hand-written CPython C API | High maintenance cost and not reusable from other languages. |

Analysis results cross the boundary as JSON generated on the C++ side and
parsed with `json.loads`. Measured per sentence: about 91 µs for the JSON
decode and 194–258 µs to build the result dataclasses, against 1.3–3.3 ms of
native analysis (WSL2, one machine; [PERFORMANCE_PROFILE.md](PERFORMANCE_PROFILE.md) §2.2).
This Python work holds the GIL. For readings only, the `pron` output format
skips JSON (`output="pron"`, `reading_batch()`; pymecari 0.2.0 or later).

CPython 3.11–3.15 and the free-threaded builds 3.13t / 3.14t / 3.15t are ✅
verified by the wheel install tests on all six platforms; see
[PLATFORMS.md](PLATFORMS.md).

## 3. C ABI

**The contract is [`native/include/pymecari/mecari_capi.h`](../native/include/pymecari/mecari_capi.h)**,
including the JSON schema of the analysis output. Read the header for exact
signatures; this section summarizes its rules.

- Plain C99. No C++ types and no exceptions cross the boundary (the core is
  built with `-fno-exceptions`).
- All text is UTF-8 with an explicit byte length. Inputs may contain embedded
  NUL. Outputs are NUL-terminated **and** come with a byte length.
- Every function returning `int` returns a status code: `MECARI_OK == 0`; the
  other values mirror `absl::StatusCode` (table in [§8](#8-error-handling)).
- On failure, `*err_msg` (if the pointer is non-NULL) receives a heap string
  that the caller releases with `mecari_free()`. On success it is set to NULL.
- No function writes to stdout/stderr or aborts on bad input.

Functions of ABI v1. This is the complete list (the same names as
`native/mecari_capi.def`). Minor versions only add functions; a binding checks
`mecari_capi_abi_minor_version()` before it uses them. A library older than
minor 1 does not have that symbol (minor 0). pymecari 0.1.0 shipped minor 0;
pymecari 0.2.0 ships minor 4.

| Minor | Function | Purpose |
|---|---|---|
| 0 | `mecari_capi_abi_version()` | ABI version of the loaded library (`1`). |
| 0 | `mecari_build_info()` | Static JSON describing the build (ABI version, native version, upstream commit, compiler, whether ICU data is embedded). **Not** freed by the caller. |
| 0 | `mecari_engine_create()` / `mecari_engine_destroy()` | Create an engine from model bytes (`.bin.xz` or raw `.bin`); destroy it. |
| 0 | `mecari_engine_info_json()` | `has_pitch_accent`, `pron_type`, `model_kind` of the loaded model. |
| 0 | `mecari_engine_analyze_json()` | Normalize + analyze + (pitch models) predict accents; tokens mapped back onto the original text. Same pipeline as the upstream web demo, without the debug lattice / visualization JSON. |
| 0 | `mecari_engine_analyze_corpus()` | The official `mecari_analyze_main` CLI pipeline, serialized as `mcorpus` or `ltsv`. Used for byte-exact compatibility tests against the official CLI. |
| 0 | `mecari_normalize()` | Mecari input normalization (`NormalizeAndRewrite`). |
| 0 | `mecari_split_moras_json()`, `mecari_count_moras()`, `mecari_is_special_pron()` | Mora utilities. |
| 0 | `mecari_free()` | Release any buffer returned by the library. |
| 1 | `mecari_capi_abi_minor_version()` | Minor version of the loaded library. |
| 1 | `mecari_engine_analyze()` | Same analysis as `mecari_engine_analyze_json()` with an output format: `MECARI_OUTPUT_JSON` (the same JSON), `MECARI_OUTPUT_COMPACT_JSON` (arrays, code point offsets and moras precomputed), `MECARI_OUTPUT_PRON` (plain text reading / pronunciation). |
| 1 | `mecari_engine_analyze_batch()` | Many texts in one call on native threads of that call (joined before it returns), results in input order, a status per item, an optional cancel flag. Returns a `MecariBatch*`. |
| 1 | `mecari_batch_view()` / `mecari_batch_destroy()` | Read a batch result (statuses, offsets, one byte buffer); release it. |
| 2 | `mecari_engine_create_ex()` | `mecari_engine_create()` with flags. `MECARI_CREATE_NO_COPY` uses an 8-byte aligned raw `.bin` (e.g. a memory mapping) in place; see [MEMORY_OPTIMIZATION.md](MEMORY_OPTIMIZATION.md). |
| 3 | `mecari_engine_analyze_markup()` | Analysis with forced readings / accents given as one line of upstream's mcorpus markup (the constraints of the CLI's `--apply_markup_constraints`). Flag `MECARI_MARKUP_IGNORE_ACCENT`. |
| 3 | `mecari_engine_analyze_markup_corpus()` | The official CLI's `mcorpus` / `ltsv` output for the same markup (compatibility tests). |
| 4 | `mecari_engine_foreign_to_kana()` | Upstream's Latin-to-kana model embedded in the analysis model, per word (`MECARI_NOT_FOUND` for tenji). |
| 4 | `mecari_pron_aligner_create()` / `mecari_pron_aligner_destroy()` | Pronunciation aligner from `mecari_pron_aligner.bin` (flags `0` or `MECARI_CREATE_NO_COPY`). |
| 4 | `mecari_pron_aligner_align()` / `mecari_pron_aligner_to_pron()` | Character alignment of a surface and its reading (`MECARI_ALIGN_ROBUST`); reading to pronunciation guided by the spelling (`MECARI_TO_PRON_TENJI`). |

The header is the specification (argument order, formats, error cases). A
`MecariPronAligner*` follows the same rules as a `MecariEngine*`: immutable
after creation, safe to share between threads, never destroyed while calls are
in flight.

**Memory ownership**

| Data | Owner | Release |
|---|---|---|
| Input text / model bytes passed to the library | Caller | Caller may free immediately after the call returns: `mecari_engine_create()` **copies** the model bytes. **Exception:** with `MECARI_CREATE_NO_COPY` (`mecari_engine_create_ex()`, `mecari_pron_aligner_create()`) and a raw, 8-byte aligned FlatBuffer, the library uses the bytes in place; the caller keeps them alive and unchanged until the engine / aligner is destroyed. XZ input is always decompressed into memory the library owns. |
| `out_json`, `out`, `err_msg` buffers | Caller (after the call) | `mecari_free()` — never the C runtime's `free()`, which may belong to a different CRT on Windows. |
| `MecariBatch*` and its views | Caller | `mecari_batch_destroy()` (**not** `mecari_free()`). Views from `mecari_batch_view()` are valid until then. |
| `mecari_build_info()` string | Library (static) | Do **not** free. |
| `MecariEngine*` / `MecariPronAligner*` | Caller | `mecari_engine_destroy()` / `mecari_pron_aligner_destroy()` exactly once (NULL is a no-op). |

Notes for other bindings (uMecari / Unity, WebAssembly) are in
[PERFORMANCE_PLAN.md §6](PERFORMANCE_PLAN.md).

Memory held by an engine is roughly the decompressed model plus the analyzer's
working structures. RSS per model is measured in [BENCHMARKS.md](BENCHMARKS.md).
<!-- TODO(verify): measure RSS per loaded model (readings, readings_pitch, prons, prons_pitch). -->

**Versioning.** `MECARI_CAPI_ABI_VERSION` (currently `1`) is bumped on **any**
incompatible change of the header **or** of the JSON schema, and the Python
side's `EXPECTED_ABI_VERSION` is bumped in the same change. Compatible additions
(a new optional JSON field, a new function) do not bump the ABI version; new
functions bump `MECARI_CAPI_ABI_MINOR_VERSION` (currently `4`). Bindings must
ignore unknown JSON fields.
<!-- TODO(verify): agree on this rule in docs/design/python_api_contract.md; the header only says "bumped on any incompatible change". -->

**Exported symbols.** Only `mecari_*` symbols are exported:
`-fvisibility=hidden` (Linux, macOS) plus a linker version script
(`native/mecari_capi.lds`) on Linux or an exported-symbols list
(`native/exported_symbols_macos.txt`) on macOS, and `__declspec(dllexport)` (via `MECARI_CAPI_BUILD`) with
`native/mecari_capi.def` on Windows. `scripts/build_native.py` refuses to build
when the `.def` file and the header disagree. ICU, abseil and the other
C++ dependencies (and, in the Linux wheels, libstdc++ and libgcc) are linked
statically, so the library does not clash with other
copies of them in the same Python process (e.g. PyTorch, TensorFlow or another
ICU user). The wheel workflow checks dependencies and exports with
`scripts/ci/check_native_deps.py --strict-exports` (`readelf` / `otool` /
`dumpbin`) after `auditwheel` (Linux) / `delocate` (macOS).
🚧 Being verified on all platforms.
<!-- TODO(verify): record `nm -D --defined-only` / `dyld_info -exports` / `dumpbin /exports` output showing only mecari_* symbols, and the shared-library dependency list per platform. -->

## 4. Native engine

- `native/src/mecari_capi.cc` implements the C entry points: NULL-pointer
  checks, conversion of `absl::Status` to a status code + message, and the
  build-info JSON. UTF-8 validation of every text input is done in the engine
  (`ValidateUtf8`) before analysis.
- `native/src/engine.{h,cc}` is an **inference-only** engine adapted from the
  upstream web demo (`mecari_web_demo_core`). Compared with the demo: no debug
  lattice / visualization JSON, the pronunciation aligner as a separate handle, a single model per
  engine, JSON serialization, and input validation for untrusted text.
- `native/src/batch.{h,cc}` runs `mecari_engine_analyze_batch()`: a pool of
  `std::thread`s created and joined inside the call, results written in input
  order into one buffer with per-item statuses (ABI minor 1).
- One-time process initialization (`EnsureLibraryInitialized()`, safe from many
  threads) silences Abseil logging (the C ABI never writes to stdout/stderr;
  Abseil is linked privately, so the host process is unaffected) and registers
  the embedded ICU data.
- The analyzer type is chosen from the model's FlatBuffer identifier: pitch
  models use `JapaneseAnalyzerLinear`, pron-only models
  `JapaneseAnalyzerLinearPronOnly`.

**ICU data.** Mecari's normalization uses ICU. As in the upstream web demo, the
required slice of ICU data is **embedded in the library** (`native/BUILD`
generates it with upstream's `build_icu_wasm_data` and compiles the engine with
`PYMECARI_EMBED_ICU_DATA=1`). At initialization the engine calls
`udata_setFileAccess(UDATA_NO_FILES)` and registers the data with
`udata_setCommonData()`. pymecari therefore never uses the operating system's
ICU, and results do not change with the ICU version installed on the machine (a
known source of output differences in re-implementations that use the OS ICU).
`build_info()["icu_data"]` reports `"embedded"` for such a build.

## 5. Overlay build

**Why build inside the upstream tree.** Upstream `MODULE.bazel` relies on
`git_override` and `single_version_override` for `abseil-cpp`, `gloop`,
`subako_nlp`, `tcmalloc`, `icu` and `xz`. Under Bzlmod, **overrides only take
effect in the root module**. If pymecari declared `mecari` as a dependency
module, those overrides would be silently ignored and the build would resolve
different versions of abseil / gloop / subako_nlp than upstream tests against.

**Steps** (`scripts/build_native.py`; usage in [BUILDING.md](BUILDING.md)):

1. **Export upstream** `third_party/mecari` (git submodule, pinned SHA) into
   `build/ws/` with `git archive`. The pinned commit is read from
   `native/UPSTREAM_COMMIT` and must match the submodule HEAD. In an sdist (no
   git) the tree is copied instead.
2. **Apply `patches/*.patch` in lexical (name) order** with `git apply -p1`, or
   with a small built-in unified-diff applier when git is not available. There
   are six patches: portability (macOS, Windows/clang-cl, old Linux headers,
   Android Bionic; 0001–0004), one Windows-only correctness fix (0005), and a
   lookup cache that speeds up inference without changing the output (0006; it
   patches gloop and subako_nlp through files in the workspace `ci/` directory
   and `MODULE.bazel`). What each one does and why is in
   [patches/README.md](../patches/README.md).
3. **Overlay `native/`** onto `build/ws/pymecari_native/`, so it becomes one
   more package of the upstream workspace, and generate `src/build_info.h`
   (package version, upstream commit).
4. **Configure Bazel**: write `build/ws/.bazelversion` (`9.x`) and append a
   `try-import` of `pymecari_native/pymecari.bazelrc` to the upstream
   `.bazelrc`. It defines `--config=pymecari_static_cxx`, which links the C++
   runtime statically into the Linux library (the Linux wheels are built with
   it), and links the MSVC runtime statically on Windows.
   Bazel links with the C driver (`CC=clang`), which ignores `-static-libstdc++`
   and gets `-lstdc++` from the toolchain's `link_libs` (as-needed, after the
   target's linkopts). So the `:static_cxx` linkopts in `native/BUILD` name
   `libstdc++.a` explicitly (the later `-lstdc++` then adds no `NEEDED` entry),
   add `-static-libgcc`, and hide the runtime archives' symbols with
   `--exclude-libs` (on top of the version script, which exports only
   `mecari_*`), so the bundled libstdc++ cannot clash with another libstdc++ in
   the Python process. `libstdc++.a` is the one of the gcc-toolset that clang
   selects in the `manylinux_2_28` image (preinstalled). ✅ Verified on
   x86_64 and aarch64 (Build wheels run 49805999011): `NEEDED` is
   `libpthread.so.0, libm.so.6, libdl.so.2, libc.so.6, ld-linux-*` (no
   `libstdc++.so.6` / `libgcc_s.so.1`, no `GLIBCXX_` / `CXXABI_` versions);
   the library grows by about 0.8 MB (x86_64 5,818,824 → 6,638,248 bytes,
   aarch64 5,991,768 → 6,841,024 bytes) and the wheel by about 0.27 MB; the
   install tests (Python 3.11–3.14, 504 tests each) pass on both.
   `ci.yml` and `scripts/ci/check_native_deps.py` fail if the C++ runtime is
   linked dynamically again.
5. **Build** `bazelisk build --config=opt //pymecari_native:mecari_capi` in
   `build/ws` (the alias picks the `.so` / `.dylib` / `.dll` target for the OS).
   Upstream's `.bazelrc` and `MODULE.bazel` overrides apply unchanged.
   `PYMECARI_BAZEL_DISK_CACHE` is passed as `--disk_cache`.
6. **Copy** the library to `src/pymecari/_lib/`.

Options: `--with-cli` also builds the official CLI
`//mecari:mecari_analyze_main` into `build/bin/` together with its runfiles
(ICU data); it only builds on Linux. `--test` runs the native gtest suite
(`//pymecari_native/tests:all`).

## 6. Model loading

Model files come from the internet, so the loader treats them as untrusted:

1. **Integrity first.** For named models, the Python layer checks size and
   SHA256 against the values of the official release
   (`https://github.com/google/mecari/releases/download/models-20261212/SHA256SUMS.txt`)
   before the bytes reach the native library. See [MODELS.md](MODELS.md).
   `Analyzer(model_path=...)` skips this check.
2. **Bounded XZ decompression.** `.bin.xz` input is detected by magic bytes.
   Decompressed output is capped (`max_decompressed_bytes`, default 512 MiB; a
   raw `.bin` larger than the cap is rejected with `MECARI_RESOURCE_EXHAUSTED`)
   and the XZ decoder memory limit is fixed at 256 MiB, so a malicious archive
   cannot exhaust memory. XZ integrity-check (CRC) failures are rejected.
3. **Aligned copy.** The FlatBuffer is copied into an 8-byte aligned buffer.
4. **Verification.** `flatbuffers::Verifier` checks the buffer for the model's
   identifier, then the engine checks that the required tables are present.
   Truncated, non-FlatBuffer, unknown-identifier and structurally broken models,
   and resource-building errors, return `MECARI_INVALID_ARGUMENT`
   (→ `ModelLoadError`). **Limit:** the Verifier only checks the FlatBuffer
   structure, not the encoded dictionaries inside it, so a deliberately or
   randomly modified *raw* `.bin` can still crash the process. Only load trusted
   models; prefer `.bin.xz` (its CRC catches accidental corruption) and the
   published SHA256.
5. **Analyzer selection** by identifier (see [§4](#4-native-engine)).

Loading is done from **bytes in memory**. pymecari does **not** use upstream's
`japanese_analyzer_file_loader.h`, because upstream documents it as not
recommended for production use, and reading from bytes lets the checks above
run before anything else touches the data.

The `tenji` model is not an officially supported target of pymecari
(experimental at most).

## 7. Threading and the GIL

- A `MecariEngine` is **immutable after creation**. All functions taking a
  `const MecariEngine*` are safe to call concurrently from many threads.
  `mecari_engine_destroy()` must not race with any other call on the same
  engine.
- `NativeEngine` (Python) enforces that rule with an in-flight call counter
  guarded by a lock. `close()` marks the engine as closed, and the actual
  `mecari_engine_destroy()` is run by the last in-flight call (or by `close()`
  itself when idle). New calls after `close()` raise `PymecariError`.
- ctypes releases the GIL while a foreign function runs, so `analyze()` calls
  from several threads run truly in parallel. Only the Python-side work
  (encoding, `json.loads`, dataclass construction) holds the GIL.
- `Analyzer.analyze_batch()`, `analyze_iter()` and the `*_batch()` shortcuts
  analyze many texts with one engine. With ABI minor 1 or later they call
  `mecari_engine_analyze_batch()`, so the analysis runs on native threads
  without the GIL; with an older library they use a Python thread pool. The
  default thread count is the number of usable CPUs (CPU affinity, cgroup
  limit, `PYMECARI_NUM_THREADS`). Throughput by thread count is measured in
  [PERFORMANCE_PROFILE.md](PERFORMANCE_PROFILE.md) §2.4 and §3.
- On free-threaded CPython (3.13t / 3.14t / 3.15t) there is no GIL at all; the
  same engine-level guarantees apply. ✅ The wheel install tests run the
  integration tests, including the threading tests, on these interpreters on
  all six platforms, and check that the GIL stays disabled
  ([PLATFORMS.md](PLATFORMS.md#python-versions)).

## 8. Error handling

The native layer never throws across the boundary. Inside the library,
`absl::Status` is converted to a status code plus a message. Invalid input such
as malformed UTF-8 is rejected at the C ABI entry point with
`MECARI_INVALID_ARGUMENT`.

Status codes (same numeric values as `absl::StatusCode`):

| Code | Name |
|---|---|
| 0 | `MECARI_OK` |
| 1 | `MECARI_CANCELLED` |
| 2 | `MECARI_UNKNOWN` |
| 3 | `MECARI_INVALID_ARGUMENT` |
| 5 | `MECARI_NOT_FOUND` |
| 8 | `MECARI_RESOURCE_EXHAUSTED` |
| 9 | `MECARI_FAILED_PRECONDITION` |
| 11 | `MECARI_OUT_OF_RANGE` |
| 12 | `MECARI_UNIMPLEMENTED` |
| 13 | `MECARI_INTERNAL` |

Python exception hierarchy (`pymecari.errors`):

```
PymecariError
├── NativeLibraryError        library not found / failed to load / ABI mismatch
├── ModelError
│   ├── ModelNotFoundError    model file missing / not cached while offline (also a FileNotFoundError)
│   ├── ModelDownloadError    network / HTTP failure
│   ├── ModelIntegrityError   size or SHA256 mismatch
│   └── ModelLoadError        mecari_engine_create failed (corrupt / unsupported model)
└── AnalysisError             mecari_engine_analyze_json / normalize / split_moras failed
```

- The exception class is decided by the **call site**, not by the status code:
  every non-OK status from `mecari_engine_create` becomes `ModelLoadError`, and
  every non-OK status from the analysis / normalization / mora functions becomes
  `AnalysisError` (a failure of `mecari_engine_info_json` is a plain
  `PymecariError`).
- The native status code is kept in `PymecariError.status` (absl::StatusCode
  numbering; `None` for errors raised in Python), and the message reads
  `"<operation> failed [<STATUS_NAME>]: <native message>"`.
- Unknown model names raise `ValueError`; non-`str` text raises `TypeError`.

## 9. Text, UTF-8 and offsets

- The C ABI works in **UTF-8 bytes**. Token positions in the JSON are byte
  offsets: `orig_byte_begin/end` into the original input and
  `norm_byte_begin/end` into `normalized_text`.
- The Python layer (`_convert.py`) converts them to **`str` indices** (code
  points) so that `text[token.start:token.end] == token.surface` holds. Byte
  offsets are kept in separate fields (`byte_start`, `byte_end`) so they are
  never confused.
- `norm_start` / `norm_end` / `norm_byte_start` / `norm_byte_end` refer to
  `AnalysisResult.normalized_text`, not to the input.
- Python `str` indices are code points. Languages whose strings are UTF-16
  (JavaScript, C#, Java) count characters outside the BMP (e.g. 𠮷, most emoji)
  as two units, so these offsets differ there. Future bindings should expose
  byte offsets and convert in the host language.
- Text that is not valid UTF-8 cannot come from a Python `str` except via lone
  surrogates. `_native` encodes strictly, so such input is rejected in Python
  with `AnalysisError` (`status` `None`) before reaching the native check.
  Embedded NUL is passed through (inputs carry an explicit length).
- Accent fields: `accent_type == 0` (flat / no nucleus) and `None` (no accent
  information) are different; see [design/accent_semantics.md](design/accent_semantics.md).

## 10. Other languages (future)

The C ABI is deliberately language-neutral. Rust (`bindgen` / hand-written
`extern "C"`), Go (cgo) and C# / Unity (P/Invoke, `[DllImport("mecari_capi")]`)
bindings can load the very same shared library and follow the same rules:

- check `mecari_capi_abi_version()` before use;
- release every returned buffer with `mecari_free()`;
- share one engine across threads, never destroy it while calls are in flight;
- treat offsets as UTF-8 bytes and convert to the host language's string units.

These bindings are out of scope for now (see [ROADMAP](ROADMAP.md), phase 6).
