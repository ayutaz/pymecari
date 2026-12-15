# Troubleshooting

Status legend: ✅ Verified / 🚧 Being verified / ❌ Not supported

If your problem is not listed here, please open an issue at
<https://github.com/ayutaz/pymecari/issues> with the output of:

```bash
python -c "import sys, platform, pymecari; print(sys.version, platform.platform(), platform.machine(), pymecari.__version__)"
```

Note: pymecari is an unofficial community project. Please do not report pymecari problems
to the upstream Google Mecari repository unless you can reproduce them with the official
Mecari tools.

## Installation and native library

### `NativeLibraryError`: native library not found or failed to load

pymecari ships a native shared library inside the wheel
(`libmecari_capi.so` on Linux, `libmecari_capi.dylib` on macOS, `mecari_capi.dll` on
Windows, under `pymecari/_lib/`).

- **Unsupported platform.** If pip fell back to a source distribution or installed a wheel
  for another platform, the library is missing. Check the supported platforms in the
  [README](../README.md). All platforms are 🚧 being verified.
  <!-- TODO(verify): final list of wheel platforms -->
- **Installed from a git checkout without building.** The library is not in git. Build it
  with `python scripts/build_native.py` (see [BUILDING.md](BUILDING.md)).
- **Custom build.** Point pymecari at a library explicitly:

  ```bash
  export PYMECARI_NATIVE_LIB=/path/to/libmecari_capi.so
  ```

### ABI version mismatch

The native library reports `mecari_capi_abi_version()`, and the Python package expects a
specific version. A mismatch usually means `PYMECARI_NATIVE_LIB` points to a library built
from a different pymecari version, or a stale library was left in `src/pymecari/_lib/`.
Rebuild the library from the same checkout, or unset `PYMECARI_NATIVE_LIB`.
pymecari raises `NativeLibraryError` with a message such as
`... has ABI version 2, but this pymecari expects 1; reinstall pymecari or rebuild the native library`.

### Windows: DLL load failed

- Use 64-bit (x86_64) Python. 🚧 Being verified. <!-- TODO(verify): Windows x86_64 wheel; Windows arm64 status -->
- The DLL is intended to need no extra runtime DLLs (🚧 being verified). If loading still
  fails, check that antivirus software did not quarantine `mecari_capi.dll`.
  <!-- TODO(verify): Windows DLL runtime dependencies (MSVC runtime?) from the dumpbin check -->
- Paths with non-ASCII characters: 🚧 being verified. <!-- TODO(verify): loading from a non-ASCII site-packages path on Windows -->

### macOS: library blocked by Gatekeeper

Wheels installed with pip are normally not quarantined. If you downloaded a wheel or a
library with a browser and macOS refuses to load it, remove the quarantine attribute:

```bash
xattr -dr com.apple.quarantine /path/to/site-packages/pymecari/_lib
```

### Alpine Linux / musl

musllinux wheels are not provided. ❌ Not supported. You can try building from source
(see [BUILDING.md](BUILDING.md)); this is untested.
<!-- TODO(verify): confirm no musllinux wheel is planned -->

## Models

### Download fails (`ModelDownloadError`)

Models are downloaded from `https://github.com/google/mecari/releases/download/models-20261212/`.

- **Proxy.** Set `HTTPS_PROXY` (and `HTTP_PROXY`) as usual.
  <!-- TODO(verify): the downloader honors standard proxy environment variables -->
