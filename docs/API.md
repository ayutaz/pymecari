# API reference

This page describes the public Python API of pymecari. It follows the internal contract in
[design/python_api_contract.md](design/python_api_contract.md). pymecari has not been
released yet; the API may still change before 1.0.

Status legend: ✅ Verified / 🚧 Being verified / ❌ Not supported. Everything on this page is
🚧 until the first release.
<!-- TODO(verify): re-check every signature on this page against the implemented src/pymecari/ before the first release -->

- [Module-level functions](#module-level-functions)
- [`Analyzer`](#analyzer)
- [Result types](#result-types-pymecaritypes)
- [Offsets](#offsets)
- [Accent information](#accent-information)
- [Models](#models-pymecarimodels)
- [Phonemes](#phonemes-pymecariphonemes)
- [Errors](#errors-pymecarierrors)
- [Environment variables](#environment-variables)
- [Thread safety](#thread-safety)
- [Low-level native layer](#low-level-native-layer-internal)

## Module-level functions

```python
import pymecari

pymecari.reading(text: str) -> str
pymecari.pronunciation(text: str) -> str
pymecari.accent(text: str) -> list[AccentPhrase]
pymecari.g2p(text: str, *, kana: bool = False) -> list[str]
pymecari.analyze(text: str, *, model: str = "prons_pitch") -> AnalysisResult

pymecari.normalize(text: str) -> str
pymecari.split_moras(pron: str) -> list[str]
pymecari.count_moras(pron: str) -> int

pymecari.download_model(name: str = "prons_pitch", *, force: bool = False, progress: bool = False) -> Path
pymecari.model_path(name: str) -> Path
pymecari.cache_dir() -> Path
pymecari.__version__: str
```

| Function | Model used | Returns |
|---|---|---|
| `reading(text)` | `readings` | Reading of the whole text (furigana style). |
| `pronunciation(text)` | `prons` | Pronunciation of the whole text (TTS style). |
| `accent(text)` | `prons_pitch` | Accent phrases (`AccentPhrase`). |
| `g2p(text, kana=False)` | `prons_pitch` | Phonemes (see [`pymecari.phonemes`](#phonemes-pymecariphonemes)); with `kana=True`, katakana moras instead. |
| `analyze(text, model=...)` | `model` (default `prons_pitch`) | Full structured result (`AnalysisResult`). |
| `normalize(text)` | none | Mecari input normalization (`NormalizeAndRewrite`). |
| `split_moras(pron)` | none | Moras of a pronunciation; characters that are not part of a mora become individual code points. |
| `count_moras(pron)` | none | Number of moras (`LengthInMora`). |

The module-level functions reuse one lazily created, process-wide `Analyzer` per model.
Creating it is thread-safe. The first call for a model may download it (see
[MODELS.md](MODELS.md)) and takes longer than later calls.

## `Analyzer`

```python
class Analyzer:
    def __init__(
        self,
        model: str = "prons_pitch",
        *,
        model_path: str | os.PathLike | None = None,
        offline: bool | None = None,
        max_decompressed_bytes: int = 0,
    ) -> None: ...

    def analyze(self, text: str) -> AnalysisResult: ...
    def analyze_batch(self, texts, *, num_threads: int | None = None) -> list[AnalysisResult]: ...

    def reading(self, text: str) -> str: ...
    def pronunciation(self, text: str) -> str: ...
    def accent(self, text: str) -> list[AccentPhrase]: ...
    def g2p(self, text: str, *, kana: bool = False) -> list[str]: ...

    model_info: ModelInfo
    def close(self) -> None: ...
    def __enter__(self) -> "Analyzer": ...
    def __exit__(self, *exc) -> None: ...
```
<!-- TODO(verify): exact signatures of the Analyzer shortcut methods and whether model_info is a property -->

| Parameter | Meaning |
|---|---|
| `model` | Model key: `"readings"`, `"readings_pitch"`, `"prons"`, `"prons_pitch"`. Aliases such as `"mecari_prons_pitch"` or `"mecari_prons_pitch.bin.xz"` are accepted. |
| `model_path` | Load this file instead of the cached model (`.bin.xz` or raw `.bin`). |
| `offline` | `True` forbids downloading; `None` follows `PYMECARI_OFFLINE`. |
| `max_decompressed_bytes` | Upper bound on XZ output when loading the model. `0` means the library default (512 MiB). |

- One `Analyzer` holds one native engine. It is immutable after creation and can be shared
  between threads.
- `analyze_batch(texts, num_threads=...)` analyzes many texts and returns results in input
  order. `num_threads=None` picks a default. <!-- TODO(verify): default value of num_threads -->
- `close()` releases the native engine. It is idempotent and waits for in-flight calls to
  finish. Calling `analyze()` after `close()` raises `PymecariError`.
- Use `with Analyzer(...) as a:` to close automatically.

The shortcut methods apply to the analyzer's own model. For example, `Analyzer("readings").g2p()`
would not have accent information. <!-- TODO(verify): behavior of accent()/g2p() on models without pitch accent (empty list vs. error) -->

```python
from pymecari import Analyzer

with Analyzer("prons_pitch") as a:
    result = a.analyze("今日は良い天気です。")
    for token in result.tokens:
        print(token.surface, token.start, token.end, token.pron)
    for phrase in result.accent_phrases:
        print(phrase.text, phrase.pron, phrase.accent_type)
```

## Result types (`pymecari.types`)

All result types are frozen, slotted dataclasses with a `to_dict()` method.

### `AnalysisResult`

| Field | Type | Meaning |
|---|---|---|
| `text` | `str` | The original input text. |
| `normalized_text` | `str` | The text after Mecari's input normalization. |
| `tokens` | `tuple[Token, ...]` | Tokens in order. |
| `trailing_whitespace` | `str` | Original text after the last token. |
| `has_pitch_accent` | `bool` | Whether the model predicts pitch accent. |
| `model` | `ModelInfo` | The model that produced this result. |
| `pron` (property) | `str` | Reading of the whole text for `readings` models, pronunciation for `prons` models. |
| `accent_phrases` (property) | `tuple[AccentPhrase, ...]` | Accent phrases; `()` when the model has no pitch accent. |
| `to_dict()` / `to_json()` | | Plain dict / JSON string. |

`to_dict()` uses the field names above as keys. The exact JSON shape (for example, whether
properties such as `pron` and `accent_phrases` are included) is 🚧 being verified.
<!-- TODO(verify): exact to_dict()/to_json() output shape, including properties and nested ModelInfo -->

### `Token`

| Field | Type | Meaning |
|---|---|---|
| `surface` | `str` | Slice of the **original** text. |
| `normalized_surface` | `str` | Slice of `normalized_text`. |
| `leading_whitespace` | `str` | Original text between the previous token and this one. |
| `start`, `end` | `int` | Code-point offsets in the original text (`text[start:end] == surface`). |
| `byte_start`, `byte_end` | `int` | UTF-8 byte offsets in the original text. |
| `norm_start`, `norm_end` | `int` | Code-point offsets in `normalized_text`. |
| `norm_byte_start`, `norm_byte_end` | `int` | UTF-8 byte offsets in `normalized_text`. |
| `is_semiotic` | `bool` | Numbers, dates, times, amounts, ... (semiotic class). |
| `semiotic_type` | `str \| None` | Semiotic class name (e.g. `"CARDINAL"`) when available. |
| `pron_parts` | `tuple[PronPart, ...]` | Pronunciation parts of this token. |
| `pron` (property) | `str` | Concatenation of the `pron` of all non-special parts. |

### `PronPart`

| Field | Type | Meaning |
|---|---|---|
| `pron` | `str` | Reading or pronunciation of this part, depending on the model. |
| `moras` | `tuple[str, ...]` | `pron` split into moras. |
| `is_special` | `bool` | `True` for the special pronunciations `"∅"`, `"*"` and `"sil*"`. |
| `is_foreign_script` | `bool` | The part comes from foreign-script (e.g. Latin) to kana conversion. |
| `has_accent` | `bool` | `False` for models without pitch accent. |
| `phrase_start` | `bool` | An accent phrase starts at this part. |
| `accent_type` | `int \| None` | Accent nucleus in moras; `0` = heiban (flat); `None` when `has_accent` is `False`. |

The script of `pron` (hiragana vs. katakana) for `prons` models is 🚧 being verified.
<!-- TODO(verify): hiragana or katakana in PronPart.pron for prons / prons_pitch -->

### `AccentPhrase`

| Field | Type | Meaning |
|---|---|---|
| `text` | `str` | Surface text of the phrase. |
| `pron` | `str` | Pronunciation of the phrase. |
| `moras` | `tuple[str, ...]` | Moras of the phrase. |
| `accent_type` | `int \| None` | 1-based index of the accent nucleus mora; `0` = heiban (flat); `None` = unknown. |
| `start`, `end` | `int` | Code-point offsets of the phrase in the original text. |
| `token_indices` | `tuple[int, ...]` | Indices into `AnalysisResult.tokens`. |

### `ModelInfo`

| Field | Type | Meaning |
|---|---|---|
| `name` | `str` | Model key, e.g. `"prons_pitch"`. |
| `release` | `str` | Upstream model release, e.g. `"models-20261212"`. |
| `sha256` | `str \| None` | SHA256 of the model file, when known. |
| `path` | `str \| None` | Path of the loaded file, when loaded from a file. |
| `pron_type` | `str` | `"readings"`, `"prons"` or `"tenji"`. |
| `has_pitch_accent` | `bool` | Whether the model predicts pitch accent. |

## Offsets

pymecari reports two kinds of offsets. Do not mix them.

| Offsets | Unit | Into | Use for |
|---|---|---|---|
| `start` / `end` | Python `str` index (Unicode code points) | original `text` | Slicing in Python: `text[t.start:t.end]` |
| `byte_start` / `byte_end` | UTF-8 bytes | original `text` encoded as UTF-8 | Slicing `text.encode("utf-8")`, interop with C/C++/Rust/Go |
| `norm_start` / `norm_end` | code points | `normalized_text` | |
| `norm_byte_start` / `norm_byte_end` | UTF-8 bytes | `normalized_text` | |

- Characters outside the BMP (e.g. emoji) count as **one** code point but four UTF-8 bytes.
  JavaScript, Java and C# index strings in UTF-16 code units, where such characters count as
  two. Convert before passing offsets to those languages.
- Code-point offsets are not grapheme-cluster offsets: a base character plus a combining
  mark is two code points.
- Normalization can change the text (for example full-width/half-width forms). Use the
  `start`/`end` offsets to map back to the original text, and `norm_*` for
  `normalized_text`.
- Whitespace that is not part of any token is kept in `Token.leading_whitespace` and
  `AnalysisResult.trailing_whitespace`, so the original text can be reconstructed as
  `"".join(t.leading_whitespace + t.surface for t in tokens) + trailing_whitespace`.
  <!-- TODO(verify): this reconstruction identity holds for all inputs (normalization edge cases) -->

## Accent information

- Only the `*_pitch` models predict accent. With `readings` or `prons`,
  `PronPart.has_accent` is `False`, `PronPart.accent_type` is `None`, and
  `AnalysisResult.accent_phrases` is `()`.
- `accent_type == 0` means **heiban** (flat, no down-step). It is a real prediction.
- `accent_type is None` means **no information**. Never treat `None` as `0`.
- For `AccentPhrase`, a positive `accent_type` *n* means the pitch falls after the *n*-th
  mora (1-based) of the phrase.

## Models (`pymecari.models`)

```python
MODEL_RELEASE = "models-20261212"
MODELS: dict[str, ModelSpec]      # "readings", "readings_pitch", "prons", "prons_pitch" (+ optional "tenji")

@dataclass(frozen=True)
class ModelSpec:
    name: str
    filename: str
    sha256: str
    size: int
    url: str
    pron_type: str                # "readings" | "prons" | "tenji"
    has_pitch_accent: bool

def cache_dir() -> Path
def model_path(name) -> Path      # where the model is (or would be) cached
def is_cached(name) -> bool
def download_model(name="prons_pitch", *, force=False, progress=False) -> Path
def ensure_model(name) -> Path    # cached -> verify -> path; else download unless PYMECARI_OFFLINE=1
def verify_model(path, sha256) -> None   # raises ModelIntegrityError
```

See [MODELS.md](MODELS.md) for model differences, cache layout and offline use.

## Phonemes (`pymecari.phonemes`)

```python
def kana_to_phonemes(kana: str) -> list[str]               # katakana/hiragana -> phonemes (OpenJTalk-like inventory)
def to_phonemes(result: AnalysisResult) -> list[str]        # flat phonemes, pau between phrases where appropriate
def to_prosody_symbols(result: AnalysisResult) -> list[str] # piper-plus style: ^ ... $ / ?, # phrase boundary, [ rise, ] fall
```

See [PIPER_PLUS.md](PIPER_PLUS.md) for the phoneme inventory and prosody symbols.

## Errors (`pymecari.errors`)

```
PymecariError
├── NativeLibraryError        # native library missing, failed to load, or ABI mismatch
├── ModelError
│   ├── ModelNotFoundError    # model not cached and downloading is disabled
│   ├── ModelDownloadError    # network / HTTP failure
│   ├── ModelIntegrityError   # SHA256 mismatch
│   └── ModelLoadError        # model rejected by the native loader (corrupt, unsupported, too large)
└── AnalysisError             # analysis failed (e.g. invalid input)
```

Native status codes (`MECARI_INVALID_ARGUMENT`, `MECARI_INTERNAL`, ...) are mapped to these
exceptions, and the native error message is kept in the exception message.
<!-- TODO(verify): exact status-code -> exception mapping in the implementation -->

## Environment variables

| Variable | Effect |
|---|---|
| `PYMECARI_CACHE_DIR` | Cache directory (overrides `$XDG_CACHE_HOME/pymecari`, `~/.cache/pymecari`, `%LOCALAPPDATA%\pymecari\Cache`). |
| `PYMECARI_OFFLINE` | `1` disables downloads; a missing model raises `ModelNotFoundError`. |
| `PYMECARI_NATIVE_LIB` | Path of the native library to load instead of the one in the wheel (for development and custom builds). |

## Thread safety

- The native engine is immutable after creation; `analyze()` on one `Analyzer` is safe from
  many threads at once.
- ctypes releases the GIL during native calls, so threads analyze in parallel.
  `analyze_batch(num_threads=...)` uses this.
- `close()` must not be relied on to interrupt work: it waits for in-flight calls and then
  frees the engine.
- Free-threaded CPython (3.13t / 3.14t) is targeted but 🚧 being verified.
  <!-- TODO(verify): free-threaded CPython support -->

## Low-level native layer (internal)

`pymecari._native` wraps the C ABI (`native/include/pymecari/mecari_capi.h`) with ctypes
(`NativeEngine`, `load_library()`, `abi_version()`, `build_info()`, ...). It is an
**internal** API: it may change without notice and is not covered by semantic versioning.
Use the public API above instead. See [ARCHITECTURE.md](ARCHITECTURE.md) for the design.

## See also

- [README](../README.md)
- [Models](MODELS.md)
- [Architecture](ARCHITECTURE.md)
- [Troubleshooting](TROUBLESHOOTING.md)
- [piper-plus integration](PIPER_PLUS.md)
