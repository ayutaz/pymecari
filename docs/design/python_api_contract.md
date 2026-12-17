# Python API contract (internal, v0)

Shared by every module owner. Change only by agreement (update this file in the same change).

## Native layer: `pymecari._native`

```python
def load_library() -> ctypes.CDLL            # search order: $PYMECARI_NATIVE_LIB, pymecari/_lib/<platform name>
def abi_version() -> int
def build_info() -> dict
def normalize(text: str, *, for_braille: bool = False) -> str
def split_moras(pron: str) -> list[str]
def count_moras(pron: str) -> int
def is_special_pron(pron: str) -> bool

class NativeEngine:                           # owns one MecariEngine*
    def __init__(self, data: bytes, *, max_decompressed_bytes: int = 0) -> None
    def info(self) -> dict                    # mecari_engine_info_json
    def analyze(self, text: str) -> dict      # json.loads(mecari_engine_analyze_json), schema in mecari_capi.h
    def analyze_corpus(self, text: str, output_format: str = "mcorpus") -> str
    def close(self) -> None                   # idempotent; analyze after close -> PymecariError
```

ctypes releases the GIL during foreign calls, so `NativeEngine.analyze` runs in parallel from threads.
`close()` must not race with in-flight `analyze()` calls: NativeEngine keeps an in-flight counter + lock and
defers destruction until in-flight calls finish.

## Models: `pymecari.models`

```python
MODEL_RELEASE = "models-20261212"
MODELS: dict[str, ModelSpec]   # keys: "readings", "readings_pitch", "prons", "prons_pitch" (+ "tenji" optional)
# aliases accepted: "mecari_prons_pitch", "mecari_prons_pitch.bin.xz"
@dataclass(frozen=True) class ModelSpec: name, filename, sha256, size, url, pron_type ("readings"|"prons"|"tenji"), has_pitch_accent,
                                          bin_size: int | None = None, bin_sha256: str | None = None  # uncompressed .bin (pinned)
def cache_dir() -> Path                       # PYMECARI_CACHE_DIR > XDG_CACHE_HOME/pymecari > ~/.cache/pymecari ; Windows %LOCALAPPDATA%\pymecari\Cache
def model_path(name) -> Path                  # path where the model is (or would be) cached
def is_cached(name) -> bool
def download_model(name="prons_pitch", *, force=False, progress=False) -> Path
def ensure_model(name) -> Path                # cached -> verify -> path ; else download unless PYMECARI_OFFLINE=1
def verify_model(path, sha256) -> None        # raises ModelIntegrityError
def bin_path(name) -> Path                    # <cache>/models/<release>/mecari_<name>.bin
def ensure_model_bin(name, *, offline=None, progress=False) -> Path | None  # create the .bin once from the verified .xz; None = use the .xz
```

## Types: `pymecari.types` (frozen, slotted dataclasses; all have `to_dict()`)

```python
class PronPart:  pron: str; moras: tuple[str, ...]; is_special: bool; is_foreign_script: bool
                 has_accent: bool; phrase_start: bool; accent_type: int | None  # nucleus position WITHIN this part (1-based); 0 = no fall in this part; None when has_accent is False
class Token:     surface: str; normalized_surface: str; leading_whitespace: str
                 start: int; end: int                  # str (code point) offsets in the ORIGINAL text
                 byte_start: int; byte_end: int        # UTF-8 byte offsets in the original text
                 norm_start: int; norm_end: int; norm_byte_start: int; norm_byte_end: int  # in normalized_text
                 is_semiotic: bool; semiotic_type: str | None
                 pron_parts: tuple[PronPart, ...]
                 pron: str (property)                  # concatenation of non-special part prons
                 moras (property)
class AccentPhrase: text: str; pron: str; moras: tuple[str, ...]  # kana moras only
                 accent_type: int | None  # nucleus mora index within the phrase (1-based), 0 = heiban, None = unknown
                 mora_count: int (property)
                 start: int; end: int; token_indices: tuple[int, ...]
class ModelInfo: name: str; release: str; sha256: str | None; path: str | None; pron_type: str; has_pitch_accent: bool
class AnalysisResult: text: str; normalized_text: str; tokens: tuple[Token, ...]; trailing_whitespace: str
                 has_pitch_accent: bool; model: ModelInfo
                 pron (property): str   # reading for readings models, pronunciation for prons models
                 accent_phrases: tuple[AccentPhrase, ...]  # built at analysis time; () when the model has no pitch accent
                 moras (property)
                 to_dict() / to_json()
```

