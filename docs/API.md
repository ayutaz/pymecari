# API reference

This page documents the public Python API of pymecari, an unofficial community binding for
Google's Mecari (not affiliated with Google). It is implemented in `src/pymecari/` and agreed in
[design/python_api_contract.md](design/python_api_contract.md). pymecari is before 1.0, so the
API may still change.

Supported platforms and what was tested where: [PLATFORMS.md](PLATFORMS.md) (status legend:
✅ Verified / 🚧 Being verified / ❌ Not supported).

- [Quick reference](#quick-reference)
- [Analyze text](#analyze-text): `reading`, `pronunciation`, `accent`, `g2p`, `analyze`
- [`Analyzer`](#analyzer)
- [Shared analyzers](#shared-analyzers)
- [Text utilities](#text-utilities): `normalize`, `split_moras`, `count_moras`
- [Models](#models): `download_model`, `model_path`, `cache_dir`, `pymecari.models`
- [Phonemes](#phonemes-pymecariphonemes)
- [Result types](#result-types-pymecaritypes)
- [Offsets](#offsets)
- [Accent information](#accent-information)
- [Errors](#errors-pymecarierrors)
- [Forced readings and user dictionaries](#forced-readings-and-user-dictionaries): `analyze_with`, `ReadingOverride`, `UserDictionary`
- [Auxiliary models](#auxiliary-models): `PronAligner`, `Analyzer.foreign_to_kana`, Tenji conversion
- [Command line](#command-line): `pymecari preprocess`, `analyze`, `diagnostics`, `corpus`, `tenji`, `download`, `cache`, `readings`, `info`, `train`
- [Speech features](#speech-features-06), [mapping](reference/speech.md#mapping-text-to-speech-units) and [Open JTalk migration](OPENJTALK.md)
- [Model loading](#model-loading)
- [Environment variables](#environment-variables)
- [Thread safety](#thread-safety)
- [Low-level native layer (internal)](#low-level-native-layer-internal)

## Quick reference

```python
import pymecari

# Analyze text (shared analyzers; models are downloaded on first use)
pymecari.reading(text: str) -> str
pymecari.pronunciation(text: str) -> str
pymecari.accent(text: str) -> list[AccentPhrase]
pymecari.g2p(text: str, *, kana: bool = False) -> list[str]
pymecari.analyze(text: str, *, model: str = "prons_pitch") -> AnalysisResult

# Analyzer objects
pymecari.Analyzer(model: str = "prons_pitch", *, model_path=None, offline=None,
                  max_decompressed_bytes=0)
pymecari.get_shared_analyzer(model: str) -> Analyzer
pymecari.close_shared_analyzers() -> None

# Forced readings and user dictionaries (C ABI v1 minor 3)
Analyzer.analyze_with(text, overrides=(), *, dictionary=None) -> AnalysisResult
pymecari.ReadingOverride(start: int, end: int, pron: str, accent_type: int | None = None)
pymecari.UserDictionary(entries=()) / UserDictionary.load(path)
pymecari.ContextDictionary(rules) / ContextDictionary.load(path)

# Auxiliary models and Tenji conversion (C ABI v1 minors 4--12)
Analyzer.foreign_to_kana(text) -> list[tuple[str, str | None]]
pymecari.PronAligner(*, model_path=None, offline=None)
PronAligner.align(surface, pron, *, robust=False) -> PronAlignment
PronAligner.to_pron(surface, reading, *, for_tenji=False) -> str
pymecari.TenjiConverter(*, mecari_model_path=None, whitespace_model_path=None,
                        pron_aligner_model_path=None, use_pron_aligner=False,
                        offline=None, max_decompressed_bytes=0)
pymecari.kana_to_tenji(kana) -> TenjiResult
pymecari.tenji_to_hiragana(tenji) -> TenjiResult

# Text utilities (no model needed)
pymecari.normalize(text: str, *, for_braille: bool = False) -> str
pymecari.split_moras(pron: str) -> list[str]
pymecari.count_moras(pron: str) -> int

# Models
pymecari.download_model(name: str | ModelSpec = "prons_pitch", *, force: bool = False,
                        progress: bool = False, offline: bool | None = None) -> Path
pymecari.model_path(name: str | ModelSpec = "prons_pitch") -> Path
pymecari.cache_dir() -> Path
pymecari.MODELS, pymecari.MODEL_RELEASE   # pymecari.models.AUX_MODELS: auxiliary models

pymecari.__version__: str
```

## Analyze text

These module-level functions use the [shared analyzers](#shared-analyzers). The first call for a
model may download it (see [MODELS.md](MODELS.md)), so it takes longer than later calls.

| Function | Model used | Returns |
|---|---|---|
| `reading(text)` | `readings` | Hiragana reading of the whole text (furigana style). |
| `pronunciation(text)` | `prons` | Hiragana pronunciation of the whole text (`ー` for long vowels, particles as spoken). |
| `accent(text)` | `prons_pitch` | Accent phrases (`list[AccentPhrase]`). |
| `g2p(text, kana=False)` | `prons_pitch` | Phonemes from [`pymecari.phonemes.to_phonemes`](#phonemes-pymecariphonemes); with `kana=True`, katakana moras instead. |
| `analyze(text, model=...)` | `model` (default `prons_pitch`) | Full structured result (`AnalysisResult`). |

Example recorded with the 0.5.0 models:

```python
>>> pymecari.reading("今日はいい天気です。")
'きょうはいいてんきです'
>>> pymecari.pronunciation("今日はいい天気です。")
'きょーわいーてんきです'
>>> for p in pymecari.accent("東京都に行きました。"):
...     print(p.text, p.pron, p.accent_type)
東京都に とーきょーとに 3
行きました いきました 3
>>> pymecari.g2p("今日はいい天気です。")
['ky', 'o', 'o', 'w', 'a', 'i', 'i', 't', 'e', 'N', 'k', 'i', 'd', 'e', 's', 'u']
>>> pymecari.g2p("今日はいい天気です。", kana=True)
['キョ', 'ー', 'ワ', 'イ', 'ー', 'テ', 'ン', 'キ', 'デ', 'ス']
```

Punctuation (`。`, `、`) is a special pause pronunciation (`sil-*`). It is left out of `pron` and
of the moras.

Errors: non-`str` text raises `TypeError`; an unknown `model` name raises `ValueError`. Model
download and loading errors are listed under [Errors](#errors-pymecarierrors).

## `Analyzer`

```python
Analyzer(
    model: str = "prons_pitch",
    *,
    model_path: str | os.PathLike[str] | None = None,
    offline: bool | None = None,
    max_decompressed_bytes: int = 0,
)
```

An analyzer bound to one model. Use it directly in applications instead of the module-level
functions when you want to control the model's lifetime.

```python
from pymecari import Analyzer

with Analyzer("prons_pitch") as a:
    result = a.analyze("今日は良い天気です。")
    for token in result.tokens:
        print(token.surface, token.start, token.end, token.pron)
    for phrase in result.accent_phrases:
        print(phrase.text, phrase.pron, phrase.accent_type)
```

### Constructor parameters

| Parameter | Meaning |
|---|---|
| `model` | Model key: `"readings"`, `"readings_pitch"`, `"prons"`, `"prons_pitch"`, or `"tenji"`. File stems and both raw `.bin` and legacy `.bin.xz` names are accepted. Unknown names raise `ValueError`. Tenji accent fields are unavailable; use `TenjiConverter` for staged kana/braille conversion. |
| `model_path` | Load this local file instead of the cache (`.bin.xz` or raw `.bin`). No download and **no SHA256 check**. `model` is ignored and `model_info.name` is derived from the file name. A missing file raises `ModelNotFoundError`. |
| `offline` | `True` forbids downloading, `False` allows it, `None` follows `PYMECARI_OFFLINE`. |
| `max_decompressed_bytes` | Upper bound on XZ output when loading the model. `0` means the library default (512 MiB). A negative value raises `ValueError`. |

### Methods and properties

| Member | Purpose |
|---|---|
| `analyze(text) -> AnalysisResult` | Analyze one text. Any length; newlines are fine. Non-`str` input raises `TypeError`. |
| `analyze_batch(texts, *, num_threads=None) -> list[AnalysisResult]` | Analyze many texts in parallel. Results are in input order. |
| `analyze_iter(texts, *, num_threads=None, batch_size=None, output="result", on_error="raise")` | Stream: yields results lazily in input order with bounded memory. `output="pron"` yields only the reading string. See [DATASET_PREPROCESSING.md](DATASET_PREPROCESSING.md). |
| `analyze_fields(text, fields=("pron",), *, prosody_style="piper-plus") -> dict` | Return only selected fields. Supported names are `pron`, `moras`, `accent`, `phonemes`, `prosody`, `normalized`, `tokens`, and `full`. A pron-only request uses the light native output path. ABI minor 10 allows combinations of `pron`, `moras`, `accent` and `normalized` to skip token metadata. Older libraries keep the compact fallback. All three field selection methods require a pitch-accent model for `prosody`. A mismatch raises `ValueError` before consuming any input, even with `on_error="return"` (on first iteration for streaming). |
| `analyze_batch_fields(texts, fields=("pron",), *, num_threads=None, prosody_style="piper-plus") -> list[dict]` | Batch form of `analyze_fields`, preserving input order. |
| `analyze_iter_fields(texts, fields=("pron",), *, num_threads=None, batch_size=None, on_error="raise", prosody_style="piper-plus")` | Bounded streaming form of `analyze_fields`. With `on_error="return"`, an `AnalysisError` is yielded in the failed item's position. |
| `reading(text) -> str` | `analyze(text).pron`. |
| `pronunciation(text) -> str` | Same as `reading()`. |
| `accent(text) -> list[AccentPhrase]` | Accent phrases; `[]` for models without pitch accent. |
| `g2p(text, *, kana=False) -> list[str]` | Phonemes (`to_phonemes`), or katakana moras with `kana=True`. |
| `reading_batch` / `pronunciation_batch` / `accent_batch` / `g2p_batch` | The shortcuts above for many texts (same keyword arguments plus `num_threads`). Results are in input order. |
| `g2p_iter(texts, *, kana=False, num_threads=None, batch_size=None)` | Yield one list of phones (or katakana moras) per input. Uses the bounded `analyze_iter` pipeline. Keep the analyzer open until the stream is exhausted. |
| `analyze_batch_with(texts, *, dictionary, num_threads=None)` | Apply a dictionary to one batch and preserve input order. |
| `analyze_iter_with(texts, *, dictionary, num_threads=None, batch_size=None)` | Apply the same dictionary to bounded batches in input order. A failing batch yields no partial results. |
| `analyze_with(text, overrides=(), *, dictionary=None) -> AnalysisResult` | Analyze with pronunciations (and accents) forced on spans. See [Forced readings and user dictionaries](#forced-readings-and-user-dictionaries). |
| `to_markup(text, overrides=(), *, dictionary=None) -> str` | The mcorpus markup line `analyze_with` analyzes (every token annotated). |
| `analyze_markup(markup, *, ignore_accent=False) -> AnalysisResult` | Low level: analyze one line of upstream's mcorpus markup with its annotations as constraints. |
| `foreign_to_kana(text) -> list[tuple[str, str \| None]]` | Kana for each space-delimited word (mostly Latin script), from the model's embedded foreign_to_kana model. See [Auxiliary models](#auxiliary-models). |
| `model_info -> ModelInfo` (property) | The loaded model. |
| `closed -> bool` (property) | Whether `close()` was called. |
| `close() -> None` | Release the native engine. |
| `with Analyzer(...) as a:` | Closes the analyzer on exit. |

Notes:

- One `Analyzer` holds one native engine (the whole model in memory). The engine is immutable
  after creation, so one `Analyzer` can be shared between threads.
- `analyze_batch` / `analyze_iter`: `num_threads=None` uses the number of usable CPUs (at most 32;
  `analyze_batch` also uses no more threads than there are texts): `PYMECARI_NUM_THREADS` if set,
  otherwise the CPU affinity mask capped by the cgroup CPU quota (v2 or v1; see
  [CPU budget](#cpu-budget); `pymecari.analyzer.usable_cpu_count()` returns this number). `1` runs in the calling thread.
  Other values must be positive integers (`ValueError` otherwise). A non-`str` item raises
  `TypeError`.
- With a native library that has the batch API (C ABI v1 minor 1 or later, shipped with
  pymecari 0.2.0 or later), `analyze_batch`, `analyze_iter` and the `*_batch` shortcuts analyze
  each batch on native threads without holding the GIL, and `reading()` skips building the full
  result. Results are identical to the original path, which is still used with older libraries.
- `analyze_iter` keeps at most two batches (`batch_size`, default 1024) in memory. With
  `on_error="raise"` the first failing text raises after the results before it; with
  `on_error="return"` an `AnalysisError` is yielded in its place. This includes lone
  surrogates. Invalid types and input iterator errors stop the stream after
  preceding results. Closing the generator cancels
  work that has not started.
- The `*_fields` methods project the same `AnalysisResult` contract into a small dictionary.
  `fields="pron"` or `fields=("pron",)` uses the native pronunciation-only path and avoids
  constructing structured Python result objects. Other fields use the compact native result,
  then construct only the requested output values. `full` is equivalent to
  `AnalysisResult.to_dict()` and cannot be combined with another field.
- `reading()` and `pronunciation()` return the same thing. Which one you get depends on the
  analyzer's model, not on the method name.
- `g2p()` works with any model, but only `prons` models give pronunciations (`readings` models
  give spellings such as `とうきょう`).
- `close()` is idempotent and lets in-flight calls finish first. Calling `analyze()` after
  `close()` raises `PymecariError`. The analyzer is also closed when it is garbage-collected.

## Shared analyzers

```python
pymecari.get_shared_analyzer(model: str) -> Analyzer
pymecari.close_shared_analyzers() -> None
```

- `get_shared_analyzer(model)` returns one process-wide `Analyzer` per model, created lazily on
  first use (thread-safe). Aliases resolve to the same analyzer. A closed shared analyzer is
  re-created on the next call.
- The module-level functions (`reading`, `pronunciation`, `accent`, `g2p`, `analyze`) use it.
- `close_shared_analyzers()` closes all of them and frees their model memory.

## Text utilities

These call the native library directly and need no model.

| Function | Returns |
|---|---|
| `normalize(text, *, for_braille=False) -> str` | Mecari input normalization (`NormalizeAndRewrite`). |
| `split_moras(pron) -> list[str]` | Moras of a pronunciation. Characters that are not part of a mora become individual code points. |
| `count_moras(pron) -> int` | Number of moras (`LengthInMora`; only kana and `ー` count). |

Non-`str` input raises `TypeError`; native failures raise `AnalysisError`.

`pymecari.split_moras` is not the same function as
[`pymecari.phonemes.split_moras`](#phonemes-pymecariphonemes): the phonemes version is pure
Python and drops non-kana characters unless `keep_non_kana=True`.

## Models

The most common calls are available from `pymecari`:

```python
pymecari.download_model("prons_pitch", progress=True)  # download into the cache if needed
pymecari.model_path("prons_pitch")                     # where the model is (or would be) cached
pymecari.cache_dir()                                   # the cache root (not created)
```

The full module `pymecari.models`:

```python
MODEL_RELEASE = "models-20261226"
PronType = Literal["readings", "prons", "tenji"]
MODELS: dict[str, ModelSpec]   # five analyzer models, including "tenji"

AUX_MODELS: dict[str, ModelSpec]   # "pron_aligner", "foreign_to_kana", "tenji_whitespace"

@dataclass(frozen=True, slots=True)
class ModelSpec:
    name: str
    filename: str                # raw "mecari_<name>.bin" by default; legacy .bin.xz accepted
    sha256: str
    size: int                    # size of the downloaded file in bytes
    url: str
    pron_type: PronType          # "readings" | "prons" | "tenji"
    has_pitch_accent: bool
    bin_size: int | None = None      # raw .bin: pinned size
    bin_sha256: str | None = None    # uncompressed .bin: pinned SHA256
    kind: str = "analyzer"           # "analyzer" or the auxiliary model's role
    release: str = MODEL_RELEASE
    project: str = "google/mecari"
    cache_namespace: str | None = None
    is_compressed: bool              # read-only property derived from filename

def resolve_model(name: str | ModelSpec) -> ModelSpec
def cache_dir() -> Path
def model_path(name: str | ModelSpec = "prons_pitch") -> Path
def is_cached(name: str | ModelSpec = "prons_pitch") -> bool
def ensure_model(name: str | ModelSpec = "prons_pitch", *, offline: bool | None = None,
                 progress: bool = False) -> Path
def download_model(name: str | ModelSpec = "prons_pitch", *, force: bool = False,
                   progress: bool = False, offline: bool | None = None) -> Path
def verify_model(path: str | os.PathLike[str], sha256: str, *, size: int | None = None) -> None
def bin_path(name: str | ModelSpec = "prons_pitch") -> Path
def ensure_model_bin(name: str | ModelSpec = "prons_pitch", *, offline: bool | None = None,
                     progress: bool = False) -> Path | None

# Download tunables (module attributes; change them before downloading)
DOWNLOAD_RETRIES = 3      # retries after the first failed attempt
RETRY_BACKOFF = 1.0       # seconds; waits 1, 2, 4, ... x this value
DOWNLOAD_TIMEOUT = 60.0   # socket timeout in seconds
LOCK_TIMEOUT = 1800.0     # seconds to wait for another process' download lock
```

| Function | Behavior |
|---|---|
| `resolve_model` | Accepts a key, `"mecari_<name>"` or `"mecari_<name>.bin[.xz]"`; a `ModelSpec` is returned unchanged. Unknown names raise `ValueError`; other types raise `TypeError`. |
| `cache_dir` | The resolved cache root (see [Environment variables](#environment-variables)). Not created. |
| `model_path` | Where the model is (or would be) cached. |
| `is_cached` | Cheap check: the file exists with the expected size (no hashing). |
| `ensure_model` | Returns the path of a verified cached model, downloading it if needed. See below. |
| `download_model` | Without `force`, same as `ensure_model`. With `force=True`, always downloads again; in offline mode that raises `ModelDownloadError`. |
| `verify_model` | Raises `ModelNotFoundError` if the file does not exist and `ModelIntegrityError` on a size or SHA256 mismatch. |
| `AUX_MODELS` | Auxiliary models: `"pron_aligner"`, standalone `"foreign_to_kana"`, and `"tenji_whitespace"`. `resolve_model`, `model_path`, `ensure_model` and `download_model` accept them; `Analyzer` rejects them with `ValueError`. |
| `bin_path` | Where the uncompressed copy (`mecari_<name>.bin`) is (or would be) cached. |
| `ensure_model_bin` | Returns the verified raw `.bin` directly. For legacy `.bin.xz`, it creates a verified raw copy atomically when possible. Cached files are checked for size and SHA256 on every access; the marker is diagnostic only. |

- `ensure_model` checks the cached file's size and SHA256 on every access. A corrupted file is
  deleted and downloaded again. When offline, a missing model raises `ModelNotFoundError` and a
  corrupted one `ModelIntegrityError`.
- `offline=None` follows `PYMECARI_OFFLINE`.
- `progress=True` writes download progress to stderr.
- `bin_path` / `ensure_model_bin` live in `pymecari.models` (not re-exported at the top level).

See [MODELS.md](MODELS.md) for model differences, the cache layout and offline use.

## Phonemes (`pymecari.phonemes`)

Turns an `AnalysisResult` into OpenJTalk-style phonemes and piper-plus prosody symbols. Pure
Python (standard library only).

```python
def to_phonemes(result: AnalysisResult, *, n_variants: bool = False, devoice: bool = False,
                extended: bool = False) -> list[str]
def to_prosody_symbols(result: AnalysisResult, *, n_variants: bool = True, devoice: bool = False,
                       extended: bool = False,
                       style: Literal["piper-plus", "espnet"] = "piper-plus") -> list[str]
def mora_prosody(result: AnalysisResult, *, extended: bool = False) -> tuple[MoraProsody, ...]
def kana_to_phonemes(kana: str, *, extended: bool = False) -> list[str]
def split_moras(pron: str, *, keep_non_kana: bool = False) -> list[str]
def apply_n_variants(tokens: Sequence[str]) -> list[str]
def devoice_vowels(tokens: Sequence[str]) -> list[str]
def question_marker(text: str) -> str
PROSODY_SYMBOLS: frozenset[str]   # "^", "$", "?", "?!", "?.", "?~", "_", "#", "[", "]"

@dataclass(frozen=True, slots=True)
class MoraProsody:                 # one mora, returned by mora_prosody()
    mora: str                      # katakana, e.g. "キョ"
    phonemes: tuple[str, ...]
    phrase_index: int              # 0-based accent phrase index
    a1: int; a2: int; a3: int      # OpenJTalk-style A1/A2/A3 (not clipped to +-49)
    accent_type: int | None        # phrase nucleus; 0 = heiban; None = unknown
    mora_count: int                # moras in the phrase
    high: bool | None              # Tokyo-style pitch; None when the accent is unknown
    pause_before: bool
```

```python
>>> from pymecari.phonemes import to_prosody_symbols
>>> to_prosody_symbols(pymecari.analyze("東京都に行きました。"))
['^', 't', 'o', '[', 'o', 'ky', 'o', ']', 'o', 't', 'o', 'n', 'i', 'i', '[', 'k', 'i', 'm', 'a', ']', 'sh', 'i', 't', 'a', '$']
```

- `to_phonemes` gives flat OpenJTalk-style phonemes (pauses become `pau`; no leading/trailing
  `sil`). It works with any model.
- `to_prosody_symbols` adds piper-plus prosody symbols: `^` sentence start, `$` end (`?`, `?!`,
  `?.`, `?~` for questions), `_` pause, `#` accent phrase boundary, `[` rise, `]` fall.
- `to_prosody_symbols` and `mora_prosody` need a pitch-accent model result (e.g. `prons_pitch`)
  and raise `ValueError` otherwise. `to_prosody_symbols` also raises `ValueError` for an unknown
  `style`.
- A phrase whose accent is unknown (same rule as `AccentPhrase.accent_type is None`, see
  [Accent information](#accent-information)) gets no `[` / `]`, only its `#` / `_` boundaries.
  In `mora_prosody`, its moras have `accent_type=None` and `high=None`; `a1` uses the heiban
  formula (`a2 - mora_count`) as a placeholder so that A1/A2/A3 stay well-formed.
- The marks of a mora without phonemes (`ー` at the start or right after a pause) are placed right
  after the previous token (`ーか` with nucleus 1 → `^ ] [ k a $`).
- The kana table is OpenJTalk's plus the kana it lacks: `ヵ`/`ゕ` → `k a`, `ヷ ヸ ヹ ヺ` →
  `v a`, `v i`, `v e`, `v o` (Mecari keeps these in prons).

See [PIPER_PLUS.md](PIPER_PLUS.md) for the phoneme inventory, the options and the prosody symbols.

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
| `accent_phrases` | `tuple[AccentPhrase, ...]` | Accent phrases, built at analysis time; `()` when the model has no pitch accent. |
| `pron` (property) | `str` | Hiragana reading (`readings` models) or pronunciation (`prons` models) of the whole text; the concatenation of `Token.pron`. |
| `moras` (property) | `tuple[str, ...]` | Moras of all tokens (concatenation of `Token.moras`). |

Methods: `to_dict()` and `to_json(**kwargs)`. `to_json` is `json.dumps(to_dict(), ...)` with
`ensure_ascii=False` by default; other keyword arguments are passed to `json.dumps`.

`to_dict()` shape:

```text
AnalysisResult -> {text, normalized_text, pron, has_pitch_accent, trailing_whitespace,
                   model: {ModelInfo}, tokens: [Token], accent_phrases: [AccentPhrase]}
Token          -> {surface, normalized_surface, leading_whitespace, start, end, byte_start, byte_end,
                   norm_start, norm_end, norm_byte_start, norm_byte_end, is_semiotic, semiotic_type,
                   pron, pron_parts: [PronPart]}
PronPart       -> {pron, moras, is_special, is_foreign_script, has_accent, phrase_start, accent_type}
AccentPhrase   -> {text, pron, moras, accent_type, start, end, token_indices}
ModelInfo      -> {name, release, sha256, path, pron_type, has_pitch_accent}
```

The `pron` properties are included; the `moras` properties of `Token` / `AnalysisResult` and
`AccentPhrase.mora_count` are not. Tuples become lists.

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
| `semiotic_type` | `str \| None` | Semiotic class name when available (e.g. `"INTEGER"` for `2026`), else `None`. |
| `pron_parts` | `tuple[PronPart, ...]` | Pronunciation parts of this token (one token can have several). |
| `pron` (property) | `str` | Concatenation of the `pron` of all non-special parts. |
| `moras` (property) | `tuple[str, ...]` | Concatenation of the `moras` of all non-special parts. |

### `PronPart`

| Field | Type | Meaning |
|---|---|---|
| `pron` | `str` | Reading or pronunciation of this part in **hiragana**, for every model. Special parts keep their marker (`"∅"`, `"*"`, `"sil-…"`). |
| `moras` | `tuple[str, ...]` | `pron` split into moras (`split_moras`); `()` for special parts. Characters that are not kana stay as individual code points. |
| `is_special` | `bool` | `True` for the special pronunciations `"∅"` (silent), `"*"` (unknown) and `"sil*"` (pause, e.g. punctuation). |
| `is_foreign_script` | `bool` | The token's surface is in a foreign script (e.g. Latin) converted to kana. |
| `has_accent` | `bool` | Whether this part carries accent information. Always `False` for models without pitch accent and for special parts. |
| `phrase_start` | `bool` | An accent phrase starts at this part. |
| `accent_type` | `int \| None` | Accent nucleus position **within this part** (1-based mora index from the start of the part); `0` = the pitch does not fall inside this part; `None` = no accent information (`has_accent` is `False`). |

`PronPart.accent_type` is *not* the phrase-level accent type: a phrase spanning several parts has
its nucleus in at most one of them. Use [`AccentPhrase.accent_type`](#accentphrase) for the
phrase-level value.

### `AccentPhrase`

| Field | Type | Meaning |
|---|---|---|
| `text` | `str` | Original text of the tokens in the phrase (`text[start:end]` of the input). |
| `pron` | `str` | Hiragana pronunciation of the phrase (non-special parts joined). |
| `moras` | `tuple[str, ...]` | **Kana moras only** (kana and `ー`); this is what `accent_type` counts. |
| `accent_type` | `int \| None` | Accent nucleus as a 1-based mora index **within the phrase** (the last high mora before the fall); `0` = heiban (flat, no fall); `None` = unknown: no part of the phrase carries accent information, or a part without it (e.g. a word over upstream's accent limit) comes before the nucleus. |
| `start`, `end` | `int` | Code-point offsets of the phrase in the original text. |
| `token_indices` | `tuple[int, ...]` | Contiguous indices into `AnalysisResult.tokens`. |
| `mora_count` (property) | `int` | `len(moras)`. |

Pauses (`sil*`, `*`) end a phrase and belong to no phrase. `∅` parts belong to no phrase but do
not end it. If a phrase boundary falls inside a token, that token appears in both phrases'
`token_indices` and their `[start, end)` ranges overlap. See
[ARCHITECTURE.md](ARCHITECTURE.md#10-accent-information-and-accent-phrases) for the full algorithm.

### `ModelInfo`

| Field | Type | Meaning |
|---|---|---|
| `name` | `str` | Model key, e.g. `"prons_pitch"` (derived from the file name when loaded with `model_path`). |
| `release` | `str` | Upstream model release, `"models-20261226"` for the default models. |
| `sha256` | `str \| None` | Expected SHA256 of the cached model; `None` when loaded with `model_path`. |
| `path` | `str \| None` | Path of the loaded file. |
| `pron_type` | `str` | Reported by the engine: `"readings"`, `"prons"`, `"tenji"` or `"unknown"`. |
| `has_pitch_accent` | `bool` | Reported by the engine: whether the model predicts pitch accent. |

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
- Code-point offsets are not grapheme-cluster offsets: a base character plus a combining mark is
  two code points.
- Normalization can change the text, e.g. `"ＡＢＣ　１２３"` → `"ABC 123"`, `"㈱"` → `"(株)"`,
  half-width `"ﾃｽﾄ"` → `"テスト"`. Use `start`/`end` to map back to the original text and
  `norm_*` for `normalized_text`.
- Whitespace that is not part of any token is kept in `Token.leading_whitespace` and
  `AnalysisResult.trailing_whitespace`. The original text can be reconstructed as
  `"".join(t.leading_whitespace + t.surface for t in tokens) + trailing_whitespace`.

## Accent information

- Only the `*_pitch` models predict accent. With `readings` or `prons`,
  `PronPart.has_accent` is `False`, `PronPart.accent_type` is `None`, and
  `AnalysisResult.accent_phrases` is `()`.
- **`0` vs. `None`.** `0` is a real prediction: for a `PronPart`, "the pitch does not fall in this
  part"; for an `AccentPhrase`, heiban (flat). `None` means **no information**. Never treat
  `None` as `0`.
- **Part vs. phrase.** `PronPart.accent_type` counts moras from the start of the *part*;
  `AccentPhrase.accent_type` counts from the start of the *phrase*. For a phrase, the nucleus is
  (moras of the earlier parts in the phrase) + (the part's `accent_type`).
- **Parts without accent information in a pitch result.** Upstream gives `has_accent=False` for
  a regular part it does not label, e.g. a pronunciation over its accent limit (31 moras, such as
  `Antidisestablishmentarianismantidisestablishmentarianism`). The part stays in its phrase, but
  its pitch is unknown. The phrase is therefore `None` unless the nucleus was already found in an
  earlier part (`これは<long word>です` → `None`; a nucleus found only after the part is not
  used). Parts without any kana mora do not count.
- Example: `accent("東京都に行きました。")` gives `東京都に` / `とーきょーとに` / `accent_type=3`
  (moras `と ー きょ ー と に`, the fall comes after `きょ`) and `行きました` / `いきました` /
  `accent_type=3`.

## Errors (`pymecari.errors`)

```
PymecariError                 # .status: native status code (absl::StatusCode numbering) or None
├── NativeLibraryError        # native library missing, failed to load, missing symbol, or ABI mismatch
├── ModelError
│   ├── ModelNotFoundError    # model file missing / not cached while offline (also a FileNotFoundError)
│   ├── ModelDownloadError    # network / HTTP failure, unsupported URL scheme, forced download while offline, download-lock timeout
│   ├── ModelIntegrityError   # size or SHA256 mismatch
│   └── ModelLoadError        # model rejected by the native loader (corrupt, unsupported, too large)
└── AnalysisError             # analysis failed (e.g. text that cannot be encoded as UTF-8)
```

- All exceptions are importable from `pymecari` and `pymecari.errors`.
- `ModelNotFoundError` also subclasses the built-in `FileNotFoundError`, so
  `except FileNotFoundError` catches it too.
- Not `PymecariError`: unknown model names raise `ValueError`, and non-`str` text raises
  `TypeError`.
- Embedded NUL characters in text are allowed.

How native failures are mapped:

| Where | Exception | `status` |
|---|---|---|
| Loading the shared library, missing symbols, ABI version ≠ 1; `PronAligner` with a library older than minor 4 | `NativeLibraryError` | `None` |
| `mecari_engine_create` / `mecari_engine_create_ex` (loading model bytes), `mecari_pron_aligner_create` | `ModelLoadError` | native code, e.g. `3` (`INVALID_ARGUMENT`) for an unsupported/corrupted FlatBuffer |
| Analysis (`mecari_engine_analyze_json`, `mecari_engine_analyze`, each item of `mecari_engine_analyze_batch`, `mecari_engine_analyze_markup`), `foreign_to_kana`, `PronAligner.align` / `to_pron`, `normalize`, `split_moras` | `AnalysisError` | native code |
| `str` with lone surrogates (cannot be encoded as UTF-8; checked in Python) | `AnalysisError` | `None` |
| A feature that needs a newer native library (`analyze_with`, `analyze_markup`, `foreign_to_kana`), or a call after `close()` | `PymecariError` | `None` |

The message has the form `"<operation> failed [<STATUS_NAME>]: <native message>"`.

## Forced readings and user dictionaries

`Analyzer.analyze_with()` forces the pronunciation of parts of a text, for names, technical terms
or words the model reads differently than you want. It needs a native library with C ABI v1
minor 3 (pymecari 0.2.0 or later); with an older library it raises `PymecariError`.

```python
from pymecari import Analyzer, ReadingOverride, UserDictionary

a = Analyzer("prons_pitch")
r = a.analyze_with("今日は良い天気です。", [ReadingOverride(0, 2, "こんにち")])
r.pron                       # 'こんにちわよいてんきです'

# accent_type (pitch models): 1-based mora of the accent nucleus, 0 = heiban, None = predict
r = a.analyze_with("端を歩く。", [ReadingOverride(0, 1, "はし", 2)])
r.tokens[0].pron_parts[0].accent_type   # 2

d = UserDictionary({"鬼滅の刃": "きめつのやいば", "刃": ("じん", 1)})
a.analyze_with("鬼滅の刃の刃は鋭い", dictionary=d).pron   # 'きめつのやいばのじんわするどい'
d = UserDictionary.load("user_dict.tsv")   # surface<TAB>pron[<TAB>accent_type] per line
```

- `ReadingOverride(start, end, pron, accent_type=None)`: `start` / `end` are `str` offsets into
  `text` (as `Token.start` / `Token.end`). `pron` is hiragana in the model's style: a reading for
  `readings*` models, a pronunciation for `prons*` models (`わ` for the particle は, `ー` for long
  vowels). It must not contain whitespace, the markup characters `{}()[]<>#\`, or `^ ! * ∅`.
  `accent_type` is used by pitch models only; a value larger than the number of moras raises
  `ValueError`. Tuples `(start, end, pron[, accent_type])` also work.
- How it works: the text is analyzed as usual, then every token is annotated in upstream's
  mcorpus markup (the overridden spans with the given pronunciation, every other token with the
  pronunciation it already had) and analyzed again with the annotations as path constraints
  (upstream `--apply_markup_constraints`). So other tokens keep their pronunciation, and accents
  (pitch models) are predicted again around the forced spans. A span inside a token splits it:
  the rest of that token is analyzed on its own.
- Normalization rewrites some character sequences as a whole (e.g. `ー` between digits in a
  phone number). Where a token boundary splits such a sequence, the tokens are merged into one
  token with several pronunciation parts; the pronunciation string is unchanged. An override
  with `accent_type` that would have to be merged raises `ValueError` (use a larger span).
- Offsets, `surface`, whitespace and `text` of the result refer to the original text, like
  `analyze()`. `normalized_text` equals that of `analyze()`.
- A text with overrides must be one line (`ValueError` otherwise); split it first.
- Invalid or overlapping spans, and spans that cover only characters normalization deletes
  (e.g. U+00AD), raise `ValueError`. Without any override (or dictionary match) `analyze_with`
  returns `analyze(text)`.
- `UserDictionary(entries=())` takes a mapping `{surface: pron}` / `{surface: (pron, accent_type)}`
  or an iterable of `(surface, pron[, accent_type])`. `add(surface, pron, accent_type=None)` adds
  or replaces one entry (invalid values raise `ValueError`, checked like a `ReadingOverride`).
  `load(path)` reads a UTF-8 TSV file; empty lines and lines starting with `#` are skipped, and an
  empty `accent_type` column means "predict". `find(text) -> list[ReadingOverride]` returns the
  matches. `len(d)`, `surface in d` and iteration over `(surface, pron, accent_type)` also work.
- `UserDictionary` matches surfaces as plain substrings, leftmost first and then longest, without
  overlaps; it does not look at word boundaries (`京都` also matches inside `東京都`). Where an
  explicit override and a dictionary match cover the same characters, the override wins.
- `pymecari.map_analysis(result, *, extended=False, aligner=None, robust=False, include_accent=False)` exposes token,
  mora, phoneme, and uncovered-text records. Python `start`/`end` and UTF-8 `byte_start`/`byte_end`
  are separate coordinates. Without an explicit `PronAligner`, unit spans are token-granular and
  `exact` is false. A supplied aligner may narrow a unit to an aligner source chunk, marked
  `granularity="aligned"`; this remains non-exact when one source chunk covers multiple moras.
  Failed alignment safely falls back to token-level spans. No aligner is created or downloaded
  implicitly.
- Cost: about two analyses per text plus Python work, so only texts that need it should go
  through `analyze_with` (the CLI's `--user-dict` re-analyzes only texts with a dictionary match).
- Compatibility: for the markup `to_markup()` builds, the constrained analysis equals the
  official CLI (`--input_format=corpus --apply_markup_constraints`, with and without
  `--ignore_markup_pitch_accent`) byte for byte; `scripts/compare_markup_with_cli.py` checks it
  in the compatibility workflow.
- `analyze_markup()` takes upstream's markup directly (`今日{こんにち}は{わ}`, accents as
  `今日(^こ!んにち)`, see `third_party/mecari/mecari/mcorpus/README.md`). Unannotated text is
  analyzed around the annotated spans. `result.text` is the text of the markup (annotations and
  escapes removed, whitespace before an annotated span reduced to one space).

### Mapping pitch accents to output units (0.6)

```python
from pymecari import Analyzer, map_analysis

with Analyzer("prons_pitch") as analyzer:
    mapped = map_analysis(analyzer.analyze("今日は晴れ。"), include_accent=True)
moras, phones = mapped.moras, mapped.phonemes
for phrase in mapped.accent_phrases or ():
    units = phones[phrase.phoneme_start:phrase.phoneme_end]
    nucleus = phrase.nucleus_mora_index
    print(phrase.original.text, [unit.value for unit in units],
          moras[nucleus].value if nucleus is not None else None)
```

The original and normalized spans cover whole tokens. If two phrases share
one token their text may overlap. Use the half-open mora and phoneme ranges
to select the output units of each phrase. Indices start at zero and refer to
the flattened mapping, which records pauses separately as gaps. The phrase
`accent_type` is one-based for a nucleus, zero for flat, and `None` if unknown.
When the mapped kana and the source phrase disagree, `moras_match` is false
and the nucleus index is omitted (`None`). The default mapping still omits
the `accent_phrases` key from `to_dict()`.

### Context-dependent dictionaries (0.6)

Use `ContextDictionary` to limit an override to a particular phrase. The left and
right strings are literal, case-sensitive neighbours in the original text. They
are outside the overridden span. Matching is literal. With the default `boundary=True`,
a rule cannot cut through an ASCII identifier, a decimal number or a
comma-grouped number. This also checks full-width neighbours. Set
`boundary=False` on a rule only for intentional substring matches.
Flat TSV/CSV dictionaries keep their original substring behavior.

```python
from pymecari import Analyzer, ContextDictionary, ContextRule

rules = ContextDictionary([
    ContextRule("目下", "もっか", right="の課題"),
    ContextRule("目下", "めした", right="の人"),
    ContextRule("人気", "ひとけ", left="夜道に", right="がない"),
])
rules.save("words.context.json")
with Analyzer("prons_pitch") as analyzer:
    result = analyzer.analyze_with("目下の人", dictionary=rules)
    print(result.pron)  # めしたのひと
```

`ContextRule(surface, pron, left="", right="", accent_type=None, priority=0, boundary=True)` accepts
the same pronunciation and accent values as `UserDictionary.add`. Supply both
neighbours to require both, or leave both empty for a fallback. A rule with
`accent_type=0` forces a flat accent on a pitch model. `None` lets the model predict it.

At each position the longest matching surface wins. For the same surface,
the highest integer `priority` wins, followed by the most surrounding
characters (`len(left) + len(right)`). A tie that
disagrees on the pronunciation or accent leaves the whole span unforced.
No shorter match is retried inside that span. Inspect `rules.explain(text)`
for the winning rules and unresolved ties. Each `ContextMatch` has original
Python string offsets `start` and `end`, a tuple of top-ranked `rules`, and
an `override` that is `None` on conflict. `rules.find(text)` returns only
resolved overrides. As with the flat dictionary, explicit overrides passed to
`analyze_with` or `to_markup` take precedence over overlapping matches.

Pass `normalize=True` to `ContextDictionary` to compare NFKC forms of
the surface and both neighbours. Offsets still refer to the original string.
A compatibility expansion cannot be split. If independently normalized
units do not reproduce the normalized input, only a whole-input match is attempted.

`Analyzer.analyze_batch_with(texts, dictionary=rules, num_threads=2)`
batches distinct sentences, constrains matches and restores duplicates in
input order. Keep the dictionary unchanged during the call. For a small
reusable currency or decimal profile, see
[term_profiles.py](../examples/term_profiles.py). Each rule covers a
specified literal amount, date, counter or product. Other values use the
normal analyzer. [Review proposed changes](DATASET_PREPROCESSING.md)
with `pymecari.review.review` before applying an updated profile.

Save one file per use case. `ContextDictionary.load(path)` reads UTF-8 JSON.
Use the suffix `.context.json` to select this format with the CLI.

```sh
pymecari analyze --user-dict words.context.json "目下の課題"
pymecari preprocess input.txt -o result.jsonl --user-dict words.context.json --workers 2
```

## Auxiliary models

Auxiliary Mecari/Tenji models and the explicit analysis/diagnostics entry points are available
with C ABI v1 minors 4--12. See the [migration guide](MIGRATING_0_5.md).

```python
import pymecari

a = pymecari.Analyzer("prons_pitch")
a.foreign_to_kana("emperor world Python")
# [('emperor', 'えんぺらー'), ('world', 'わーるど'), ('Python', 'ぱいそん')]

with pymecari.PronAligner() as al:      # downloads mecari_pron_aligner.bin (556,696 bytes) once
    al.align("東京", "とうきょう").pairs    # (('東', 'とう'), ('京', 'きょう'))
    al.align("武井", "たけー").pairs        # (('武', 'たけ'), ('井', 'ー'))  "ー" first: doubtful
    al.to_pron("女王", "じょおう")          # 'じょおー'
    al.to_pron("武井", "たけい")            # 'たけい'
```

- `Analyzer.foreign_to_kana(text)` runs upstream's foreign-word-to-kana model on its own. It is
  embedded in every released analysis model except `tenji`; the standalone
  `mecari_foreign_to_kana.bin` is available for explicit conversion.
  The text is split on spaces and tabs; each word gets its kana, or `None` when the model finds no
  conversion. Non-`str` input raises `TypeError`; a text that cannot be encoded as UTF-8 raises
  `AnalysisError`. Thread-safe.
- `PronAligner` loads upstream's pronunciation aligner (`mecari/pron_converter`). Without
  `model_path` it uses the cache like the analysis models (SHA256 checked, `offline` /
  `PYMECARI_OFFLINE` respected, `pymecari download pron_aligner` fetches it); `model_path` loads a
  local file (no SHA256 check; a missing file raises `ModelNotFoundError`). A file that is not a
  valid aligner model raises `ModelLoadError`; a native library older than minor 4 raises
  `NativeLibraryError`.
  - `align(surface, pron, *, robust=False) -> PronAlignment`: character-level alignment. `pairs`
    joined give back `surface` and `pron`; `cost` (smaller is better) is `None` when no alignment
    was found, and then `pairs` is the whole input as one pair. `robust=True` also guesses the
    reading of characters the data does not know from their neighbours
    (`GetRobustPronAlignment`). A part starting with `ー` marks a doubtful pronunciation.
  - `to_pron(surface, reading, *, for_tenji=False) -> str`: pronunciation of a hiragana reading,
    guided by the spelling (long vowels become `ー` only where the spelling allows).
    `for_tenji=True` uses upstream's rules for braille.
  - Non-`str` arguments raise `TypeError`; calls after `close()` raise `PymecariError`.
  - `path` (property) is the loaded file; `closed` (property) tells whether `close()` was called.
  - Thread-safe; `close()` (or `with`) releases it.
- `PronAlignment(surface, pron, pairs, cost)` (frozen, in `pymecari.types`) has `aligned` and
  `to_dict()`.

### Tenji conversion

```python
from pymecari import TenjiConverter, kana_to_tenji, tenji_to_hiragana

kana_to_tenji("とーきょー")
tenji_to_hiragana("⠞⠒⠈⠪⠒")
with TenjiConverter() as converter:
    converter.japanese_to_kana_for_tenji("東京の23区")
    converter.japanese_to_tenji("東京の23区")
```

`kana_to_tenji` and `tenji_to_hiragana` are model-free. The model-backed converter uses
`mecari_tenji.bin` and `ja_tenji_whitespace.bin`; the pronunciation aligner is optional. Results
contain the converted text, UTF-8 byte-level `icu::Edits` spans, validated Python code-point
spans, and diagnostics. Reverse conversion recovers hiragana and braille structure only; it does
not restore the original kanji. See the [independent 0.6 comparison](audit/v060.md#pr-117) for conversion and analysis coverage.

For `preprocess`, Tenji-only output fields are selected explicitly and cannot be mixed with normal
analysis fields: `tenji_kana`, `tenji`, `tenji_kana_edits`, `tenji_edits`, `tenji_hiragana`, and
`tenji_hiragana_edits`. The reverse fields consume braille input and return hiragana plus the
validated edit records; they do not reconstruct the original kanji. JSONL, Parquet and Arrow support
[retrying failed rows](MIGRATING_0_5.md#preprocessing-and-recovery) for both directions.

## Command line

Installing the package adds a `pymecari` command (also `python -m pymecari`). Analysis commands use the Python API.
Conversion, model management and optional pronunciation training have their own options.
Use `pymecari COMMAND --help` for the flags accepted by each command.

| Command | What it does |
|---|---|
| `pymecari corpus INPUT` | Stream plain, mcorpus, or LTSV sentence blocks through `Analyzer.analyze_options`. Use `--input-format detect\|plain\|corpus\|ltsv` and `--output-format ltsv\|mcorpus\|json\|compact\|pron`. LTSV input requires `ltsv` or `mcorpus` output. |
| `pymecari preprocess INPUT -o OUTPUT` | Analyze a TXT (one text per line), JSONL, CSV, TSV (gzip / zstd / XZ compressed too), Parquet or Arrow IPC file (or `-` for stdin) in order, writing JSONL / CSV / TSV / Parquet / Arrow with the requested `--fields`. Checkpoints every `--checkpoint-every` records; `--resume` continues after an interruption. |
| `pymecari analyze [TEXT ...]` | Analyze arguments or stdin lines. The default is full JSON per text. Use `--table` for a table, `--config` for saved options or `--profile` for explicit rules. |
| `pymecari diagnostics [TEXT ...]` | Print bounded upstream diagnostic JSON for the arguments (or stdin lines), including normalized text and available diagnostic sections/messages. It does not claim probabilities or N-best scores. |
| `pymecari tenji OPERATION [TEXT ...]` | Convert Japanese text, kana, or Unicode braille. Operations are `japanese-to-kana`, `japanese-to-tenji`, `kana-to-tenji`, and `tenji-to-hiragana`; omitted text reads UTF-8 lines from stdin. |
| `pymecari download [MODEL ...]` | Download models into the cache (default: every model in `pymecari.MODELS`, `tenji` included; `pron_aligner`, `foreign_to_kana`, and `tenji_whitespace` when named). `-q/--quiet` hides the progress output. |
| `pymecari readings ACTION ...` | Generate, inspect and merge dictionaries, [review proposed corrections](#review-pronunciations-before-applying-changes) or manage local candidates. Use `pymecari readings --help` to list actions. |
| `pymecari cache ACTION [MODEL ...]` | [Inspect or transfer verified model files](#model-cache-management). `remove` previews changes unless you pass `--apply`. |
| `pymecari train --train TRAIN --dev DEV [--holdout FILE]` | 0.7. Use `--check` to validate approved JSONL, CSV, TSV or Parquet corrections without a model, or choose `--tools KIT` or `--auto-tools` with `--output NEW_DIRECTORY` to adapt a model (default `prons_pitch`) on Linux x86_64 (including WSL2) or aarch64. `--user-dictionary FILE` adds an independent UTF-8 TSV/CSV pronunciation dictionary. Duplicate or conflicting entries and accent-bearing training dictionary rows are rejected. See [training options, outputs and exit codes](TRAINING.md). |
| `pymecari doctor [-m MODEL ...]` | Check the native ABI and model files offline. [Read the result](#model-cache-management). |
| `pymecari info` | Print JSON with the package, Python and native library versions, the ABI minor version, usable CPUs (and, under `cpu`, what they are made of: see [CPU budget](#cpu-budget)), the cache location and which models (auxiliary ones included) are cached. |

Analysis options for `analyze`, `diagnostics`, `corpus` and `preprocess` include `-m/--model` (default `prons_pitch`), `--model-path`, `--offline`, `-t/--threads` (default: usable CPUs, at most 32),
`--user-dict FILE` (a [user dictionary](#forced-readings-and-user-dictionaries) in TSV or CSV,
or a `.context.json` file with literal context rules). Texts with a match are analyzed again with
`analyze_with`, the others take the normal batch path. For `preprocess`, the dictionary's SHA-256
is part of the checkpoint settings.

`preprocess` options:

| Option | Meaning |
|---|---|
| `--input-file PATH\|GLOB` | Append files after the primary input. Requires `--workers`. Repeat in order and quote globs to sort matches within each argument. Duplicate files and stdin are rejected. |
| `--whitespace-model-path FILE`, `--pron-aligner-model-path FILE`, `--use-pron-aligner` | Tenji model paths and optional alignment. Also available on `pymecari tenji`. |
| `--max-decompressed-bytes N` | Native Tenji model decompression limit, also on `pymecari tenji`. Zero selects the library default. This does not limit compressed input records. |
| `--format auto\|txt\|jsonl\|csv\|tsv\|parquet\|arrow` | Input format; `auto` uses the extension (`.jsonl`, `.ndjson`, `.csv`, `.tsv`, `.parquet`, `.pq`, `.arrow`, `.feather`, `.ipc`, `.arrows`; `in.jsonl.gz` is JSONL; anything else is text). |
| `--output-format jsonl\|csv\|tsv\|parquet\|arrow` | Output format; defaults to the output file's extension (`.jsonl`, `.ndjson`, `.csv`, `.tsv`, `.parquet`, `.pq`, `.arrow`, `.feather`, `.ipc`), else to the input format for CSV / TSV / Parquet / Arrow input, else JSONL. Compressed output names (`.gz`, `.zst`, ...) are refused. |
| `--compression auto\|none\|gzip\|zstd\|xz` | Compression of text input (TXT / JSONL / CSV / TSV). `auto` (default) detects gzip, XZ (64 MiB decoder memory limit) and zstd from the first bytes. zstd uses `compression.zstd` (Python 3.14+) or the `zstandard` package (`pip install "pymecari[zstd]"`). |
| `--row-group-size N` | Rows per Parquet row group / Arrow record batch of a Parquet / Arrow output (default 10,000). |
| `--text-field NAME` | JSONL key or CSV / TSV / Parquet / Arrow column with the text (default `text`). JSONL to CSV/TSV writes only `text` and generated fields. Use JSONL output to keep arbitrary keys such as retry IDs. |
| `--fields LIST` | Comma-separated: `pron`, `moras`, `accent`, `phonemes`, `prosody` (pitch models), `normalized`, `tokens`, or the Tenji-only family `tenji_kana`, `tenji`, `tenji_kana_edits`, `tenji_edits`, `tenji_hiragana`, `tenji_hiragana_edits`. Default `pron`. `pron` alone uses the light `reading_batch` path. (`analyze` takes the normal names, or `full` for the whole `to_dict()`; its default is `full`.) |
| `--prosody-style piper-plus\|espnet` | Style of the `prosody` field (`to_prosody_symbols(style=...)`). Default `piper-plus`. `analyze` always uses `piper-plus`. |
| `--checkpoint-every N` | Every N records, fsync the output and write `<output>.ckpt.json` (records done, output bytes, and the run's settings: see below). Default 10,000. |
| `--resume` | Continue from the checkpoint. Refused (status 2, listing what differs) if anything the output depends on changed: the input file (path, size, mtime, SHA-256), the model (its SHA-256: a newer model release or another file at the same `--model-path` is refused), the pymecari version, the native library build, the user dictionary (SHA-256) or an output option. Output written after the checkpoint is truncated. |
| `--overwrite` / `--keep-checkpoint` | Replace an existing output (and discard its old checkpoint) / keep the checkpoint when done. |
| `--no-meta` | Do not write `<output>.meta.json` when the run completes (record count, error count and the same settings as the checkpoint). |
| `--retry-errors` | Process only rows with non-empty string errors from a prior run. Requires structured input, `--replace-fields` and `--on-error record`. Use the original field selection, keep a stable ID and write a separate file. Merge replacements by ID. Missing, empty or null errors are successes. Skipped input cannot be recovered from output. |
| `--on-error fail\|skip\|record` | A text that cannot be analyzed stops the run (default), is dropped, or is written with an `error` field. |
| `--on-input-error fail\|skip` | A malformed input record stops the run with status 2 (default), or is dropped, reported on stderr (the first 10) and counted (`input_errors` in the checkpoint and metadata). See the table below. |
| `--replace-fields` | Allow input keys / columns named like an output field (`pron`, `moras`, `accent_phrases`, `phonemes`, `prosody`, `normalized_text`, `tokens`, the Tenji fields, and `error` with `--on-error record`) and replace them. Without it such inputs are refused (status 2), so a generated value never silently replaces an original one. |
| `--limit N`, `--progress SEC`, `--batch-size N` | Stop after N input records in total (resumed runs included); report progress to stderr every SEC seconds; texts per native batch (default 1024). |
| `--cache FILE` | SQLite cache of processed texts. A text seen before with the same model, fields, options, user dictionary and pymecari / native versions is not analyzed again. Analysis errors are not cached; the output is byte-identical to a run without the cache. Several processes may share the file. See [DATASET_PREPROCESSING.md](DATASET_PREPROCESSING.md). |
| `--workers N\|auto` | Split input into shards processed by N workers and merge in order, byte-identical to a single-process run. `auto` uses CPU and available memory budgets. `-t/--threads` is per worker. TXT / JSONL / CSV / TSV (compressed inputs are staged to a bounded temporary file), Parquet and Arrow IPC files are supported; seekless Arrow streams are staged. See [Worker processes](#worker-processes-preprocess---workers). |
| `--memory-limit 2GiB` | Advisory total worker/batch budget, not an OS limit. See [Memory budget](#memory-budget). |
| `--max-text-chars N` | Optional positive limit on decoded text, counted with Python `len` (Unicode code points). Exceeding it always stops with an input error before cache lookup/inference, regardless of skip/record policies. Default unlimited. Does not bound parsing, Arrow buffers or other columns. Resume requires the same limit; change it only when starting a new run. |
| `--shards N` | With `--workers`: requested number of shards (default: workers for text; up to four times workers for Parquet / Arrow, limited by input boundaries). More shards than workers balance uneven shards and make each resumable unit smaller. |

- Output order equals input order; an empty text line is still one record.
- Ctrl+C (SIGINT) or SIGTERM (e.g. a batch scheduler's time limit) stops the run after the record being
  written, writes a checkpoint and exits with status 130 / 143; run again with `--resume`. A second signal
  stops at once (the checkpoint is still consistent). A SIGKILL leaves the last checkpoint, which
  `--resume` also uses: output written after it is truncated.
- A write error (a full disk, a lost mount, no permission) stops the run with status 1 and a message; the
  last checkpoint stays valid, so `--resume` continues after the problem is fixed. Files, threads, the
  model and the cache database are released on every exit path.
- The run refuses (status 2, before writing anything) an output, checkpoint, metadata file or `--cache`
  that is the same file as the input, `--user-dict`, `--model-path` or another of them, symbolic and
  hard links included. `--overwrite` therefore never overwrites the input.
- Each regular input is read in full for SHA-256 at startup (including resume) and
  checked again before successful file output. Workers share the parent's identity.
  Keep sources immutable throughout a run. A mismatch on resume refuses the run before
  output truncation. Restart from scratch for checkpoints without a digest.
  Parallel staging uses space under the output's `.parts` directory. The next run
  reclaims abandoned staging files there while holding the output lock.
- At every checkpoint the input's size and modification time are compared with those at the start; a
  change stops the run with status 1 (the output may mix old and new contents; start over).
- Exit status: 0 success, 1 analysis, model or I/O error (or the input changed), 2 usage or input
  error, 130 / 143 interrupted.

What counts as an analysis error and as a malformed input record:

| Input | Problem | Handled by |
|---|---|---|
| any | the analyzer fails on the text (e.g. invalid UTF-8 bytes, which become lone surrogates) | `--on-error` |
| JSONL | a line that is not valid JSON, not an object, or whose text field is missing, `null` or not a string | `--on-input-error` |
| CSV / TSV | a row without the text column, or with more columns than the header | `--on-input-error` |
| CSV / TSV | broken quoting, or a field longer than `csv.field_size_limit()` (131,072 characters): the following rows cannot be trusted | always stops (status 2) |
| CSV / TSV | the text column missing from, or repeated in, the header; repeated column names with JSONL output | always stops (status 2) |
| Parquet / Arrow | a `null` text | `--on-input-error` |
| Parquet / Arrow | no text column, a text column that is not a string type, duplicate column names | always stops (status 2) |
| JSONL with Parquet / Arrow output | a key that is not in the schema inferred from the first 1,000 records, or a top-level value of another type | `--on-input-error` |
| JSONL with Parquet / Arrow output | a nested value that does not fit the inferred type, or a key with values of different types within the first 1,000 records | always stops (status 2) |

Blank lines are not records in JSONL and in CSV / TSV with several columns; in text input, and in a
one-column CSV / TSV, a blank line is an empty text. Invalid UTF-8 inside a JSONL string is kept: the
original bytes are written back to the output.

Checkpoints and the metadata file (checkpoint format 2, pymecari 0.3.0 and later): the `settings` object
records the input (`path`, `size`, `mtime_ns`, `sha256`, `format`, `compression`, `text_field`), the output (`format`,
`fields`, `prosody_style`, `on_error`, and `row_group_size` for Parquet / Arrow), the model (`name`, `file` for `--model-path`, `release`, `sha256`), the user
dictionary's `user_dict_sha256`, the `pymecari` version and the `native` library (`build`: the
`build_info()` JSON with its version and upstream commit; `abi_minor_version`). `--resume` compares it with
the current run and refuses any difference; `--threads`, `--batch-size`, `--checkpoint-every`,
`--progress` and `--cache` do not change the output and may differ.

- Checkpoints of pymecari 0.2.x (format 1) are refused: they do not record the model checksum or the
  library versions, so a resumed run could mix outputs of two versions. Finish such a run with the
  pymecari version that started it, or delete the checkpoint and the output and start over. A damaged
  checkpoint is also refused (status 2).
- `--limit` counts input records from the start of the output. A run that stopped at its limit can be
  continued with a larger `--limit` (or none) and `--resume` if the checkpoint was kept
  (`--keep-checkpoint`); a smaller limit than the records already processed is refused.
- A run without `--resume` deletes the old checkpoint and metadata file of the same output first.

### Parquet and Arrow IPC

Parquet and Arrow IPC files (the `.arrow` / `.feather` file format; Arrow IPC streams, `.arrows`, as input
too) need pyarrow: `pip install "pymecari[parquet]"` (`[arrow]` is the same). It is imported only when
one of these formats is used; without it the run stops with status 2 and the install command. Parquet
input must be a file (its footer is read first); Parquet / Arrow output must be a file, not stdout.

- Input is read record batch by record batch (Parquet: row group by row group), never as a whole file.
  Every input column is written back in order with its type, nulls, nested values and field / schema
  metadata. The text column must have a string type (`string`, `large_string`, `string_view`, or a
  dictionary of one); a `null` text is a malformed record (`--on-input-error`). Columns named like an
  output field follow `--replace-fields`, as for CSV (replaced columns are dropped; generated columns
  come last).
- Generated columns: `pron`, `normalized_text`, `error`: `string`; `moras`, `phonemes`, `prosody`:
  `list<string>`; `accent_phrases`: `list<struct<pron: string, accent_type: int32, mora_count: int32>>`
  (`accent_type` may be null; `0` is heiban); `tokens`: `list<struct<...>>` with the fields of
  `Token.to_dict()` in that order (offsets `int32`), its `pron_parts` a
  `list<struct<pron: string, moras: list<string>, is_special: bool, is_foreign_script: bool,
  has_accent: bool, phrase_start: bool, accent_type: int32>>`. With `--on-error record`, a text that
  cannot be analyzed has nulls in the generated columns and its message in `error`.
- TXT input becomes a `text` column, CSV / TSV columns become strings (a missing cell is null). For JSONL
  input the columns and their types are inferred from the first 1,000 records (keys in order of first
  appearance; integers and floats mixed become `double`; a key that is `null` in all of them becomes
  `string`). Later records with another key or a top-level value of another type are malformed records
  (`--on-input-error`). Invalid UTF-8 in text input becomes U+FFFD (Arrow strings are UTF-8).
- Parquet / Arrow values written to JSONL / CSV: dates and times as ISO 8601 strings, decimals as
  strings, binary as base64.
- Arrow IPC output decodes dictionary-encoded columns to their value type (the IPC file format allows
  one dictionary per column); Parquet output keeps them.
- Resuming: the output is staged in `<output>.parts/` as Arrow IPC stream files, one per checkpoint
  (written as `*.tmp`, fsync'ed, renamed). The checkpoint lists them (`parts`, with their rows and bytes)
  with `output_rows` and, for Parquet / Arrow input, `input_rows`. `--resume` removes parts written after
  the checkpoint and continues; it does not read the output again, and it starts reading Parquet input at
  `input_rows`, skipping the row groups before it from the footer metadata. When the run completes, the
  parts are assembled into `<output>` (through `<output>.tmp`) in row groups of exactly `--row-group-size`
  rows, so the file is byte-identical to the one of an uninterrupted run; then the parts and the checkpoint
  are deleted (`--keep-checkpoint` keeps both, so a larger `--limit` can continue later; this takes about
  the output's size again). A completed run whose assembly was interrupted is assembled by `--resume`.
  `row_group_size` and the pyarrow version are part of the checkpoint settings.
- Compressed text input is read through gzip / zstd / XZ; `--resume` decompresses and counts it again up to
  the checkpoint (no byte offset into a compressed stream is used).

Examples and throughput: [DATASET_PREPROCESSING.md](DATASET_PREPROCESSING.md) (Japanese).

### Worker processes (`preprocess --workers`)

`pymecari preprocess INPUT -o OUTPUT --workers N` splits one input file into shards (contiguous
ranges of records), runs each shard in a worker process with the single-process code above, and
merges the parts. Output bytes match a single-process run with the same input, output options and PyArrow
version. Metadata is not byte-identical: it includes execution-specific counts such as
cache hits and a `parallel` object with the shards, workers, threads and memory plan.

- **Shards.** TXT and JSONL are split by byte offsets: for each target offset `k * size / N`, the file
  is read from there to the next newline, so a shard always starts at a line start (no pass over the
  whole file). CSV / TSV fields may contain quoted newlines, so their boundaries are found by parsing
  the file once from the start with the same `csv` settings as `preprocess` (up to the last
  boundary); every worker reads the header and then its own byte range. A shard is never empty, so a
  small file gets fewer shards. Line numbers in a worker's messages count from the start of its shard.
- **Columnar input.** Parquet shards end at Row Group boundaries;
  Arrow IPC file shards end at RecordBatch boundaries. The manifest uses `range_unit: "rows"`
  and `input_rows`; each part checkpoint stores the absolute input row and the row range.
  The default is up to four shards per worker, limited by available boundaries. `--shards N`
  requests at most N shards. Work is dispatched as workers finish, with at most the selected worker count active.
  Columns, nulls, nested values and metadata follow the existing Arrow path. Row Group boundaries
  use Parquet footer metadata; finding IPC boundaries reads batches one at a time, and an IPC
  worker currently reads earlier batches to find its starting row. IPC streams stay single-process.
  Columnar workers disable PyArrow's internal read threads to avoid a second pool per worker.
  New manifests retain the requested `--shards` value, so the same command resumes even
  if the input supplied fewer boundaries. For older manifests, omit `--shards` when resuming.
- **Workers** are started with the `spawn` method (Linux, macOS and Windows alike). The parent fetches
  the model and its uncompressed `.bin` once; each worker memory-maps it, so the model's pages are
  shared (with `PYMECARI_MMAP=0` every worker decompresses its own copy). Messages of a worker are
  prefixed with `shard K/N`.
- **Files.** `<output>.parts/` holds `manifest.json` (format `_parallel.PARTS_VERSION` = 1: the
  run's settings, every shard's byte or row range, status, counts and error, written atomically by the
  parent only), one part file per shard with its own checkpoint (format 2, whose settings add
  `input.shard`: the shard's index and byte or row range, so a part is never resumed against another range),
  and lock files. For text output, completed parts are concatenated in order into the output
  (through a temporary file, then renamed: the disk needs room for the parts and the output at the
  end), `<output>.meta.json` is written, and `<output>.parts/` is deleted unless `--keep-checkpoint`.
  For Parquet / Arrow output workers instead retain committed Arrow streams under
  `part-NNNNN.<fmt>.parts/`; they do not write a duplicate assembled file. The parent passes these
  streams in shard order through the single-process Arrow assembler. Output row groups depend only
  on `--row-group-size`, so the same rows/options/PyArrow version give the same bytes, including
  after resuming. Memory holds an output row group plus bounded input batches; it does not hold all
  output rows. Part names, sizes, row counts and schemas are checked; errors keep resumable parts.
- **Resume.** `--resume` reads the manifest, refuses any difference of the settings (as for a
  checkpoint), and runs only the shards that are not complete (each continues from its own
  checkpoint). `--workers` and `--threads` may change; the shards cannot. A damaged manifest or part
  checkpoint is refused (status 2); `--overwrite` starts over. A run started without `--workers`
  is resumed without it, and the other way round.
- **No duplicate work.** The parent holds an OS lock on `<output>.parts/lock` (a second run on the
  same output is refused) and every worker one on its part. OS locks are released when a process
  dies, so a killed run never leaves a stale lock.
  Symlink/junction staging roots are refused; shard staging directories are checked too.
- **Signals and failures.** SIGINT / SIGTERM to the parent are passed to the workers, which stop at a
  record boundary and write a checkpoint; the parent exits with 130 / 143. A second signal stops them
  at once (their checkpoints stay consistent). If the parent dies, its workers notice and stop the
  same way. A worker that fails (analysis error with `--on-error fail`, malformed input, a crash or a
  kill) stops the run: the other workers stop at a checkpoint, the manifest records the error, the
  parent exits with the worker's status (2 for usage / input errors, else 1), and `--resume` continues
  after the problem is fixed.
- **Progress.** With `--progress SEC` the parent prints the records of all workers, records/s, the
  fraction of the input read, an ETA (from bytes read per second in this run) and the shards done.
- Not combined with (status 2, with the reason): stdin input, stdout output, `--limit`, and text
  input with Parquet / Arrow output (the parent freezes one shared schema inference pass before
  workers start). Named compressed inputs, Arrow IPC streams, multiple input files and sorted globs
  are staged to a bounded replayable file before shards are assigned; this consumes temporary disk
  space approximately equal to the decompressed input. All input files in one run must have the
  same format and compression. Parquet / Arrow file input can produce Parquet, Arrow, JSONL, CSV or
  TSV. `--cache` may be shared by the workers.
- On Linux and macOS each worker is in its own process group, so Ctrl+C reaches the parent only. If a
  script calls `pymecari.cli.main()` with `--workers`, the usual `spawn` rule applies: guard the
  script's entry point with `if __name__ == "__main__":`.

For multi-file analysis failures the diagnostic identifies the one-based input
ordinal in the run metadata. Positions are local one-based rows for columnar
input or record end offsets in the decompressed text, counting any inserted
final line terminator. They cannot be used to seek into a compressed file.

### Corpus conversion (0.5)

```bash
pymecari corpus sentences.txt --output-format mcorpus -o sentences.mcorpus
pymecari corpus sentences.mcorpus --apply-markup-constraints --output-format ltsv -o tokens.ltsv
```

Each mcorpus line represents one sentence. Empty lines are skipped.
Detection uses the input suffix. Supply `--input-format corpus` for mcorpus or
`ltsv` for LTSV on stdin. LTSV blocks end at a blank line or `eos:true` record
or EOF. The limit applies to the whole sentence including internal LF characters.
LTSV input requires ABI v1 minor 9 or later and LTSV or mcorpus output.
Use `--no-normalize-input` or
`--no-predict-accents` to disable the respective default. Markup flags require
corpus mode. As in the official CLI, ignoring markup pitch normalizes
constrained tokens even with `--no-normalize-input`. LTSV and mcorpus output
use ordinary normalization for all models, including Tenji. The default sentence limit is 1,048,576 characters. Use
`--max-text-chars` to adjust it or `--on-error skip` to skip failed records.
The output path must be new. A file is published only after conversion finishes.
On POSIX this requires a filesystem supporting hard links. Standard output
is streamed, so earlier lines remain visible after an error.
See [supported options](audit/corpus-api.md) for differences from the upstream tool.

### Memory budget

`preprocess --memory-limit 2GiB` supplies an **advisory total run budget**, not an
OS-enforced RSS/PSS limit. Binary `KiB`, `MiB`, `GiB`, `TiB` and whole bytes are
accepted. `--workers auto` also considers currently available memory when it can
be detected. The planner reserves headroom, caps automatic worker counts and
batch size, and reports the selected settings and their estimated memory.
Explicit worker counts are retained; an estimate that cannot fit is a usage error
before output creation. Reducing the automatic worker count redistributes the CPU
thread budget. With no explicit budget and no `auto`, existing defaults are unchanged.

`pymecari info` adds `memory` with available physical memory, the smallest cgroup
limit and headroom, the smaller available value, and `advisory_only: true`. Linux
checks `MemAvailable` and nested cgroup v2 `memory.max`/`memory.current` or v1
`memory.limit_in_bytes`/`memory.usage_in_bytes`, including parent/sibling usage.
Windows uses `GlobalMemoryStatusEx`; macOS uses `vm_stat` (candidate verification
is tracked separately). If detection fails, `auto` keeps its CPU-only plan;
an explicit budget still works. Swap is not counted as available physical memory.
If a finite cgroup limit is readable but current usage is not, the limit is used
as an upper planning cap; this fallback is not measured free headroom.

The estimates allow for interpreter/buffers, the selected output fields, cache
lookup chunks and output row groups. A model intended for mmap is counted once;
with `PYMECARI_MMAP=0` it is estimated per worker. They are planning allowances,
not measured peaks. A failed mmap fallback, native allocations, unusually long
texts, large nested columns, other processes and writer buffering can exceed them.
This does not dynamically monitor RSS, enforce an OS limit, resize Arrow row
groups, cap the SQLite database or bound whole-record size. The separate `--max-text-chars`
guard rejects oversized decoded analysis text before inference, not before parsing. For strict isolation,
use an OS/container limit with appropriate margin and retain checkpoints.

The execution plan is recorded in output metadata (`memory_plan`, or
`parallel.memory_plan`). It does not affect output settings: budgets, workers and
batch sizes can change when resuming, with identical output bytes.

### CPU budget

The usable CPUs (`pymecari.analyzer.usable_cpu_count()`, `usable_cpus` / `cpu.usable` in
`pymecari info`) are `PYMECARI_NUM_THREADS` if set, else the CPU affinity mask
(`os.process_cpu_count()` / `sched_getaffinity`: Slurm, taskset, cpusets), capped by the CPU quota of
the process's cgroup rounded up: cgroup v2 `cpu.max` or cgroup v1 `cpu.cfs_quota_us` /
`cpu.cfs_period_us`, the smallest along the cgroup's path (`docker --cpus`, Kubernetes limits,
systemd `CPUQuota`). `pymecari info` shows the parts under `cpu`: `os_cpu_count`, `affinity`,
`cgroup_quota` (in CPUs, `null` if unlimited), `PYMECARI_NUM_THREADS`, `usable`, `default_threads`
(`num_threads=None`, at most 32) and `preprocess_workers_auto`.

`preprocess --workers auto` starts with `max(1, usable // 6)` workers (or `usable // --threads`) and splits the
usable CPUs evenly between them (at most 32 threads each). The memory planner can then
reduce workers/batch size and redistribute threads; `cpu.preprocess_workers_auto` is the
CPU-only suggestion, not the final plan. Six threads per worker comes from one
measurement (24 logical CPUs, where 4 workers x 6 threads was the fastest split for full results;
[DATASET_PREPROCESSING.md](DATASET_PREPROCESSING.md) section 4); other machines are not measured.
<!-- TODO(verify): the auto split on machines other than the 24-CPU WSL2 host. -->
When workers x threads exceeds the usable CPUs, `preprocess` prints a warning (oversubscription) and
runs anyway. The Python API's defaults are unchanged.

## Model loading

With a native library of C ABI v1 minor 2 or later (`mecari_engine_create_ex`, pymecari 0.2.0 or
later), `Analyzer` loads a model by name like this:

1. `pymecari.models.ensure_model_bin()` verifies the raw `mecari_<name>.bin` supplied by the
   current release. For a legacy `.bin.xz`, it creates a verified raw `.bin` atomically when
   possible.
2. The `.bin` is memory-mapped (copy-on-write, never written), its SHA256 is checked against the
   pinned `ModelSpec.bin_sha256` on every load, and the native engine uses the mapped bytes in
   place (`MECARI_CREATE_NO_COPY`) after the usual FlatBuffers Verifier checks.
3. If any step is not possible (read-only cache, hash mismatch, old library, `PYMECARI_MMAP=0`),
   it falls back to the copy-based path. Legacy `.bin.xz` input is bounded before native loading.

The analysis output is the same either way. What changes is load time and memory: no XZ
decompression, and processes that load the same model share one copy of it in the page cache.
`model_info.path` names the file that was loaded (the `.bin` or the `.bin.xz`); `model_info.sha256`
is the digest of the loaded verified artifact. How it works:
[ARCHITECTURE.md](ARCHITECTURE.md#6-model-loading); measurements: [BENCHMARKS.md](BENCHMARKS.md#モデルの読み込みとメモリ) (Japanese).

A raw `.bin` given with `model_path=` is memory-mapped too (with no SHA256 check, like any
`model_path` file).
Do not modify a model file in place while an `Analyzer` uses it: replace it with a new file
(rename) instead. The cache does this.

### Model cache management

Run `python -m pymecari doctor` before going offline. It checks `prons_pitch` by default.
Use `pymecari doctor -m readings_pitch -m prons_pitch` to check both. The JSON includes
Python, OS, architecture, loaded ABI, model status and fixes. Exit 1 means a required check
failed. Optional packages and training platform eligibility are informational. This command
does not download, repair or run inference. Check the reported paths before sharing logs.

`cache inspect NAME` exits 1 for a missing or invalid model. Without names, missing
models are listed and only invalid files fail inspection. The JSON remains on stdout.
Runtime CLI errors include a suggested next step on stderr.

`pymecari info` includes training platform eligibility. `cache inspect` checks
installed model sizes and hashes. `cache export prons_pitch --directory DIR`
builds an offline cache tree. Copy it to the destination and use `cache import
prons_pitch --directory DIR`, or point `PYMECARI_CACHE_DIR` there.
These operations validate model bytes and leave differing existing files in
place. `cache remove prons_pitch` previews selective removal. Add `--apply`
only after closing users of the cache.

For example, after downloading `prons_pitch` on the source machine, run
`pymecari cache export prons_pitch --directory transfer`. Copy `transfer`
to the destination, then run the following commands there.

```bash
pymecari cache import prons_pitch --directory transfer
pymecari cache inspect prons_pitch
pymecari analyze '今日の天気' --model prons_pitch --fields pron --offline
```

The model cache, the `preprocess --cache` SQLite results and the
[training kit](TRAINING.md) are separate. Export each model you need.

The native analyzer can keep short word keys in memory across calls, even
with the result cache off. These contain surface text, character categories
and readings. The table belongs to the analyzer and is released when the
engine is destroyed. See [Architecture](ARCHITECTURE.md) for the limits.

## Environment variables

| Variable | Effect |
|---|---|
| `PYMECARI_TRAINING_KIT_CACHE_DIR` | Override the directory for the verified Linux training archive and extracted kit. |
| `PYMECARI_TRAINING_KIT_URL` | Explicit trusted HTTPS mirror for the pinned archive and adjacent checksum. |
| `PYMECARI_TRAINING_KIT_RELEASE` | Fixed release tag for the archive URL. The pinned size and hash still apply. |
| `PYMECARI_CACHE_DIR` | Cache root (takes precedence over `$XDG_CACHE_HOME/pymecari`, then `%LOCALAPPDATA%\pymecari\Cache` on Windows or `~/.cache/pymecari` elsewhere). `XDG_CACHE_HOME` is used only if it is an absolute path. |
| `PYMECARI_OFFLINE` | `1` / `true` / `yes` / `on` disables downloads; a missing model raises `ModelNotFoundError`. |
| `PYMECARI_MODEL_BASE_URL` | Download models from this base URL instead of the official GitHub release (`<base>/<filename>`). `http`, `https` and `file` URLs are allowed. The pinned SHA256 is still verified, so a mirror must serve identical files. |
| `PYMECARI_NUM_THREADS` | Default thread count for `num_threads=None` (a positive integer); also the CPU budget of `preprocess --workers auto`. |
| `PYMECARI_MMAP` | `0` / `false` / `no` / `off` turns off memory-mapped model loading (see [Model loading](#model-loading)). |
| `PYMECARI_NATIVE_LIB` | Path of the native library to load instead of the one in the package (for development and custom builds). |

## Thread safety

- The native engine is immutable after creation, so `analyze()` on one `Analyzer` is safe from
  many threads at once.
- ctypes releases the GIL during native calls, so threads analyze in parallel.
  `analyze_batch` / `analyze_iter` run each batch on native threads inside one call.
- `close()` does not interrupt work: it lets in-flight calls finish, then frees the engine.
- Creating shared analyzers and downloading models are thread-safe. Downloads also take an
  inter-process file lock, so several processes can share one cache.
- `pymecari.reading()` / `pronunciation()` / `accent()` / `g2p()` / `analyze()` use shared analyzers;
  if another thread calls `close_shared_analyzers()` while one of them starts, it retries with a new
  shared analyzer.
- Free-threaded CPython 3.13t / 3.14t / 3.15t: ✅ the install test (with the threading tests)
  passes and the GIL stays disabled. The package metadata still says `Free Threading :: 2 - Beta`.
  See [PLATFORMS.md](PLATFORMS.md#python-versions).
- Without the GIL, `analyze_batch()` / `accent_batch()` / `g2p_batch()` with `num_threads > 1` run
  `analyze()` on Python threads, so the results are also built in parallel; with the GIL they use the
  native batch. Which to use (measured on one machine, see
  [BENCHMARKS.md](BENCHMARKS.md#free-threaded-python313t314t315tの性能)): on 3.14t / 3.15t, Python threads
  calling `analyze()` on one shared `Analyzer` give the most results per second; with the GIL, result
  building stops scaling at about 8 threads, so split large jobs across processes. For readings only,
  `reading_batch()` is about as fast with or without the GIL.

## Low-level native layer (internal)

`pymecari._native` wraps the C ABI (`native/include/pymecari/mecari_capi.h`) with ctypes
(`NativeEngine`, `load_library()`, `abi_version()`, `build_info()`, ...). It is an
**internal** API: it may change without notice and is not covered by semantic versioning.
Use the public API above instead. See [ARCHITECTURE.md](ARCHITECTURE.md) for the design.

## See also

- [README](../README.md)
- [Models](MODELS.md)
- [Platforms](PLATFORMS.md)
- [Architecture](ARCHITECTURE.md)
- [Troubleshooting](TROUBLESHOOTING.md)
- [piper-plus integration](PIPER_PLUS.md)

## Speech features (0.6)

```python
from pymecari import analyze
from pymecari.tts import speech_features

features = speech_features(analyze("東京へ、行く。"))
assert len(features.phones) == len(features.high) == sum(features.word2ph)
print(features.counts_for_spans([(0, 3), (4, 6)]))
print(features.pause_before, features.mapping.accent_phrases)
```

`word2ph` counts speech phones for **Mecari tokens**, including zero for
silent tokens. `high` repeats each mora's predicted pitch across its phones.
An unknown value is `None`. Pause offsets are stored separately. No boundary
phones, devoicing or TTS-specific IDs are inserted. `counts_for_spans`
takes ordered, nonoverlapping Python character spans in the original text.
Splitting or omitting a spoken token raises `ValueError`. It never distributes
phones over subword tokens by guessing. Check the model's training inventory,
normalization, punctuation and padding policy before using these arrays.

For Style-Bert-VITS2, call
`pymecari.tts.style_bert_vits2_features(result, bert_spans)`. `bert_spans`
must be ordered half-open character spans in the original text. The helper
returns `phones`, integer `tones` (high=1, low=0), and `word2ph`. It rejects
unknown pitch and any span that splits a Mecari token, so BERT tokenization
must be supplied by the caller and is never guessed here.

`pymecari.to_ipa(value)` converts a phone sequence or an analysis result to a
broad IPA display form. A `cl` followed by an obstruent is combined with
the next phone (`cl k` becomes `kː`). Other closures are shown as `ʔ`.
The display is unsuitable for one-to-one phone alignment. Unknown phone symbols raise `ValueError`.

Use `pymecari.tts.check_inventory(symbols, vocabulary)` to list missing
phones or prosody markers in first-use order. Supply the destination
voice's mapped symbols, including punctuation. For g2pflow 0.5.1,
[convert a spoken span](../examples/g2pflow_readings.py) with your local
`JapaneseKanaConverter`. Silent spans and missing readings are rejected.

For a verified **full** braille reading use
`pymecari.tenji.japanese_to_tenji_with_reading(source, reading)`.
Its `conversion` maps the supplied kana to braille. Edits refer to the
kana, including its spacing. There is no inferred kanji alignment.

## Review pronunciations before applying changes

A review starts with a JSONL or Parquet file containing unique string IDs and
text. The commands below use the synthetic examples in the checkout. Use a
new destination each time. Review files and downloaded corrections contain the
original text, so keep them private.

```bash
pymecari readings generate base.context.json --groups context it products
pymecari readings generate draft.context.json --source benchmarks/data/quality_holdout.jsonl
pymecari readings inspect draft.context.json
pymecari readings diff base.context.json draft.context.json
pymecari readings scan benchmarks/data/quality_holdout.jsonl draft.context.json candidates.jsonl --compare readings_pitch
pymecari readings page review.html
```

Open `review.html` locally, choose `candidates.jsonl`, and check the highlighted
span. Edit the hiragana, the immediate left or right context, and the reason.
Changing an entry clears its approval. Search by text or reason, filter pending
rows or model disagreements, and sort by frequency or review reason. Bulk
decisions affect just the visible page. Use Undo for recent edits. Save a
`session.jsonl` file to resume later, or `approved.jsonl` for accepted rows.
Editing, deciding or undoing marks the session unsaved. Replacing it prompts for
confirmation. Browsers may also warn when leaving the page. Only requesting the
full session download clears the warning. Verify the file was saved before closing.
Only a page of cards is rendered, but the file and its records must fit in memory.
The pitch contour is an editorial preview. A blank nucleus is unknown and zero
is flat. Confirm mora counts with the Python validator before applying corrections.
If a correction covers the entire sentence, add the reading manually to a profile
instead. The correction workflow requires at least one context character.

```bash
pymecari readings apply benchmarks/data/quality_holdout.jsonl approved.jsonl draft.context.json edited.context.json
pymecari readings review benchmarks/data/quality_holdout.jsonl draft.context.json edited.context.json report.jsonl changed.jsonl
```

`apply` validates the source text, span and approval, and rejects shadowed
corrections. Verify the effects on other sentences in the report. For a conflicting
tie, edit the priority or narrow the context before reuse. Select the final
dictionary with `preprocess --user-dict edited.context.json`.

In Python, `pymecari.profiles.profile(texts, groups=...)` returns an editable
`ContextDictionary`. Select any of `context`, `numbers`, `kana_numbers`, `it`,
`products` and `names`. The default selects the standard groups and does not
enable `kana_numbers`. That opt-in group generates a literal, source-scoped
correction for the particle `は` before kana-written numbers, which addresses a
known model-revision regression without changing ordinary inference. The
numeric group generates rules for
observed expressions including dates, times, decimal measurements, yen and
counters. It preserves decimal digits, so 3.5ドル is read さんてんごどる.
`numeric_reading(surface)` handles one expression and returns `None` outside
its supported range. Date versus duration, proper names and product codes can
depend on context. Inspect the generated rules and remove unsuitable ones.
For example, the sample name 日本橋 uses the Tokyo reading.
Additional opt-in groups are `people`, `stations`, `companies`, `symbols` and
`versions`. Supply sample texts for numeric and dotted version rules. The
numbers group includes signed temperatures, ranges with 〜, duration units,
era years and data rates. Complete dates in Showa, Heisei and Reiwa check
the [era transitions](https://houseikyoku.sangiin.go.jp/column/column104.htm)
and leap years. It cannot disambiguate all counters or calendar contexts.
Bounded rules skip identifier fragments joined by hyphens, dots, @ or slashes
and numeric fragments next to signs and date components.

```bash
pymecari analyze '3本です' --profile numbers --explain --fields pron
pymecari readings import terms.csv terms.context.json --normalize
pymecari readings merge merged.context.json draft.context.json terms.context.json
pymecari readings inspect merged.context.json --source samples.jsonl --against draft.context.json --strict
```

CSV and TSV need a header with `surface` and `pron`. Optional columns are
`left`, `right`, `priority`, `accent_type` and `boundary` (true or false).
Use `--open-jtalk` for a headerless Open JTalk CSV. Context JSON preserves
its normalization setting. Merge requires identical normalization. Later
files win for equal spans, preserving relative priorities within a file.
Inspect unused rules against a sample and keep old files to roll back.
Read back `hits` in rule order, with exact duplicates collapsed.
`--against` compares rules and normalization. Add `--source` with unique string IDs
and text for `impact`. It lists IDs whose resolved spans differ (`reprocess`),
are ambiguous (`conflict`), or only have different rule evidence (`evidence_only`).
This preview does not run inference. `--strict` exits 1 for duplicate, conflicting
or shadowed rules or unresolved matches. Unused rules alone are informational.

`analyze --config FILE` accepts a JSON object with `model`, `fields` (comma
separated), `user_dict`, `profile` (list of group names), `threads`, `offline`,
`explain`, `progress` and `table`. File keys override command line values
except that `offline: false` cannot disable `--offline` or `PYMECARI_OFFLINE=1`.
Choose a dictionary or repeated `--profile` options. `--progress` writes counts
and time to stderr. `--table` writes tab-separated JSON values without headers.
For a long stream compile a single dictionary with `readings generate`.
In Python, `Analyzer.analyze_iter_with(texts, dictionary=rules, batch_size=256)`
deduplicates within each batch. Keep the dictionary unchanged during iteration.
With a local training registry, `readings register DIR NAME FOLDER --description NOTE`
pins the training report digest. `readings history DIR` verifies each file and
summarizes correct and annotated counts. Only compare reports on the same dev input.
Older entries without report digests are marked as untracked.

`tenji japanese-to-tenji` also accepts a dictionary or profile and `--explain`.
Use `--overrides edits.jsonl` for one array per input line. For example,
`[{"start":0,"end":1,"pron":"あいうえお"}]` replaces 愛. Empty arrays preserve
dictionary matches. Explicit overrides take precedence. Only aligned spans
without accents are supported. The result carries separate source-to-kana
and kana-to-braille edits. Check kana and word spacing before use.

`profiles.inspect_rules` reports duplicate, conflicting and shadowed literals
with the same normalized surface. `profiles.difference` lists rule changes.
`pymecari.review.scan` emits unapproved proposals from dictionary mismatches,
ambiguous terms and optional model disagreement. `None` for a pronunciation
means the span could not be aligned to complete spoken tokens. Comparison
between a reading model and a pronunciation model can include expected
spelling differences. Counts and disagreements are review aids, never model
probabilities.

### Optional speech frontends

`pymecari.tts.frontend(result, inventories)` takes a `prons_pitch` result
and a mapping of voice names to phone inventories. It returns unknown symbols
per voice, broad IPA, pauses, and untimed phrases with mora and nucleus information.
`speech.phones` excludes pauses. `phones` includes predicted interior pauses and
optional rule-based devoicing. `token_overlaps(result, spans)` lists overlapping
spoken token indices and flags partial tokens. Use `counts_for_spans` for exact
counts. These structures do not predict audio durations.


- `pymecari.compat.pyopenjtalk.g2p_batch` accepts `devoice`, `pause` (use
  `None` to omit pauses), `kana`, `join` and a validated
  `import_user_dictionary(csv_path).dictionary`.
- `pymecari.ipa.to_ipa(..., long_vowels=True, assimilate=True)` joins adjacent
  identical vowels and approximates the place of an unmarked nasal from its
  next consonant. Adjacent words can also be joined. These are display options.
- `TenjiConverter.japanese_to_tenji_with_overrides(text, overrides)` takes
  nonoverlapping `ReadingOverride` objects with hiragana and optional internal
  spaces. Use complete source edit spans without accent labels. The result's
  `source_edits` map original characters and bytes to the edited reading.
  `edits` maps that reading to braille. Review spacing around any changed word.
- `pymecari.compat.espnet.frontend(result, vocabulary, start=..., end=...)`
  checks phone coverage and returns parallel phones and pitch flags. Markers
  and missing pitch use `None`. Supply the symbols expected by your own model.
- `pymecari.compat.g2pflow.iter_spans(results, converter)` yields character
  spans for each sentence, including silent spans with empty `words`.
- `pymecari.compat.mecari_vv.run_pymecari_batch(sentences, token_type)`
  passes LTSV marks to the receiving token constructor. The adapters do
  not synthesize speech.

### Optional N-best candidates and ambiguity review (v0.7)

`Analyzer.analyze_nbest(text, k=5)` requests up to 64 candidates from the
native Mecari decoder. It returns `AnalysisCandidate` objects with `rank`,
`pron`, a raw (uncalibrated) decoder `score` when available, compact token
spans, and nested `analysis` data. The score is not a probability and must not
be used as calibrated confidence. The native response currently reports
`candidate_completeness: "unknown"`; Python therefore exposes
`candidate.complete is None` rather than claiming that the returned set is
complete. Malformed candidate mappings are rejected rather than silently
dropped. The regular `analyze()` path does not run this decoder.

With the `prons` model cached, run
`python examples/review_nbest.py "目下の人にも礼を尽くそう。"` from a source checkout.
The [manual review example](../examples/review_nbest.py) prints the original
pronunciation and, when available, one alternative from the first five paths.
It requires a single unambiguous context match and identical surrounding tokens.
Check the meaning before accepting a reading. No suggestion is applied or saved.

`Analyzer.analyze_nbest_batch()` and `analyze_nbest_iter()` preserve input
order and bound the Python-side batch. `Analyzer.analyze_ambiguity(text)`
groups differing, genuinely overlapping candidate token readings into
`AmbiguitySpan` objects using original Python character offsets (`start` and
`end`) and UTF-8 byte offsets when available. Different token coverage is not
turned into a fabricated whole-sentence span. If no candidate has usable token
spans, a whole-input disagreement is returned. Normalization status and the
original/nested token offsets remain available in each candidate's
`normalized_text` and `analysis`; unknown or unrepresented conditions are not
invented. The report's `calibrated` field is always `False` until an
independent labelled calibration set is available.

The equivalent opt-in CLI commands are `pymecari nbest TEXT -k 5` and
`pymecari ambiguity TEXT -k 5`. Both emit one JSON object per input line and
return an error when the loaded native library predates C ABI minor 12.