- **No internet / firewall.** Download the file on another machine and place it in the cache,
  or use `Analyzer(model_path=...)`. See [MODELS.md](MODELS.md#offline-and-air-gapped-use).

### `ModelNotFoundError` in offline mode

`PYMECARI_OFFLINE=1` (or `Analyzer(offline=True)`) is set and the model is not cached.
Either download it first (`pymecari.download_model("prons_pitch")`) while online, or place
the file at `<cache>/models/models-20261212/<file>`.

### `ModelIntegrityError`

The file's SHA256 does not match the pinned value. Usually the download was interrupted or
the file was modified. Delete the file and download again:

```python
import pymecari
pymecari.download_model("prons_pitch", force=True)
```

or delete the cached file (see below). If the error persists right after a fresh download,
please open an issue.

### Where is the cache?

```python
import pymecari
print(pymecari.cache_dir())
print(pymecari.model_path("prons_pitch"))
```

Set `PYMECARI_CACHE_DIR` to move it. The layout is described in [MODELS.md](MODELS.md#cache).

### High memory use when loading a model

Models are XZ-compressed and decompressed in memory when an `Analyzer` is created. Each
`Analyzer` holds its own copy of the model. To reduce memory:

- Reuse one `Analyzer` (it is thread-safe) or the module-level functions, which share one
  analyzer per model, instead of creating many.
- Use a model without `pitch` if you do not need accents (they are smaller).
- Call `close()` (or use `with`) when done.

Measured load memory per model is 🚧 being verified (see [BENCHMARKS.md](BENCHMARKS.md)).
<!-- TODO(verify): peak and resident memory per model -->

### `ModelLoadError`

The native loader rejected the file: it is corrupt, not a Mecari model, or its decompressed
size exceeds `max_decompressed_bytes` (default 512 MiB). Re-download the file. Do not raise
`max_decompressed_bytes` for files from untrusted sources.

### `tenji` model

`mecari_tenji.bin.xz` is ❌ not supported (experimental at most). Use `readings` or `prons`.
See [MODELS.md](MODELS.md#tenji-not-supported).

## Results

### I need part-of-speech tags or base forms

Mecari is a reading / pronunciation / pitch-accent predictor, **not** a morphological
analyzer. It does not predict part-of-speech, conjugation or base forms, so pymecari does
not provide them. Use a morphological analyzer (for example one based on MeCab or Sudachi)
alongside pymecari if you need those.

### Offsets do not match in JavaScript / C# / Java

`Token.start` / `end` are Python code-point offsets; `byte_start` / `byte_end` are UTF-8
byte offsets. JavaScript, C# and Java use UTF-16 code units, where characters outside the
BMP (emoji, some rare kanji) count as two. Convert offsets before using them there. See
[API.md](API.md#offsets).

### `readings` and `prons` give different results

This is expected. `readings` gives furigana-style readings (東京 → とうきょう), `prons` gives
what is pronounced (東京 → とーきょー, particle は → わ). See [MODELS.md](MODELS.md).

### `accent_type` is `None`

The model has no pitch accent (`readings` or `prons`), or the part carries no accent
information (pauses such as punctuation, or a word over upstream's accent limit of 31 moras).
An `AccentPhrase` is also `None` when such a part comes before its nucleus. `0` is not "unknown": for an `AccentPhrase` it means
heiban (flat), for a `PronPart` it means the pitch does not fall inside that part.
`PronPart.accent_type` counts from the start of the part; use `AccentPhrase.accent_type` for
the phrase. Use `prons_pitch` or `readings_pitch` for accents.

### Strings with lone surrogates or invalid UTF-8

The native layer rejects invalid UTF-8 (`MECARI_INVALID_ARGUMENT`). A Python `str` that
contains lone surrogates (e.g. from `surrogateescape` decoding) cannot be encoded as UTF-8;
pymecari raises `AnalysisError` (with `status` `None`) before calling the native code.
Clean the text first, e.g. `text.encode("utf-8", "replace").decode("utf-8")`.
Embedded NUL characters are accepted.

## Building from source

### Build fails with GCC or MSVC

Mecari requires a **Clang** C++20 toolchain (its dependency Gloop is Clang-only). Install
Clang and make sure Bazel picks it up (e.g. `CC=clang CXX=clang++`). See
[BUILDING.md](BUILDING.md).
<!-- TODO(verify): exact toolchain setup per OS (clang-cl on Windows?) -->

### `bazelisk` not found / wrong Bazel version

Install [Bazelisk](https://github.com/bazelbuild/bazelisk). `scripts/build_native.py` writes
`.bazelversion` into the build workspace so Bazelisk downloads the Bazel version used by
upstream CI (9.x). Pass `--bazel /path/to/bazelisk` if it is not on `PATH`.

### Submodule is empty

```bash
git submodule update --init third_party/mecari
```

## See also

- [README](../README.md)
- [API reference](API.md)
- [Models](MODELS.md)
- [Building from source](BUILDING.md)
- [Architecture](ARCHITECTURE.md)