## Public API: `pymecari`

```python
reading(text) -> str          # model "readings"
pronunciation(text) -> str    # model "prons"
accent(text) -> list[AccentPhrase]   # model "prons_pitch"
g2p(text, *, kana=False) -> list[str]  # model "prons_pitch"; phonemes (pymecari.phonemes) or katakana moras
analyze(text, *, model="prons_pitch") -> AnalysisResult
class Analyzer:
    def __init__(self, model: str = "prons_pitch", *, model_path: str | os.PathLike | None = None,
                 offline: bool | None = None, max_decompressed_bytes: int = 0)
    analyze(text) -> AnalysisResult
    analyze_batch(texts, *, num_threads: int | None = None) -> list[AnalysisResult]
    reading / pronunciation / accent / g2p shortcuts; model_info; close(); __enter__/__exit__
download_model, model_path, cache_dir, normalize, split_moras, count_moras, __version__
```
Module-level functions reuse one lazily created, process-wide Analyzer per model (thread-safe creation).

## Phonemes: `pymecari.phonemes` (owned by the g2p/piper-plus work)

```python
def kana_to_phonemes(kana: str) -> list[str]                  # katakana/hiragana -> phoneme list (OpenJTalk-like inventory)
def to_phonemes(result: AnalysisResult) -> list[str]           # flat phonemes, pau between phrases where appropriate
def to_prosody_symbols(result: AnalysisResult) -> list[str]    # piper-plus style: ^ ... $ / ?, # phrase boundary, [ rise, ] fall
```

## Errors: `pymecari.errors`

`PymecariError` > `NativeLibraryError`, `ModelError` (> `ModelNotFoundError`, `ModelDownloadError`,
`ModelIntegrityError`, `ModelLoadError`), `AnalysisError`. Native status codes map to these + message.

## Notes fixed after implementation (2026-12-15)

- `pron` is **hiragana for all four models** (prons models write long vowels with `ー` and particles as わ/お).
  Special prons (`sil-*`, `*`, `∅`) are excluded from readings, moras and phrases. See `docs/design/accent_semantics.md`.
- Additions: `models.resolve_model`, `ensure_model(name, *, offline=None, progress=False)`,
  `download_model(..., offline=None)`, env `PYMECARI_MODEL_BASE_URL`, `get_shared_analyzer` / `close_shared_analyzers`,
  `PymecariError.status`, `NativeEngine.closed`. `ModelNotFoundError` also subclasses `FileNotFoundError`.
