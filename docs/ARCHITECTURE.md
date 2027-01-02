# Architecture

pymecari is an **unofficial, community-maintained** Python binding for
[Google Mecari](https://github.com/google/mecari); it is not a Google product.
It calls the official Mecari C++ core **in-process**: a small native library
(`mecari_capi`) wraps the core behind a plain C ABI, and the Python package
loads that library with `ctypes`. Structured analysis results use compact JSON
(or the verbose compatibility path)
and become frozen dataclasses on the Python side; pronunciation-only batches use
UTF-8 string views without JSON. The native library
is built *inside* the pinned upstream source tree with Bazel. See
`patches/README.md` for portability fixes and inference optimizations.
Patches 0018 and 0019 share resolved character features at word boundaries
within one sentence. Patch 0013 resolves each new group in order. Every
candidate still receives its original features in the original order.
Debugging and training collection continue to use immediate lookup.

For feature versions 3 and later, an extractor that owns its index can
retain up to 1,024 short basic feature groups across calls. Each key contains
up to 48 bytes of surface text, character categories and pronunciation.
Entries stay in memory until replacement or extractor destruction, even
when the Python result cache is off. Hashes select slots. Exact byte
comparisons decide whether to reuse them. Concurrent calls skip the table
if another caller holds it. A failed allocation also skips this optimization.

For a pronunciation-only analyzer, plain kana output concatenates the
selected readings directly. Structured results still track normalization
edits and construct tokens.

The embedded cache has priority. A bounded filter built from validated keys
can rule out a decoder lookup after a cache miss. A possible match still
requires the exact memo or decoder result. Concurrent readers can safely
fall back to the original path until the immutable filter is published.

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
 Mecari C++ core     third_party/mecari (git submodule, pinned 4c44452e73ad097f327999efd3e6e4d7a26811dd for the v0.7 candidate)
                     + statically linked deps: abseil, gloop, subako_nlp, flatbuffers,
                       ICU (+ embedded data slice), xz/liblzma, re2, xxhash, marisa-trie,
                       libunibreak, libstdc++/libgcc (Linux), ...
```

See [third-party notices](../THIRD_PARTY_NOTICES.md) for dependencies and licenses.
The [release review](RELEASING.md#matching-native-build-evidence-before-approval)
reconciles each archive with the configured inputs, observed link evidence and
bundled notices. The generated inventory alone is partial.

This page describes the code as it is and the design decisions behind it.
Which platforms and Python versions are verified is tracked in
[PLATFORMS.md](PLATFORMS.md) (legend: ✅ Verified / 🚧 Being verified /
❌ Not supported). Changes per release are in [CHANGELOG.md](../CHANGELOG.md).
Measured numbers (speed, memory, size, accuracy) are in
[BENCHMARKS.md](BENCHMARKS.md), not here.

Related documents: [API reference](API.md), [Models](MODELS.md),
[Building from source](BUILDING.md), [Troubleshooting](TROUBLESHOOTING.md),
[Python API contract](design/python_api_contract.md),
[Upstream patches](../patches/README.md),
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
10. [Accent information and accent phrases](#10-accent-information-and-accent-phrases)
11. [Other languages](#11-other-languages)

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
  _context.py      literal rules, boundary checks and optional NFKC matching with original spans
  profiles.py      optional rule generation, inspection, import and priority merging
  review.py        correction import and comparison of dictionary decisions
  _review_cli.py   readings commands and the offline editor in _review_page.py
  registry.py      local candidates, report digests and selection history
  _quality.py      shared quality measurements for training and review
  _cache_cli.py    verified model transfer, inspection and removal previews
  mapping.py       text, token, mora, phoneme and accent phrase spans
  tts.py           speech features, vocabulary checks and Style-Bert-VITS2 input
  ipa.py           broad IPA display for supported phones
  compat/g2pflow.py  optional kana conversion through a caller-supplied converter
  compat/espnet.py, compat/style_bert_vits2.py, compat/mecari_vv.py  speech adapters
  compat/pyopenjtalk.py  g2p call shape and dictionary import
  foreign.py       standalone foreign-to-kana converter
  tenji.py         Tenji converter and model-free operations
  _tenji_preprocess.py   Tenji output fields and edits
  _input_set.py    ordered input lists and globs
  _compression.py  compressed input streams
  training.py      Python entry points, duplicate review and validation change checks
  training_kit.py  opt-in download, integrity checks and offline installation
  _training.py     shared CLI and Python driver for the separate CPU tools
  aligner.py       PronAligner (upstream pronunciation aligner, an auxiliary model)
  models.py        model specs, download, SHA256 verification, cache, inter-process file lock, .bin for mmap
  types.py         frozen dataclasses (AnalysisResult, Token, PronPart, AccentPhrase, ModelInfo, ...)
  phonemes.py      kana -> phonemes, piper-plus prosody symbols (see PIPER_PLUS.md)
  errors.py        exception hierarchy
  cli.py           `pymecari` command (preprocess / analyze / diagnostics / corpus / tenji / download / cache / readings / info / train)
  __main__.py      `python -m pymecari`
  _result_cache.py SQLite cache for `pymecari preprocess --cache`
  _arrow_io.py     Parquet / Arrow IPC input and output of `preprocess` (optional pyarrow, imported lazily)
  _parallel.py     `preprocess --workers`: text-byte / columnar-row shards, spawn, manifest, merge
  _cpu.py          CPU budget: affinity, cgroup v2 / v1 quota, workers x threads
  _memory.py       advisory preprocessing budgets and host/cgroup memory probes
  _lib/            built native library (not in git)
  py.typed
```

`_markup.py`, `aligner.py`, `cli.py`, `__main__.py` and `_result_cache.py` are in
pymecari 0.2.0 or later; `_arrow_io.py`, `_parallel.py` and `_cpu.py` in 0.3.0 or later.
Preprocessing also uses `_memory.py`, Row Group / IPC file shards and direct assembly of
committed worker streams through the single-process writer. The parent bounds
active jobs; row buffers stay bounded, but footer/checkpoint metadata still grows
with group/part count. Memory limits are advisory startup estimates, not OS caps.
The existing Analyzer signatures remain backward compatible; new C ABI entry points
are minor-versioned. The v0.7 candidate's upstream pins and remaining release gates
are recorded in the [v0.7 upstream audit](audit/v070-upstream.md); the [0.6 audit](audit/v060.md)
is retained as a historical comparison. The [training kit](TRAINING.md) is separate
from inference wheels.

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
- **Readings, pronunciations and accents only.** Mecari is not a
  part-of-speech tagger, so pymecari does not add part-of-speech or base-form
  output.

Lifecycle of one analyzer:

```python
with pymecari.Analyzer("prons_pitch") as a:   # resolve model -> mmap (or bytes) -> create engine
    r = a.analyze("今日はいい天気ですね。")       # mecari_engine_analyze_json -> AnalysisResult
# __exit__ -> close() -> (after in-flight calls) mecari_engine_destroy
```

1. **Resolve the model.** `models.ensure_model()` returns a cached path whose
   size and SHA256 match, or downloads it (unless offline).
   `Analyzer(model_path=...)` loads a local `.bin.xz` / `.bin` file instead,
   with no download and no checksum.
2. **Create the engine.** Prefer the verified uncompressed cache and
   `mecari_engine_create_ex()` with a retained mmap; fall back to owned model
   bytes when mmap is unavailable (see [§6](#6-model-loading)).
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
native analysis (WSL2, one machine; see [BENCHMARKS.md](BENCHMARKS.md)).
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
pymecari 0.2.0 ships minor 4; 0.6 retains ABI 1.10 from 0.5.1; 0.7 adds
minor 11 model validation and minor 12 bounded N-best analysis.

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
| 2 | `mecari_engine_create_ex()` | `mecari_engine_create()` with flags. `MECARI_CREATE_NO_COPY` uses an 8-byte aligned raw `.bin` (e.g. a memory mapping) in place; see [§6](#memory-mapped-model-cache). |
| 3 | `mecari_engine_analyze_markup()` | Analysis with forced readings / accents given as one line of upstream's mcorpus markup (the constraints of the CLI's `--apply_markup_constraints`). Flag `MECARI_MARKUP_IGNORE_ACCENT`. |
| 3 | `mecari_engine_analyze_markup_corpus()` | The official CLI's `mcorpus` / `ltsv` output for the same markup (compatibility tests). |
| 4 | `mecari_engine_foreign_to_kana()` | Upstream's Latin-to-kana model embedded in the analysis model, per word (`MECARI_NOT_FOUND` for tenji). |
| 4 | `mecari_pron_aligner_create()` / `mecari_pron_aligner_destroy()` | Pronunciation aligner from `mecari_pron_aligner.bin` (flags `0` or `MECARI_CREATE_NO_COPY`). |
| 4 | `mecari_pron_aligner_align()` / `mecari_pron_aligner_to_pron()` | Character alignment of a surface and its reading (`MECARI_ALIGN_ROBUST`); reading to pronunciation guided by the spelling (`MECARI_TO_PRON_TENJI`). |
| 5 | `mecari_tenji_*()` | Model-free kana/braille conversion and model-backed Japanese-to-kana / Japanese-to-braille conversion. Only the Japanese input paths need the Tenji and whitespace models. |
| 6 | `mecari_foreign_to_kana_create()` / `mecari_foreign_to_kana_convert()` / `mecari_foreign_to_kana_destroy()` | Standalone auxiliary model, independent of the analyzer. |
| 6 | `mecari_engine_analyze_ex()` | One in-memory upstream analysis with explicit input/output formats and normalization/markup flags. |
| 7 | `mecari_engine_analyze_diagnostics()` | Explicit, bounded diagnostic JSON; it does not expose unverified probabilities or N-best scores. |
| 8 | `mecari_cancel_flag_store()` | Atomic update of a caller-owned batch cancellation flag. |
| 9 | `MECARI_INPUT_LTSV` for `mecari_engine_analyze_ex()` | One LTSV sentence with mcorpus or LTSV output. Check minor 9 before sending this format. |
| 10 | `MECARI_OUTPUT_PARTS_JSON` | Normalized text, flags and ordered pronunciation parts without token surfaces or offsets. |
| 11 | `mecari_engine_validate_model()` | Validate a supplied model with bounded decompression and sized parsing. |
| 12 | `mecari_engine_analyze_nbest_json()` | Opt-in bounded N-best candidates with rank, raw finite Viterbi path score, pronunciation, code-point token spans and the established per-candidate analysis JSON. Scores are model path scores, never calibrated probabilities; `candidate_completeness` is `unknown`. `nbest_size` is 1–64 and output is capped. |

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
[§11](#11-other-languages).

Memory held by an engine is roughly the decompressed model plus the analyzer's
working structures. RSS per model is measured in [BENCHMARKS.md](BENCHMARKS.md).
The per-model tables retain their measured version, OS and loading mode.

**Versioning.** `MECARI_CAPI_ABI_VERSION` (currently `1`) is bumped on **any**
incompatible change of the header **or** of the JSON schema, and the Python
side's `EXPECTED_ABI_VERSION` is bumped in the same change. Compatible additions
(a new optional JSON field, a new function) do not bump the ABI version; new
functions bump `MECARI_CAPI_ABI_MINOR_VERSION` (currently `12`). Bindings must
ignore unknown JSON fields.
The same compatibility rule is recorded in [CONTRIBUTING.md](../CONTRIBUTING.md#changing-the-contracts).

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
   are ten tracked overlay patches covering portability for macOS, Windows/clang-cl
   and old Linux headers (`0001`, `0002`, `0007`--`0010`), plus the retained
   Android/Bionic overlay (`0004`) and isolated LTSV reader (`0011`),
   the XZ callback adapter (`0012`) and per-indexer memoization (`0013`).
   The older `0003`, `0005` and `0006` patches are no longer applied. The
   current indexer still consults its model-provided lookup table first.
   Large decoders cache exact hit and miss results in private, atomically
   accessed slots shared by the threads of one indexer. What each one does and why is in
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

Bazel is pinned to 9.x to match upstream CI. Platform-specific build notes
(including Windows and clang-cl) are in
[BUILDING.md](BUILDING.md#platform-notes) and
[patches/README.md](../patches/README.md).

### Wheels

- The wheel is built with setuptools. The `bdist_wheel` tag is overridden to
  `py3-none-<platform>`, so the wheel is not mistaken for pure Python.
- One wheel per platform serves every supported CPython version, because the
  library does not use the Python ABI ([§2](#2-ctypes-binding)).
- Linux wheels are built in a pinned `manylinux_2_28` container and repaired
  with `auditwheel`; macOS wheels with `delocate`. On every platform
  `scripts/ci/check_native_deps.py` checks the library's dependencies and
  exported symbols (`dumpbin /dependents` on Windows).
- The install tests run each wheel on every supported Python version,
  including the free-threaded builds. Release steps are in
  [RELEASING.md](RELEASING.md).

## 6. Model loading

Model files come from the internet, so the loader treats them as untrusted:

1. **Integrity first.** For named models, the Python layer checks size and
   SHA256 against the values of the official release
   (`https://github.com/google/mecari/releases/download/models-20261226/SHA256SUMS.txt`)
   before the bytes reach the native library. The whitespace model has a separate
   [Google Tenji release](MODELS.md#tenji).
   `Analyzer(model_path=...)` skips this check.
2. **Bounded XZ decompression.** `.bin.xz` input is detected by magic bytes.
   Decompressed output is capped (`max_decompressed_bytes`, default 512 MiB; a
   raw `.bin` larger than the cap is rejected with `MECARI_RESOURCE_EXHAUSTED`)
   and the XZ decoder memory limit is fixed at 256 MiB, to bound these loader
   allocations; this does not cap the total process memory. XZ integrity-check
   (CRC) failures are rejected.
3. **Aligned copy.** The FlatBuffer is copied into a 16-byte aligned buffer,
   unless the caller passes `MECARI_CREATE_NO_COPY` with an aligned raw `.bin`
   (see [below](#memory-mapped-model-cache)).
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

The `tenji` model and Google Tenji converter are community binding features. The Python and C ABI
paths have separate [reference comparisons](audit/v060.md) and
[versioned wheel checks](PLATFORMS.md). The v0.7 candidate's upstream and dependency
comparison is in [the upstream audit](audit/v070-upstream.md). Kana/Unicode-braille
conversion requires no model.

### Memory-mapped model cache

pymecari 0.2.0 or later loads named models through a verified raw cache and a
memory mapping. This needs a library with ABI minor 2 or later and is on by
default.

1. **Prepare the `.bin`.** Current `models-20261226` releases provide raw
   `.bin` artifacts and use them directly after verification. For legacy
   `.bin.xz` artifacts, the first load decompresses the verified file with
   Python's `lzma` into `mecari_<name>.bin` (`ensure_model_bin()`). Its size and
   SHA256 must match the values pinned in the code. The file is written to a
   temporary name and then renamed, so a broken file is never left behind.
2. **Map and check on every load.** The `.bin` is opened with `mmap`
   (`ACCESS_COPY`, `MAP_PRIVATE` on Linux), and its SHA256 is checked against
   the pinned value **on every load**. A `.bin` that does not match is deleted;
   that load falls back to the source artifact; legacy `.bin.xz` files are
   rebuilt when possible.
3. **Use the bytes in place.** `mecari_engine_create_ex(...,
   MECARI_CREATE_NO_COPY)` lets the native side use the mapped bytes without a
   copy. The FlatBuffers Verifier still runs.
4. **Unmap after destroy.** The mapping is closed after the engine is destroyed.

Without the mapping, every process reads the whole `.bin.xz`, decompresses it
in native code (most of the start-up time) and copies the result into an
aligned buffer. Each process then holds its own copy of the model, and during
loading the decompression buffer and the copy exist at the same time. With
the mapping there is no XZ decompression and no copy, and all processes share
one copy of the model in the page cache. Most of the remaining start-up time is
the SHA256 check of the `.bin`. The output does not change:
`tests/integration/test_model_mmap.py` and the gtest `CreateNoCopyMatchesXz`
compare the output of the four reading/pronunciation models with the output after loading from XZ.
Measured start-up time and memory are in [BENCHMARKS.md](BENCHMARKS.md).

**Safety.**

- **No check is skipped.** The `.bin.xz` is checked with SHA256 as at download
  time, the `.bin` is checked with SHA256 on every load, and the native
  FlatBuffers Verifier runs as before.
- **Alignment.** The native owner buffer is 16-byte aligned. A mapping starts at
  a page boundary, so it is aligned. If
  a caller passes an unaligned address, the native side copies the bytes instead
  (no error).
- **No writes.** Upstream's inference code reads the model buffer as views and
  does not write to it (from reading upstream at the pinned commit). The
  mapping is copy-on-write anyway, so the file cannot change.
- **Replacing a mapped file.** Rewriting or truncating a `.bin` in place while
  a process maps it can crash that process (`SIGBUS` on Linux). The cache
  replaces files by rename, so it is not affected. A raw `.bin` passed with
  `model_path=` is mapped too; to replace it, write a new file and rename it.
- **Fallback.** pymecari reads legacy `.bin.xz` the old way when the `lzma`
  module is missing, the cache is not writable, or the library is older than
  ABI minor 2. `PYMECARI_MMAP=0` forces the copy-based path.

**Usage notes.**

- **Disk space.** The cache grows by one `.bin` per model; see
  [MODELS.md](MODELS.md#sizes).
- **Offline copies.** Copying the current `.bin` artifact is enough. For legacy
  `.bin.xz`, the `.bin` is created on first load if the cache is writable. For
  read-only shared storage (for example on HPC systems), create the `.bin`
  elsewhere first, e.g.
  `python -c "import pymecari.models as m; m.ensure_model_bin('prons_pitch')"`,
  and copy both files.
- **Many processes.** Each process maps the same `.bin`, so the physical memory
  of the model is shared. This works the same with `fork`, `spawn` and
  `forkserver`; a child process does not need an engine created before the
  fork. Ways to parallelize are in
  [DATASET_PREPROCESSING.md](DATASET_PREPROCESSING.md).

**C ABI.** The mechanism uses `mecari_engine_create_ex()` and
`MECARI_CREATE_NO_COPY` (ABI minor 2). The ownership rule (keep the bytes alive
and unchanged until the engine is destroyed) is in [§3](#3-c-abi); notes for
other languages are in [§11](#11-other-languages).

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
  v2 / v1 CPU quota, `PYMECARI_NUM_THREADS`). Throughput by thread count is measured in
  [BENCHMARKS.md](BENCHMARKS.md).
- On free-threaded CPython (3.13t / 3.14t / 3.15t) there is no GIL at all; the
  same engine-level guarantees apply. ✅ The wheel install tests run the
  integration tests, including the threading tests, on these interpreters on
  all six platforms, and check that the GIL stays disabled
  ([PLATFORMS.md](PLATFORMS.md#python-versions)).
- Without the GIL, the limit of the native batch is the one Python thread that
  builds every result. There `analyze_batch()` (and `accent_batch()` /
  `g2p_batch()`) with `num_threads > 1` call `analyze()` from a pool of Python
  threads instead, which build the results in parallel (checked per call with
  `sys._is_gil_enabled()`). `analyze_iter()` and `reading_batch()` keep the
  native batch (streaming order, and readings build no objects). Measurements:
  [BENCHMARKS.md](BENCHMARKS.md#free-threaded-python313t314t315tの性能).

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
  information) are different; see [§10](#10-accent-information-and-accent-phrases).

## 10. Accent information and accent phrases

Pitch models (`readings_pitch`, `prons_pitch`) attach accent labels to each
pronunciation part of a token. `_convert.py` builds `AccentPhrase` objects from
them. Upstream paths below are relative to `third_party/mecari/mecari/` at the
pinned commit.

### Fields of a pronunciation part

The JSON of `mecari_engine_analyze_json()` has `pron_parts[*]` per token
(`PronPart` in Python):

| Field | Meaning |
|---|---|
| `pron` | Pronunciation of the part (one upstream subnode). Special values: `sil…` (pause), `*` (unknown), `∅` (empty). |
| `is_special` | `true` for `∅`, `*` and `sil…`. |
| `has_accent` | The part has an accent label. `false` for special parts, for a `pron` longer than 31 moras (93 bytes), for a `pron` without kana, and for every part of a model without pitch. |
| `phrase_start` | The part starts an accent phrase. |
| `accent_type` | Position of the fall **inside this part**: the number of moras from the start of the part (1-based) after which the pitch falls. `0` means no fall in this part. It is **not** a position in the phrase. Moras are counted like upstream's `LengthInMora` (kana and `ー` only). |

When `has_accent` is `false`, the JSON still has `accent_type: 0`, which means
nothing; Python sets `PronPart.accent_type` to `None`.

What upstream guarantees:

- **At most one fall per phrase.** The Viterbi transitions forbid a second one.
- **Parts after the fall** come out as `phrase_start=false, accent_type=0`
  (upstream state `AfterDownPitch`). They look the same as parts before the
  fall; the difference is only whether the fall has already appeared in the
  phrase. The part that contains the fall can have `phrase_start=false` and
  `accent_type > 0`.
- **`sil…` and `*` end a phrase.** The next labeled part always starts a new
  phrase.
- **`∅` is invisible.** It neither ends a phrase nor counts in the boundary
  rules.
- **Unlabeled parts are skipped.** Viterbi skips parts without a label (such as
  `∅` or a part over 31 moras), so a phrase can continue across them.
- **A phrase can start inside a token.** Labels are per part, and one token can
  merge several lattice nodes (e.g. `㈱` → `株式会社`).

### Building `AccentPhrase`

1. A model without pitch gives `accent_phrases == ()`.
2. Walk the parts of all tokens in order.
   - `sil…` / `*`: close the current phrase. The part is not added.
   - `∅` (or an empty `pron`): skip it. The phrase stays open.
   - Any other part: if it has `has_accent` and `phrase_start`, close the
     current phrase and open a new one. If no phrase is open, open one
     implicitly (the first labeled part may lack `phrase_start`).
3. Count the kana moras of each part **separately**. Splitting the joined
   `pron` would be wrong: upstream's `AppendAsMoras` attaches a small kana at
   the start of a part to the last mora of the previous part, which shifts the
   count by one.
4. The first part with `has_accent` and `accent_type = t > 0` sets the nucleus:
   moras of the earlier parts of the phrase + `min(t, moras of this part)`.
   Later nuclei are ignored.
5. A part with `has_accent=false` that has kana moras and comes before any
   nucleus marks the phrase as unknown: the pitch could have fallen there.
6. When the phrase closes, its `accent_type` is:
   - `None` if no part had `has_accent`, or the phrase was marked unknown;
   - `0` (flat, *heiban*) if there was no nucleus;
   - `k` (1 ≤ k ≤ `len(moras)`) otherwise: the pitch falls after the k-th mora
     of the phrase.

The other fields:

- `pron` joins the `pron` of the added parts (non-kana characters are kept).
  `moras` keeps only the kana moras, so `len(moras)` is the phrase length.
- `token_indices` is the contiguous range from the first to the last token that
  added a part. A token with only `∅` inside that range is included; tokens with
  only `∅` / `sil…` outside it (e.g. punctuation) are not.
- `start = tokens[first].start`, `end = tokens[last].end`,
  `text = text[start:end]`. The first token's leading whitespace is not
  included; whitespace between tokens is.
- When a phrase starts inside a token, that token belongs to both phrases. Both
  `text` values contain its whole surface, and the `[start, end)` ranges
  overlap. The C ABI does not map parts to the surface, so the surface cannot
  be split.

`pymecari.phonemes` follows the same rules and emits no `[` / `]` for a phrase
whose `accent_type` is `None`.

Examples (`^` = `phrase_start`, number = `accent_type`):

| Parts | Phrases | `accent_type` |
|---|---|---|
| `^ぐれぶ(2)`, `さん(0)` | ぐれぶさん | 2 |
| `^どくたー(0)`, `かー(1)` | どくたーかー | 4 + 1 = 5 |
| `^きょう(1)`, `sil-s` (、), `^いい(1)` | きょう / いい | 1 / 1 |

### `accent_type`: `0` versus `None`

- `PronPart.accent_type`: `None` means the part has no label; `0` means the
  part has a label and no fall inside it.
- `AccentPhrase.accent_type`: `None` means the accent is unknown; `0` means the
  phrase is flat.

Do not treat `None` as `0`.

### Upstream evidence

- `pitch_accent/japanese_accent_label.h` (`EncodeAccentLabel`) and
  `pitch_accent/japanese_accent_state.h`: the number of states depends on the
  mora count of **the subnode**; `AfterDownPitch` and `CanTransitionTo` allow
  one fall per phrase.
- `pitch_accent/japanese_accent_feature_extractor.cc` (`InitFeatureVectors`):
  candidates are per subnode. `ん`, `ー` and `っ` cannot carry the fall
  (`IsPossibleDownPitchMora` in `japanese_allowed_accent_labels.cc`).
- `corpus/fix_ja_sentence_accents.cc` (`FixOutOfBoundsAccents`,
  `ShiftAccentLeft`) and `tools/fixup_corpus_prons_main.cc`: the upper bound of
  `type` is the mora count of the part.
- `importers/convert_mozc_dic_main.cc` (`AssignLexicalAccentWithMecari`):
  upstream computes the absolute position as the sum of `LengthInMora` of the
  earlier non-special subnodes plus `type`. pymecari does the same, counted from
  the start of the phrase.
- `pitch_accent/japanese_allowed_accent_labels.cc`
  (`ShouldConsiderPitchAccent`, `IsSilPron`,
  `JapaneseAccentPhraseBeginRuleIterator`): which parts get labels and the
  phrase boundary rules.
- `web_demo/mecari_web_demo_core.cc` (`AppendSubnodePronParts`,
  `ExtractTokens`): how labels are written to JSON and how lattice nodes are
  merged into one token. `web_demo/ruby_renderer.ts` also marks the fall per
  part.

### Open points

- ✅ The integration tests check the `AccentPhrase` invariants on every result
  (`check_accent_phrases` in `tests/integration/conftest.py`): contiguous
  `token_indices`, `text` / `start` / `end` matching the input, kana-only
  `moras`, `accent_type` is `None` or in `0..len(moras)`, and neighbors overlap
  by at most one token.
- ✅ In a sentence with a word over 31 moras, only that word's part has no
  label, the sentence stays one phrase, and the phrase gets `None`
  (`tests/integration/test_phonemes_models.py`).
- 🚧 Three cases have not been found in real model output yet: a part with
  `accent_type > 0` and `phrase_start=false`, a phrase start inside a token, and
  a phrase that spans a `∅`.
  <!-- TODO(verify): find these three cases in real model output and record them. -->
- 🚧 A second nucleus does not occur in predictions. With markup constraints
  (`Analyzer.analyze_with`, `mecari_engine_analyze_markup()`), annotated accents
  are mixed with predicted ones, so it cannot be ruled out; the first nucleus
  is used.
- Out of scope: the pitch of the first mora, and special handling when the
  nucleus is followed by `ん`, `ー` or `っ`. Only `accent_type` is returned.

## 11. Other languages

The C ABI is deliberately language-neutral. Rust (`bindgen` / hand-written
`extern "C"`), Go (cgo) and C# / Unity (P/Invoke, `[DllImport("mecari_capi")]`)
bindings can load the very same shared library. pymecari itself ships only the
Python binding; other bindings live in their own projects.

**What pymecari keeps stable for them.**

- The C++ internals (`engine.{h,cc}`) are separate from the public C ABI;
  `mecari_capi.h` is the contract.
- Changes are additive where possible (new functions in a new minor version).
  The JSON API stays. An incompatible change bumps `MECARI_CAPI_ABI_VERSION`
  ([§3](#3-c-abi)).
- The header documents memory ownership (who calls `mecari_free()`) and the
  thread safety of each function.
- The C ABI does not require threads or `mmap`, for targets such as
  WebAssembly: `num_threads=1` runs a batch on the calling thread, and models
  can always be loaded from bytes.

**Rules for every binding.**

- Check `mecari_capi_abi_version()` before use.
- Release owned single-result buffers with `mecari_free()` and batches with `mecari_batch_destroy()`. Leave borrowed views to their owner.
- Share one engine across threads; never destroy it while calls are in flight.
- Treat offsets as UTF-8 bytes and convert to the host language's string units
  ([§9](#9-text-utf-8-and-offsets)).

**Adopting ABI v1 minors 1–10.** The function list, output formats and
ownership are in [§3](#3-c-abi) and the header; they are not repeated here.

- **Nothing breaks.** The twelve minor-0 functions and the JSON schema are
  unchanged (still ABI v1), so an existing binding keeps working.
- **Detect features.** An old library has no `mecari_capi_abi_minor_version`
  symbol. Load it dynamically (`dlsym` / `GetProcAddress` / catch
  `EntryPointNotFoundException` in P/Invoke), or check
  `mecari_capi_abi_version() == 1` and then whether the symbol exists. A value
  of N or more means the functions up to minor N are available.
- **Use the right release function.** A batch result is released with
  `mecari_batch_destroy()`, not `mecari_free()`. Pointers from
  `mecari_batch_view()` are valid only until then.
- **Batches and threads.** `mecari_engine_analyze_batch()` creates its threads
  inside the call and joins them before it returns.
  - Called from Unity's main thread, it blocks until the batch ends. Call it
    from a worker thread (e.g. `Task.Run`) and cancel with `cancel_flag` (a
    pinned `int32`).
  - On WebAssembly without threads, pass `num_threads=1`; only the calling
    thread does the work. 🚧 Whether the library builds for WebAssembly without
    threads has not been checked. <!-- TODO(verify): wasm build -->
- **Character offsets.** The offsets of `MECARI_OUTPUT_COMPACT_JSON` are in
  code points. C# / Unity strings are UTF-16, so positions shift in text with
  surrogate pairs. Compute UTF-16 positions from the byte offsets if needed.
- **Loading without a copy** (`MECARI_CREATE_NO_COPY`, for the engine and the
  pronunciation aligner). Keep the bytes alive and unchanged until destroy.
  - In Unity, open the `.bin` with `MemoryMappedFile` and pass the pointer of
    its `SafeMemoryMappedViewHandle`, or read it into a persistent
    `NativeArray<byte>`; this avoids holding the model both as a managed
    `byte[]` and in native memory. A `byte[]` pinned with `GCHandle` must stay
    pinned until destroy.
  - Files inside a compressed APK (Android `StreamingAssets`) cannot be mapped.
    Extract them to persistent storage first, then map them.
    🚧 <!-- TODO(verify): implementation and measurement in uMecari -->
  - A raw `.bin` has no CRC, so check its SHA256 in the caller. The pinned
    values are in `MODELS` and `AUX_MODELS` in `src/pymecari/models.py`. See also
    [MODELS.md](MODELS.md#sizes).
- **Forced readings** (minor 3). The input is one line of upstream's mcorpus
  markup; CR and LF are not allowed. Escape the markup characters
  `` {}()[]<>#\ `` with `\`. To change the reading of only part of a text, do as
  `Analyzer.analyze_with` does: analyze normally, give every token its reading,
  and replace only the target span in the markup. Offsets refer to the markup
  text with the annotations removed; mapping them back to the original text is
  the caller's job (runs of whitespace before an annotation become one space).
  See `src/pymecari/_markup.py`.
- **Auxiliary and Tenji models** (minors 4–6). `mecari_engine_foreign_to_kana()` remains
  unavailable for the `tenji` analyzer because that model does not embed foreign-to-kana data;
  standalone `foreign_to_kana` is explicit. The pronunciation aligner uses
  `mecari_pron_aligner.bin`. Tenji conversion additionally uses `mecari_tenji.bin` and the separate
  `ja_tenji_whitespace.bin`, with rule-only kana/braille conversion available without model files.
  Preprocess exposes forward Tenji fields and reverse `tenji_hiragana` fields as a separate output
  family; they cannot be combined with ordinary analysis fields.
