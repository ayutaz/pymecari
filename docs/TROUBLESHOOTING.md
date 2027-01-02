# Troubleshooting

Start with `python -m pymecari doctor` in the affected environment. Add `-m NAME`
for each required model. Follow the JSON `hint` on failure. The check is offline.
If a CLI operation fails, read the cause and the `hint:` line on stderr.
See [cache checks and transfer](API.md#model-cache-management).

This page lists common problems with pymecari as **symptom → cause → fix**. Find your error
message or symptom in the list below. If it is not here, see
[Reporting a problem](#reporting-a-problem).

- Installation and native library
  - [`NativeLibraryError`: library not found or failed to load](#nativelibraryerror-library-not-found-or-failed-to-load)
  - [`NativeLibraryError`: ABI version mismatch](#nativelibraryerror-abi-version-mismatch)
  - [Windows: DLL load failed](#windows-dll-load-failed)
  - [macOS: library blocked by Gatekeeper](#macos-library-blocked-by-gatekeeper)
  - [Alpine Linux / musl: no wheel](#alpine-linux--musl-no-wheel)
- Models
  - [`ModelDownloadError`](#modeldownloaderror)
  - [`ModelNotFoundError` in offline mode](#modelnotfounderror-in-offline-mode)
  - [`ModelIntegrityError`](#modelintegrityerror)
  - [`ModelLoadError`](#modelloaderror)
  - [High memory use when loading a model](#high-memory-use-when-loading-a-model)
  - [I cannot find (or want to move) the model cache](#i-cannot-find-or-want-to-move-the-model-cache)
  - [The train command or training tools are missing](#the-train-command-or-training-tools-are-missing)
  - [The `tenji` model or converter does not work as expected](#the-tenji-model-or-converter-does-not-work-as-expected)
- Results
  - [I need part-of-speech tags or base forms](#i-need-part-of-speech-tags-or-base-forms)
  - [Offsets do not match in JavaScript / C# / Java](#offsets-do-not-match-in-javascript--c--java)
  - [`readings` and `prons` give different results](#readings-and-prons-give-different-results)
  - [`accent_type` is `None`](#accent_type-is-none)
  - [`AnalysisError` for strings with lone surrogates](#analysiserror-for-strings-with-lone-surrogates)
- Building from source
  - [Build fails with GCC or MSVC](#build-fails-with-gcc-or-msvc)
  - [`bazelisk` not found / wrong Bazel version](#bazelisk-not-found--wrong-bazel-version)
  - [The submodule is empty](#the-submodule-is-empty)

Status legend: ✅ Verified / 🚧 Being verified / ❌ Not supported

## Installation and native library

pymecari ships a native shared library inside the wheel, under `pymecari/_lib/`:
`libmecari_capi.so` on Linux, `libmecari_capi.dylib` on macOS, `mecari_capi.dll` on Windows.

### `NativeLibraryError`: library not found or failed to load

| Cause | Fix |
|---|---|
| Unsupported platform: pip fell back to a source distribution or installed a wheel for another platform, so the library is missing. | Check which platforms have wheels in [PLATFORMS.md](PLATFORMS.md). |
| Installed from a git checkout without building. The library is not in git. | Build it with `python scripts/build_native.py` (see [BUILDING.md](BUILDING.md)). |
| You want to use a custom build. | Point pymecari at it: `export PYMECARI_NATIVE_LIB=/path/to/libmecari_capi.so` |

### `NativeLibraryError`: ABI version mismatch

**Symptom.** A message such as
`... has ABI version 2, but this pymecari expects 1; reinstall pymecari or rebuild the native library`.

**Cause.** The native library reports `mecari_capi_abi_version()`, and the Python package expects
a specific version. A mismatch usually means `PYMECARI_NATIVE_LIB` points to a library built from
a different pymecari version, or a stale library was left in `src/pymecari/_lib/`.

**Fix.** Rebuild the library from the same checkout, or unset `PYMECARI_NATIVE_LIB`.

### Windows: DLL load failed

**Causes and fixes.**

- Python architecture: use a 64-bit Python (x86_64 or arm64). 32-bit Python has no wheel. See
  [PLATFORMS.md](PLATFORMS.md).
- Missing runtime DLLs: the DLL is built with the MSVC runtime linked statically (see
  [BUILDING.md](BUILDING.md), Windows), so it should need no VC++ redistributable. 🚧 Not yet
  checked on a clean Windows machine.
  <!-- TODO(verify): Windows DLL runtime dependencies from a dumpbin check on a clean machine -->
- Antivirus: check that antivirus software did not quarantine `mecari_capi.dll`.
- Paths with non-ASCII characters: 🚧 being verified.
  <!-- TODO(verify): loading from a non-ASCII site-packages path on Windows -->

See [PLATFORMS.md](PLATFORMS.md) for the Windows status.

### macOS: library blocked by Gatekeeper

**Cause.** Wheels installed with pip are normally not quarantined. A wheel or library downloaded
with a browser can be, and macOS then refuses to load it.

**Fix.** Remove the quarantine attribute:

```bash
xattr -dr com.apple.quarantine /path/to/site-packages/pymecari/_lib
```

### Alpine Linux / musl: no wheel

**Cause.** musllinux wheels are not provided. ❌ Not supported. pip falls back to the source distribution, and its
build fails: the Bazel binary that bazelisk downloads is linked against glibc and does not run on musl. Details in
[PLATFORMS.md](PLATFORMS.md#alpine-linux--musl-musllinux).

**Fix.** Use a glibc-based image such as `python:3.13-slim` (Debian), where the manylinux wheels are tested.
Building from source on Alpine with Bazel 9 from Alpine's `edge/testing` repository (`BAZEL=bazel`, see
[BUILDING.md](BUILDING.md)) may work but is untested (🚧).
<!-- TODO(verify): building from source on Alpine with the edge/testing bazel package. -->

## Models

### `ModelDownloadError`

Models are downloaded from `https://github.com/google/mecari/releases/download/models-20261226/`.

| Cause | Fix |
|---|---|
| No internet access, or a firewall blocks GitHub. | Download the file on another machine and place it in the cache, or use `Analyzer(model_path=...)`. See [MODELS.md](MODELS.md#offline-and-air-gapped-use). |
| You are behind a proxy. | Set `HTTPS_PROXY` (and `HTTP_PROXY`) as usual. The downloader uses `urllib.request.urlopen` with the default opener, which reads these variables. 🚧 Not yet tested behind a real proxy. <!-- TODO(verify): download through a real proxy --> |
| `PYMECARI_MODEL_BASE_URL` uses a scheme other than `http`, `https` or `file`. | Fix the URL. |
| `download_model(force=True)` was called in offline mode. | Unset `PYMECARI_OFFLINE` / pass `offline=False`, or drop `force=True`. |
| Timed out waiting for the download lock (another process is downloading the same model). | Wait for the other process to finish, then retry. |
| Several processes started with an empty cache. | This is supported: they share `<file>.lock`; wait for the first download to finish. If a stale `.part` remains after a killed process, retry with the same cache. |

### `ModelNotFoundError` in offline mode

**Cause.** `PYMECARI_OFFLINE=1` (or `offline=True`) is set and the model is not in the cache.

**Fix.** Download it first while online (`pymecari.download_model("prons_pitch")`), or place the
file at `<cache>/models/models-20261226/<file>`.

### `ModelIntegrityError`

**Cause.** The file's size or SHA256 does not match the pinned value. Online, pymecari deletes a
corrupted cached file and downloads it again by itself, so you usually see this error when:

- the cached file was modified or only partly copied, and offline mode stops pymecari from
  downloading it again; or
- a freshly downloaded file does not match (for example, a mirror set with
  `PYMECARI_MODEL_BASE_URL` serves a different file).

**Fix.** Download the model again while online:

```python
import pymecari
pymecari.download_model("prons_pitch", force=True)
```

or delete the cached file (see [the cache](#i-cannot-find-or-want-to-move-the-model-cache)). If
the error persists right after a fresh download from the official release, please open an issue.

If the failure concerns a legacy `.bin.xz` cache, remove only the incomplete `.bin` sidecar and
leave the verified `.bin.xz` in place; pymecari will expand it again. A truncated XZ stream is
rejected and is never used as a raw model. For the current `models-20261226` release, remove the
corrupt raw `.bin` and re-run `download_model()`; there is no XZ fallback in that release.

### `ModelLoadError`

**Cause.** The native loader rejected the file: it is corrupt, not a Mecari model, or its
decompressed size exceeds `max_decompressed_bytes` (default 512 MiB).

**Fix.** Re-download the file. Do not raise `max_decompressed_bytes` for files from untrusted
sources.

### High memory use when loading a model

**Cause.** With a native library of C ABI v1 minor 2 or later, a named current model is
memory-mapped from a verified raw `.bin`, and processes share it. pymecari falls back to a
copy-based path when that is not possible: `PYMECARI_MMAP=0`, a cache directory that is not
writable, an older native library, or `model_path=` pointing at a legacy `.bin.xz`. How it works:
[API.md](API.md#model-loading).

**Fix.**

- Keep memory-mapped loading on: leave `PYMECARI_MMAP` unset and use a writable cache (or give a
  raw `.bin` with `model_path=`).
- Reuse one `Analyzer` (it is thread-safe) or the module-level functions, which share one
  analyzer per model, instead of creating many.
- Use a model without `pitch` if you do not need accents (they are smaller).
- Call `close()` (or use `with`) when done.

Measured load time and memory: [BENCHMARKS.md](BENCHMARKS.md#モデルの読み込みとメモリ) (Japanese).

### I cannot find (or want to move) the model cache

```python
import pymecari
print(pymecari.cache_dir())
print(pymecari.model_path("prons_pitch"))
```

Set `PYMECARI_CACHE_DIR` to move it. The layout is described in [MODELS.md](MODELS.md#cache).
The current `models-20261226` cache contains verified raw `.bin` artifacts. Legacy `.bin.xz`
files may produce a raw `.bin` sidecar (17–31 MB, see [MODELS.md](MODELS.md#sizes));
`PYMECARI_MMAP=0` selects the copy-based path.

### The `tenji` model or converter does not work as expected

`Analyzer("tenji")` produces readings using `mecari_tenji.bin` alone.
Japanese input to `TenjiConverter` also needs `ja_tenji_whitespace.bin`
and native ABI 1 minor 5 or newer. The 0.6 build reports 1.10.
Check `pymecari info` and any `PYMECARI_NATIVE_LIB` override.

On a connected machine run `pymecari download tenji tenji_whitespace`.
Add `pron_aligner` if you enable alignment. Preserve both [cache directories](MODELS.md#cache)
when transferring to an offline machine. `pymecari.kana_to_tenji()` and
`pymecari.tenji_to_hiragana()` require no models.

### The train command or training tools are missing

Check `python -m pymecari info` in the active environment. Version 0.5.1
has no `train` command. With 0.6, use `train --check` with the required
training and development files to validate the data. Actual training needs
the separate [Linux x86_64 or aarch64 kit](TRAINING.md) and a fresh output directory.
On Windows use a Linux x86_64 environment under WSL2. Point `--tools`
at the extracted kit and check the runtime requirements in the guide.

## Results

### I need part-of-speech tags or base forms

**Cause.** Mecari is a reading / pronunciation / pitch-accent predictor, **not** a morphological
analyzer. It does not predict part-of-speech, conjugation or base forms, so pymecari does not
provide them.

**Fix.** Use a morphological analyzer (for example one based on MeCab or Sudachi) alongside
pymecari.

### Offsets do not match in JavaScript / C# / Java

**Cause.** `Token.start` / `end` are Python code-point offsets; `byte_start` / `byte_end` are
UTF-8 byte offsets. JavaScript, C# and Java use UTF-16 code units, where characters outside the
BMP (emoji, some rare kanji) count as two.

**Fix.** Convert offsets before using them there. See [API.md](API.md#offsets).

### `readings` and `prons` give different results

**Cause.** This is expected. `readings` gives furigana-style readings (東京 → とうきょう), `prons`
gives what is pronounced (東京 → とーきょー, particle は → わ).

**Fix.** Pick the model that fits your use. See [MODELS.md](MODELS.md#readings-vs-prons).

### `accent_type` is `None`

**Cause.** `None` means "no accent information":

- the model has no pitch accent (`readings` or `prons`); or
- the part carries no accent information (pauses such as punctuation, or a word over upstream's
  accent limit of 31 moras). An `AccentPhrase` is also `None` when such a part comes before its
  nucleus.

`0` is not "unknown": for an `AccentPhrase` it means heiban (flat), for a `PronPart` it means the
pitch does not fall inside that part.

**Fix.** Use `prons_pitch` or `readings_pitch` for accents. `PronPart.accent_type` counts from
the start of the part; use `AccentPhrase.accent_type` for the phrase.

### `AnalysisError` for strings with lone surrogates

**Cause.** The native layer rejects invalid UTF-8 (`MECARI_INVALID_ARGUMENT`). A Python `str`
that contains lone surrogates (e.g. from `surrogateescape` decoding) cannot be encoded as UTF-8,
so pymecari raises `AnalysisError` (with `status` `None`) before calling the native code.

**Fix.** Clean the text first, e.g. `text.encode("utf-8", "replace").decode("utf-8")`. Embedded
NUL characters are accepted.

## Building from source

### Build fails with GCC or MSVC

**Cause.** Mecari requires a **Clang** C++20 toolchain (its dependency Gloop is Clang-only).

**Fix.** Install Clang and make sure Bazel picks it up (e.g. `CC=clang CXX=clang++`; on Windows,
LLVM's `clang-cl`). The setup per OS is in [BUILDING.md](BUILDING.md).

### `bazelisk` not found / wrong Bazel version

**Cause.** The build uses [Bazelisk](https://github.com/bazelbuild/bazelisk).
`scripts/build_native.py` writes `.bazelversion` into the build workspace so Bazelisk downloads
the Bazel version used by upstream CI (9.x).

**Fix.** Install Bazelisk. Pass `--bazel /path/to/bazelisk` if it is not on `PATH`.

### The submodule is empty

**Cause.** `third_party/mecari` was not initialized.

**Fix.**

```bash
git submodule update --init third_party/mecari
```

### A kana-written number is preceded by the wrong reading of `は`

Some Mecari model revisions can return `ハ` for the particle in text such as
`電話番号はさん、きゅう、よんです。`. The normal analyzer preserves the
official model output. To make a reviewed, source-scoped correction, build an
explicit profile with `groups=["kana_numbers"]` and pass it to
`Analyzer.analyze_with()` or the equivalent CLI `--profile` workflow.

```python
from pymecari import Analyzer
from pymecari.profiles import profile

text = "電話番号はさん、きゅう、よんです。"
rules = profile([text], groups=["kana_numbers"])
with Analyzer("prons") as analyzer:
    corrected = analyzer.analyze_with(text, dictionary=rules)
```

The rule is generated from the supplied source text and only matches the
following kana context. It is not a general replacement of every `は`.
The option does not infer a telephone number or claim that a kana sequence is
correct. Review generated rules before applying them to a dataset.

### An IVS or unknown kanji has no reliable reading

Mecari can mark an uncovered or unknown part with `*`. Do not replace that
marker with a guessed reading. Keep the original span for review and use a
`ReadingOverride` or `UserDictionary` only when a source-backed reading is
available. Normalized context profiles keep an ideographic variation selector
with its base character, so a correction cannot silently split an IVS span.

## Reporting a problem

Open an issue at <https://github.com/ayutaz/pymecari/issues> with the output of:

```bash
python -c "import sys, platform, pymecari; print(sys.version, platform.platform(), platform.machine(), pymecari.__version__)"
```

pymecari is an unofficial community project. Please do not report pymecari problems to the
upstream Google Mecari repository unless you can reproduce them with the official Mecari tools.

## See also

- [README](../README.md)
- [API reference](API.md)
- [Models](MODELS.md)
- [Platforms](PLATFORMS.md)
- [Building from source](BUILDING.md)
- [Architecture](ARCHITECTURE.md)