- `phonemes` functions accept keyword-only options (`extended`, `n_variants`, `devoice`, `style`).
- `AccentPhrase.accent_type` is also `None` when a non-special part with kana but `has_accent=False`
  (e.g. over upstream's accent limit) comes before the nucleus; a nucleus found only after it is not
  used. `phonemes.MoraProsody` follows the same rule: `accent_type: int | None` and
  `high: bool | None` (`None` = unknown; `a1` is then the heiban formula as a placeholder), and
  `to_prosody_symbols` emits no `[` / `]` for such phrases. See `docs/design/accent_semantics.md`.

## Additions for throughput (2026-12-17, ABI v1 minor 1)

Native (`pymecari._native`), available when `abi_minor_version() >= 1`; older libraries keep working
through the original JSON path:

```python
def abi_minor_version() -> int                 # 0 when the library predates it
def has_batch_api() -> bool
OUTPUT_JSON, OUTPUT_COMPACT_JSON, OUTPUT_PRON    # MECARI_OUTPUT_* (mecari_capi.h)
class NativeEngine:
    has_batch_api: bool                          # property
    def analyze_raw(self, text: str, output_format: int) -> bytes      # mecari_engine_analyze
    def analyze_many(self, texts, output_format: int, *, num_threads: int,
                     cancel: ctypes.c_int32 | None = None) -> tuple[list[int], list[bytes]]
        # mecari_engine_analyze_batch: (statuses, items) in input order; item = output or error message
```

Public (`pymecari.Analyzer`), same results as before on every path:

```python
analyze_iter(texts, *, num_threads=None, batch_size=None, output="result" | "pron",
             on_error="raise" | "return") -> Iterator[AnalysisResult | str | AnalysisError]
reading_batch(texts, *, num_threads=None) -> list[str]
pronunciation_batch(texts, *, num_threads=None) -> list[str]
accent_batch(texts, *, num_threads=None) -> list[list[AccentPhrase]]
g2p_batch(texts, *, kana=False, num_threads=None) -> list[list[str]]
pymecari.analyzer.usable_cpu_count() -> int  # PYMECARI_NUM_THREADS, affinity, cgroup v2 cpu.max
```

- With a minor >= 1 library, `analyze()` reads `MECARI_OUTPUT_COMPACT_JSON` (`_convert.build_result_compact`),
  `reading()` / `pronunciation()` read `MECARI_OUTPUT_PRON`, and `analyze_batch()` / `analyze_iter()` run
  `mecari_engine_analyze_batch` (native threads, the GIL released for a whole batch). A custom
  `split_moras` passed to `Analyzer._from_engine` keeps the original path.
- `analyze_iter()` keeps at most two batches in memory, raises (or yields, with `on_error="return"`)
  per-text errors, and cancels pending work when closed or interrupted.
- `num_threads=None` now follows `usable_cpu_count()` (still capped at 32); before it ignored cgroup quotas.

## Additions for forced readings (2026-12-17, ABI v1 minor 3)

Native (`pymecari._native`), available when `abi_minor_version() >= 3`:

```python
def has_markup_api() -> bool
class NativeEngine:
    def analyze_markup_raw(self, markup: str, output_format: int, *,
                           ignore_accent: bool = False) -> bytes   # mecari_engine_analyze_markup
    def analyze_markup_corpus(self, markup: str, output_format: str = "mcorpus", *,
                              ignore_accent: bool = False) -> str  # mecari_engine_analyze_markup_corpus
```

Public:

```python
pymecari.ReadingOverride(start: int, end: int, pron: str, accent_type: int | None = None)  # types
pymecari.UserDictionary(entries=())            # pymecari._markup; .add(), .load(path), .find(text)
Analyzer.analyze_with(text, overrides=(), *, dictionary=None) -> AnalysisResult
Analyzer.to_markup(text, overrides=(), *, dictionary=None) -> str
Analyzer.analyze_markup(markup, *, ignore_accent=False) -> AnalysisResult
```

- `analyze_with` annotates every token of `analyze(text)` (overrides with the given pron, the rest
  with their own prons) and runs the constrained analysis; offsets, surfaces and whitespace of the
  result refer to `text`, `normalized_text` equals `analyze(text).normalized_text`.
- Without overrides or dictionary matches it returns `analyze(text)`. Invalid spans, overlapping
  spans, a text with CR/LF and accent overrides that normalization would merge raise `ValueError`;
  an older native library raises `PymecariError`.
- `analyze_markup_corpus` is byte-identical to the official CLI with
  `--input_format=corpus --apply_markup_constraints` (`scripts/compare_markup_with_cli.py`).

## Additions for auxiliary models (2026-12-17, ABI v1 minor 4)

Native (`pymecari._native`), available when `abi_minor_version() >= 4`:

```python
def has_aux_api() -> bool
class NativeEngine:
    def foreign_to_kana(self, text: str) -> list[dict[str, Any]]   # [{"surface", "pron" | None}]
class NativePronAligner:                                          # mecari_pron_aligner_*
    def __init__(self, data: bytes | bytearray | memoryview) -> None
    def align(self, surface: str, pron: str, *, robust: bool = False) -> dict[str, Any]
    def to_pron(self, surface: str, reading: str, *, for_tenji: bool = False) -> str
    def close(self) -> None
```

Models: `pymecari.models.AUX_MODELS = {"pron_aligner": ModelSpec(...)}`; `ModelSpec.kind`
(`"analyzer"` for `MODELS`, `"pron_aligner"`). `resolve_model` and the cache functions accept aux
names; `Analyzer` raises `ValueError` for them before touching the cache.

Public:

```python
Analyzer.foreign_to_kana(text: str) -> list[tuple[str, str | None]]
pymecari.PronAligner(*, model_path=None, offline=None)            # pymecari.aligner
PronAligner.align(surface, pron, *, robust=False) -> PronAlignment
PronAligner.to_pron(surface, reading, *, for_tenji=False) -> str
pymecari.PronAlignment(surface, pron, pairs: tuple[tuple[str, str], ...], cost: int | None)  # types
```
