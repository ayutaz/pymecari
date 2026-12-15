# Architecture

This document describes how pymecari is put together: the layers, the C ABI
contract, threading and memory rules, how errors and text offsets cross the
boundary, how models are loaded safely, and why the native library is built
with an "overlay" Bazel workspace.

pymecari is an **unofficial, community-maintained** Python binding for
[Google Mecari](https://github.com/google/mecari). It is not a Google product.

Status legend used in this repository: ✅ Verified / 🚧 Being verified / ❌ Not supported.
Nothing in this document is marked ✅ yet: the design below is what the code is
being written against, and the behaviour is still 🚧 Being verified.

Related documents: [README](../README.md), [API reference](API.md),
[Models](MODELS.md), [Building from source](BUILDING.md),
[Troubleshooting](TROUBLESHOOTING.md), [Roadmap](ROADMAP.md),
[Third-party notices](../THIRD_PARTY_NOTICES.md).

## 1. Layers

```
+--------------------------------------------------------------+
| Python API  (pymecari)                                       |
|   reading() / pronunciation() / accent() / g2p() / analyze() |
|   Analyzer, AnalysisResult, Token, PronPart, AccentPhrase    |
|   pymecari.models  (download, SHA256, cache, offline)        |
|   pymecari.phonemes (kana -> phonemes, prosody symbols)      |
+-----------------------------+--------------------------------+
                              | Python objects
+-----------------------------v--------------------------------+
| ctypes binding  (pymecari._native)                           |
|   load_library(), NativeEngine, normalize(), split_moras()   |
|   str <-> UTF-8 bytes, JSON -> dict, status -> exception     |
+-----------------------------+--------------------------------+
                              | C ABI (plain C99, UTF-8 + length, JSON)
+-----------------------------v--------------------------------+
| mecari_capi  (native/include/pymecari/mecari_capi.h)         |
|   libmecari_capi.so / libmecari_capi.dylib / mecari_capi.dll |
|   native/src/engine.{h,cc}: inference-only engine            |
+-----------------------------+--------------------------------+
                              | C++20 (no exceptions)
+-----------------------------v--------------------------------+
| Official Mecari C++ core  (third_party/mecari, git submodule)|
|   pinned commit 8c688b865ea15adec1c7d8a7454d5dee6aa8ea95     |
|   + statically linked deps: abseil, gloop, subako_nlp,       |
|     flatbuffers, ICU (+ embedded data slice), xz/liblzma,    |
|     re2, xxhash, marisa-trie, libunibreak, libc++, ...       |
+--------------------------------------------------------------+
```

The exact list of statically linked libraries and their licenses is kept in
[THIRD_PARTY_NOTICES.md](../THIRD_PARTY_NOTICES.md).
<!-- TODO(verify): confirm the final link set with `bazel cquery 'deps(//pymecari_native:mecari_capi)'` and update the box above. -->

The Python package layout (see [ROADMAP](ROADMAP.md) §1.4):

```
src/pymecari/
  __init__.py   public API
  _native.py    ctypes loader + NativeEngine
  analyzer.py   Analyzer (with-statement, analyze_batch, close)
  models.py     model specs, download, SHA256 verification, cache, file lock
  types.py      frozen dataclasses (AnalysisResult, Token, PronPart, ...)
  phonemes.py   kana -> phonemes, piper-plus prosody symbols
  errors.py     exception hierarchy
  _lib/         built native library (not in git)
  py.typed
```

### 1.1 Why a C ABI + ctypes

| Option | Decision |
|---|---|
| **C ABI + ctypes (chosen)** | The native library does not depend on the Python ABI, so one `py3-none-<platform>` wheel per platform can serve CPython 3.11–3.14, including free-threaded builds. The same `.so` / `.dylib` / `.dll` can be reused from Rust, Go and C# (Unity). ctypes releases the GIL for the duration of each foreign call. |
| pybind11 / nanobind | Needs one wheel per Python version (nanobind's stable-ABI mode requires 3.12+). Exception-centric designs fit badly with an upstream built with `-fno-exceptions`. Not reusable from other languages. |
| Hand-written CPython C API | High maintenance cost and not reusable from other languages. |

Data that crosses the boundary in bulk (analysis results) is JSON generated on
the C++ side and parsed with `json.loads` on the Python side. The design
assumption is that this costs on the order of tens of microseconds per sentence,
small compared with inference.
<!-- TODO(verify): measure JSON serialization + json.loads overhead per sentence and link docs/BENCHMARKS.md. -->

Support for each Python version / platform is 🚧 Being verified
<!-- TODO(verify): fill from CI results (3.11/3.12/3.13/3.14, 3.13t/3.14t on Linux x86_64/aarch64, macOS arm64/x86_64, Windows x86_64). -->.

## 2. The C ABI contract

`native/include/pymecari/mecari_capi.h` is the contract between the native
library and every language binding. Its rules:

- Plain C99. No C++ types and no exceptions cross the boundary (the core is
  built with `-fno-exceptions`).
- All text is UTF-8 with an explicit byte length. Inputs may contain embedded
  NUL. Outputs are NUL-terminated **and** come with a byte length.
- Every function returning `int` returns a status code: `MECARI_OK == 0`; the
  other values mirror `absl::StatusCode`.
- On failure, `*err_msg` (if the pointer is non-NULL) receives a heap string
  that the caller releases with `mecari_free()`. On success it is set to NULL.
- No function writes to stdout/stderr or aborts on bad input.

Functions (ABI v1):

| Function | Purpose |
|---|---|
| `mecari_capi_abi_version()` | ABI version of the loaded library. |
| `mecari_build_info()` | Static JSON describing the build (ABI version, native version, upstream commit, compiler). **Not** freed by the caller. |
| `mecari_engine_create()` / `mecari_engine_destroy()` | Create an engine from model bytes (`.bin.xz` or raw `.bin`); destroy it. |
| `mecari_engine_info_json()` | `has_pitch_accent`, `pron_type`, `model_kind` of the loaded model. |
| `mecari_engine_analyze_json()` | Normalize + analyze + (pitch models) predict accents; tokens mapped back onto the original text. Same pipeline as the upstream web demo, without the debug lattice / visualization JSON. |
| `mecari_engine_analyze_corpus()` | The official `mecari_analyze_main` CLI pipeline, serialized as `mcorpus` or `ltsv`. Used for byte-exact compatibility tests against the official CLI. |
| `mecari_normalize()` | Mecari input normalization (`NormalizeAndRewrite`). |
| `mecari_split_moras_json()`, `mecari_count_moras()`, `mecari_is_special_pron()` | Mora utilities. |
| `mecari_free()` | Release any buffer returned by the library. |

### 2.1 Versioning

`MECARI_CAPI_ABI_VERSION` (currently `1`) is bumped on **any** incompatible
change of the header **or** of the JSON schema. The Python binding checks
`mecari_capi_abi_version()` after loading the library and refuses a library
with a different ABI version: `_native.load_library()` raises `NativeLibraryError`
("`<path>` has ABI version N, but this pymecari expects 1; reinstall pymecari or rebuild the native library").

Compatible additions (a new optional JSON field, a new function) do not bump
the ABI version; bindings must ignore unknown JSON fields.
<!-- TODO(verify): agree on this rule in docs/design/python_api_contract.md; the header only says "bumped on any incompatible change". -->

## 3. Threading and the GIL

- A `MecariEngine` is **immutable after creation**. All functions taking a
  `const MecariEngine*` are safe to call concurrently from many threads.
- `mecari_engine_destroy()` must not race with any other call on the same
  engine.
- `NativeEngine` (Python) enforces that rule: it keeps an in-flight call counter
  guarded by a lock. `close()` marks the engine as closed, and the actual
  `mecari_engine_destroy()` is deferred until in-flight `analyze()` calls have
  finished. New calls after `close()` raise `PymecariError`.
- ctypes releases the GIL while a foreign function runs, so
  `NativeEngine.analyze()` calls from several threads run truly in parallel.
  Only the Python-side work (encoding, `json.loads`, dataclass construction)
  holds the GIL.
- `Analyzer.analyze_batch(texts, num_threads=...)` uses this to analyze a list
  of texts on a thread pool sharing one engine.
- On free-threaded CPython (3.13t / 3.14t) there is no GIL at all; the same
  engine-level guarantees apply. 🚧 Being verified
  <!-- TODO(verify): run the thread-safety tests on a free-threaded interpreter and record results. -->
- Module-level functions (`pymecari.reading()`, `analyze()`, ...) share one
  lazily created, process-wide `Analyzer` per model. Creation is thread-safe
  (only one engine per model is created even under concurrent first calls).

Parallel scaling numbers are in [BENCHMARKS.md](BENCHMARKS.md) once measured.
<!-- TODO(verify): link concrete analyze_batch scaling numbers. -->

## 4. Memory ownership

| Data | Owner | Release |
|---|---|---|
| Input text / model bytes passed to the library | Caller | Caller may free immediately after the call returns. `mecari_engine_create()` **copies** the model bytes. |
| `out_json`, `out`, `err_msg` buffers | Caller (after the call) | `mecari_free()` — never the C runtime's `free()`, which may belong to a different CRT on Windows. |
| `mecari_build_info()` string | Library (static) | Do **not** free. |
| `MecariEngine*` | Caller | `mecari_engine_destroy()` exactly once (NULL is a no-op). |

On the Python side, `_native` copies every returned buffer into a Python
`bytes`/`str` and calls `mecari_free()` in a `finally` block, so no native
pointer escapes into user code.

Memory held by an engine is roughly the decompressed model plus the analyzer's
working structures. Measured numbers belong in [BENCHMARKS.md](BENCHMARKS.md).
<!-- TODO(verify): measure RSS per loaded model (readings, readings_pitch, prons, prons_pitch). -->

## 5. Lifecycle

```python
with pymecari.Analyzer("prons_pitch") as a:   # resolve model -> read bytes -> mecari_engine_create
    r = a.analyze("今日はいい天気ですね。")       # mecari_engine_analyze_json -> AnalysisResult
# __exit__ -> close() -> (after in-flight calls) mecari_engine_destroy
```

1. **Resolve the model.** `models.ensure_model(name)` returns a cached and
   SHA256-verified path, or downloads it unless `PYMECARI_OFFLINE=1`.
   Nothing touches the network at import time. See [MODELS.md](MODELS.md).
2. **Create the engine.** The file is read into memory and passed to
   `mecari_engine_create()`.
3. **Analyze.** Any number of concurrent `analyze()` calls.
4. **Close.** `close()` is idempotent. Calls after `close()` raise
   `PymecariError`. If the user never calls `close()`, the engine is released
   when the object is garbage-collected (`Analyzer` and `NativeEngine` both
   close in `__del__`, ignoring errors during interpreter shutdown).

The process-wide analyzers used by module-level functions live until the
process exits.

## 6. Errors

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

The mapping is decided by the call site, not by the status code: every non-OK
status from `mecari_engine_create` becomes `ModelLoadError`, and every non-OK
status from the analysis / normalization / mora functions becomes
`AnalysisError`. The native status code is kept in `PymecariError.status`
(absl::StatusCode numbering, `None` for errors raised in Python) and the message
reads `"<operation> failed [<STATUS_NAME>]: <native message>"`. Unknown model
names raise `ValueError`; non-`str` text raises `TypeError`.

## 7. Text, UTF-8 and offsets

- The C ABI works in **UTF-8 bytes**. Token positions in the JSON are byte
  offsets: `orig_byte_begin/end` into the original input and
  `norm_byte_begin/end` into `normalized_text`.
- The Python layer converts them to **`str` indices** (code points) so that
  `text[token.start:token.end] == token.surface` holds. Byte offsets are kept in
  separate fields (`byte_start`, `byte_end`) so they are never confused.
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

## 8. Model loading safety

Model files are downloaded from the internet, so the loader treats them as
untrusted input:

1. **Integrity first.** The Python layer verifies SHA256 against the values of
   the official release
   (`https://github.com/google/mecari/releases/download/models-20261212/SHA256SUMS.txt`)
   before the bytes reach the native library. See [MODELS.md](MODELS.md).
2. **Bounded XZ decompression.** `.bin.xz` input is detected by magic bytes.
   Decompressed output is capped (`max_decompressed_bytes`, default 512 MiB) and
   the XZ decoder memory limit is fixed at 256 MiB, so a malicious archive
   cannot exhaust memory.
3. **Aligned copy.** The FlatBuffer is copied into an 8-byte aligned buffer.
4. **Verification.** `flatbuffers::Verifier` checks the buffer, then the engine
   checks that the required tables are present. Corrupted or unsupported
   models return `MECARI_INVALID_ARGUMENT` (→ `ModelLoadError`).
5. **Analyzer selection.** Pitch models use
   `JapaneseAnalyzerLinear`; pron-only models use
   `JapaneseAnalyzerLinearPronOnly`.

Loading is done from **bytes in memory**. pymecari does **not** use upstream's
`japanese_analyzer_file_loader.h`, because upstream documents it as not
recommended for production use, and reading from bytes lets the verification
above run before anything else touches the data.

The `tenji` model is not an officially supported target of pymecari
(experimental at most).

## 9. ICU data

Mecari's normalization uses ICU. Following the upstream web demo, the required
slice of ICU data is **embedded in the library** and ICU is told not to look at
the file system. pymecari therefore never uses the operating system's ICU,
and results do not change with the ICU version installed on the machine (a known
source of output differences in re-implementations that use the OS ICU).
<!-- TODO(verify): confirm in native/BUILD that the embedded ICU data path is used for native (non-WASM) builds and that udata_setFileAccess(UDATA_NO_FILES) is applied. -->

## 10. Symbol visibility and static linking

- Only `mecari_*` symbols are exported: `-fvisibility=hidden` everywhere, a
  linker version script on Linux, `__declspec(dllexport)` (via
  `MECARI_CAPI_BUILD`) on Windows.
- libc++, ICU, abseil and the other C++ dependencies are linked statically, so
  the library does not clash with other copies of these libraries loaded in the
  same Python process (e.g. by PyTorch, TensorFlow or another ICU user).
- The wheel is checked with `auditwheel` (Linux), `delocate` (macOS) and a
  dependency listing (`dumpbin /dependents` equivalent) on Windows.

🚧 Being verified on all platforms.
<!-- TODO(verify): record `nm -D --defined-only` / `dyld_info -exports` / `dumpbin /exports` output showing only mecari_* symbols, and the shared-library dependency list per platform. -->

## 11. Build: why an overlay Bazel workspace

Upstream `MODULE.bazel` relies on `git_override` and `single_version_override`
for `abseil-cpp`, `gloop`, `subako_nlp`, `tcmalloc`, `icu` and `xz`. Under
Bzlmod, **overrides only take effect in the root module**. If pymecari declared
`mecari` as a dependency module, those overrides would be silently ignored and
the build would resolve different versions of abseil / gloop / subako_nlp than
upstream tests against.

So pymecari builds *inside* the upstream tree instead:

1. Export `third_party/mecari` (git submodule, pinned SHA) into `build/ws/` with
   `git archive`.
2. Apply `patches/*.patch` in order (the minimum needed for portability, e.g.
   Windows/macOS).
3. Copy `native/` to `build/ws/pymecari_native/` so it becomes one more package
   of the upstream workspace.
4. Run `bazelisk build -c opt //pymecari_native:mecari_capi` in `build/ws`.
   Upstream's `.bazelrc` and `MODULE.bazel` overrides apply unchanged.
5. Copy the result to `src/pymecari/_lib/`.

The entry point is `scripts/build_native.py`. See [BUILDING.md](BUILDING.md).

## 12. Other languages (future)

The C ABI is deliberately language-neutral. Rust (`bindgen` / hand-written
`extern "C"`), Go (cgo) and C# / Unity (P/Invoke, `[DllImport("mecari_capi")]`)
bindings can load the very same shared library and follow the same rules:

- check `mecari_capi_abi_version()` before use;
- release every returned buffer with `mecari_free()`;
- share one engine across threads, never destroy it while calls are in flight;
- treat offsets as UTF-8 bytes and convert to the host language's string units.

These bindings are out of scope for now (see [ROADMAP](ROADMAP.md) phase 6).
