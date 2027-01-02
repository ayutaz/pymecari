# Python API contract (internal, v0)

### Pronunciation adaptation (0.6)

The [train command](../TRAINING.md) and `pymecari.training.train` share the
private `_training` driver. It consumes approved character spans in disjoint
JSONL, CSV, TSV (UTF-8) or Parquet inputs. Parquet requires PyArrow. Validation never invokes the tools. A successful fit writes
a `pymecari-training-v1` report and publishes the fixed8 candidate last.
The optional pre-quantization file is for diagnostics. The holdout is checked
for overlap and excluded from optimizer input and model selection.
Loading a candidate requires an explicit `Analyzer(model_path=...)`.

### Paired accent comparisons (0.7)

New v1 training reports include `accent_changes[dev|holdout][training|overall|quantization][all|outside]`.
Holdout is optional. Steps compare base to float, base to fixed8 and float to fixed8 respectively.
Each group has `sentences`, `changed` counts, `changed_ids` (first annotation key per text)
and `annotated_spans` for pron, boundary and accent outcomes. Counts can overlap.
Outside uses literal absence of all training surfaces from the input sentence.
An unknown accent never becomes a flat label. Nucleus gains/losses require the
reference pronunciation and exact span on both sides. Missing evidence is unscored.
Existing per-annotation IDs and score fields stay available. `training.render_report`
also accepts earlier reports with scores and without `accent_changes`.

### Speech feature alignment (0.6)

`pymecari.tts.speech_features` requires a `prons_pitch` analysis. It returns
immutable phone and pitch tuples, pause offsets, token counts and the original
`AnalysisMapping`. Phone count equals pitch count and the sum of token counts.
An inconsistent mapping or a consumer span that splits a spoken token fails.

### Ordered phone streams (0.6)

`Analyzer.g2p_iter` inherits lazy consumption, batch limits and first-error
ordering from `analyze_iter`. Each element matches `g2p` on the same text.
`g2p_batch` validates every input before inference and returns a list.
The native GIL-enabled path now consumes structured results as they arrive.
The free-threaded batch path retains parallel Python result construction.

### Open JTalk migration (0.6)

`pymecari.compat.pyopenjtalk.g2p(text, kana=False, join=True)` uses
`prons_pitch` and returns a string when joined, otherwise a list of strings.
The kana units are Mecari tokens with punctuation. Phone mode uses the
existing devoicing heuristic. `pymecari.g2p` remains list-valued and returns
moras in kana mode. `import_user_dictionary(path)` validates a 15-field
UTF-8 CSV into an in-memory `DictionaryImport(dictionary, accepted, warnings)`.
It has no global effect and writes nothing. See [migration](../OPENJTALK.md).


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
    def __init__(self, data: bytes | bytearray | memoryview | mmap.mmap, *,
                 max_decompressed_bytes: int = 0, no_copy: bool = False) -> None  # no_copy: minor 2, see below
    closed: bool                              # property
    def info(self) -> dict                    # mecari_engine_info_json
    def analyze(self, text: str) -> dict      # json.loads(mecari_engine_analyze_json), schema in mecari_capi.h
    def analyze_corpus(self, text: str, output_format: str = "mcorpus") -> str
    def close(self) -> None                   # idempotent; analyze after close -> PymecariError
def library_filename() -> str                 # "libmecari_capi.so" / "libmecari_capi.dylib" / "mecari_capi.dll"
```

ctypes releases the GIL during foreign calls, so `NativeEngine.analyze` runs in parallel from threads.
`close()` must not race with in-flight `analyze()` calls: NativeEngine keeps an in-flight counter + lock and
defers destruction until in-flight calls finish.

## Models: `pymecari.models`

```python
MODEL_RELEASE = "models-20261226"
PronType = Literal["readings", "prons", "tenji"]
MODELS: dict[str, ModelSpec]   # keys: "readings", "readings_pitch", "prons", "prons_pitch", "tenji"
AUX_MODELS: dict[str, ModelSpec]   # "pron_aligner", "foreign_to_kana", "tenji_whitespace"
# aliases accepted: "mecari_prons_pitch", "mecari_prons_pitch.bin.xz", "mecari_prons_pitch.bin"
@dataclass(frozen=True, slots=True) class ModelSpec: name, filename, sha256, size, url, pron_type: PronType, has_pitch_accent,
                                          bin_size: int | None = None, bin_sha256: str | None = None,  # uncompressed .bin (pinned)
                                          kind: str = "analyzer", release: str = MODEL_RELEASE,
                                          project: str = "google/mecari", cache_namespace: str | None = None
    is_compressed: bool                      # property: release filename ends in .xz
def resolve_model(name: str | ModelSpec) -> ModelSpec   # unknown name -> ValueError; other types -> TypeError
def cache_dir() -> Path                       # PYMECARI_CACHE_DIR > XDG_CACHE_HOME/pymecari (absolute only) > %LOCALAPPDATA%\pymecari\Cache (Windows) / ~/.cache/pymecari
def model_path(name="prons_pitch") -> Path    # path where the model is (or would be) cached
def is_cached(name="prons_pitch") -> bool     # size check only
def download_model(name="prons_pitch", *, force=False, progress=False, offline=None) -> Path  # force while offline -> ModelDownloadError
def ensure_model(name="prons_pitch", *, offline=None, progress=False) -> Path  # cached -> verify -> path ; else download unless offline
def verify_model(path, sha256, *, size=None) -> None  # missing -> ModelNotFoundError; mismatch -> ModelIntegrityError
def bin_path(name="prons_pitch") -> Path      # <cache>/models/<release>/mecari_<name>.bin
def ensure_model_bin(name="prons_pitch", *, offline=None, progress=False) -> Path | None  # create the .bin once from the verified .xz; None = use the .xz
DOWNLOAD_RETRIES = 3; RETRY_BACKOFF = 1.0; DOWNLOAD_TIMEOUT = 60.0; LOCK_TIMEOUT = 1800.0  # module-level tunables
```

For a raw `.bin` ModelSpec, `ensure_model_bin` returns the verified release
artifact directly; it never decompresses or overwrites that file as a sidecar.
Both `.bin` and `.bin.xz` filename aliases resolve to the registered logical
model. Existing compressed-model sidecars are size- and SHA256-checked before
reuse, including in offline mode.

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
    analyze_fields(text, fields=("pron",), *, prosody_style="piper-plus") -> dict
    analyze_batch_fields(texts, fields=("pron",), *, num_threads: int | None = None,
                         prosody_style="piper-plus") -> list[dict]
    analyze_iter_fields(texts, fields=("pron",), *, num_threads: int | None = None,
                        batch_size: int | None = None, on_error="raise",
                        prosody_style="piper-plus") -> Iterator[dict | AnalysisError]
    reading(text) / pronunciation(text) -> str; accent(text) -> list[AccentPhrase]; g2p(text, *, kana=False) -> list[str]
    model_info -> ModelInfo (property); closed -> bool (property); close(); __enter__/__exit__
get_shared_analyzer(model: str) -> Analyzer; close_shared_analyzers() -> None
download_model, model_path, cache_dir, MODELS, MODEL_RELEASE, normalize, split_moras, count_moras, __version__
errors, models, types                         # submodules; every exception class and result type is re-exported
```
Module-level functions reuse one lazily created, process-wide Analyzer per model (thread-safe creation).

`*_fields` accepts `pron`, `moras`, `accent`, `phonemes`, `prosody`, `normalized`,
`tokens`, or `full`, as a string or iterable of strings. `full` cannot be combined
with another field. Selecting `prosody` requires a pitch-accent model. A model
mismatch raises `ValueError` before input consumption, even with `on_error="return"`.
The streaming API performs this check on first iteration. A pron-only request selects the native pronunciation output,
while combinations of `pron`, `moras`, `accent` and `normalized` can use
`MECARI_OUTPUT_PARTS_JSON` with ABI v1 minor 10. The compact fallback and
token-only projection preserve the existing result
values. The selected dictionaries are output-oriented and do not alter
`AnalysisResult` or its `to_dict()` contract.

## Phonemes: `pymecari.phonemes` (owned by the g2p/piper-plus work)

```python
def kana_to_phonemes(kana: str, *, extended: bool = False) -> list[str]   # katakana/hiragana -> phonemes (OpenJTalk inventory)
def to_phonemes(result, *, n_variants: bool = False, devoice: bool = False,
                extended: bool = False) -> list[str]                      # flat phonemes, pau for pauses, no sil
def to_prosody_symbols(result, *, n_variants: bool = True, devoice: bool = False, extended: bool = False,
                       style: Literal["piper-plus", "espnet"] = "piper-plus") -> list[str]
                                                                          # ^ ... $ / ? ?! ?. ?~, _ pause, # boundary, [ rise, ] fall
def mora_prosody(result, *, extended: bool = False) -> tuple[MoraProsody, ...]
def split_moras(pron: str, *, keep_non_kana: bool = False) -> list[str]   # pure Python (not pymecari.split_moras)
def apply_n_variants(tokens: Sequence[str]) -> list[str]                  # N -> N_m / N_n / N_ng / N_uvular
def devoice_vowels(tokens: Sequence[str]) -> list[str]                    # heuristic, off by default
def question_marker(text: str) -> str                                     # "$" / "?" / "?!" / "?." / "?~"
PROSODY_SYMBOLS: frozenset[str]
@dataclass(frozen=True, slots=True) class MoraProsody: mora: str; phonemes: tuple[str, ...]; phrase_index: int
                 a1: int; a2: int; a3: int; accent_type: int | None; mora_count: int; high: bool | None; pause_before: bool
```

`result` is duck-typed (any object shaped like `AnalysisResult`). `to_prosody_symbols` and
`mora_prosody` raise `ValueError` for a result without pitch accent; `to_prosody_symbols` also for
an unknown `style`.

## Errors: `pymecari.errors`

`PymecariError` > `NativeLibraryError`, `ModelError` (> `ModelNotFoundError`, `ModelDownloadError`,
`ModelIntegrityError`, `ModelLoadError`), `AnalysisError`. Native status codes map to these + message.

## Notes fixed after implementation (2026-12-15)

- `pron` is **hiragana for the reading/pronunciation models** (prons models write long vowels with `ー`
  and particles as わ/お). The `tenji` model exposes the upstream Tenji reading form and has no
  pitch-accent fields.
  Special prons (`sil-*`, `*`, `∅`) are excluded from readings, moras and phrases. See `docs/ARCHITECTURE.md` §10.
- Additions: `models.resolve_model`, `ensure_model(name, *, offline=None, progress=False)`,
  `download_model(..., offline=None)`, env `PYMECARI_MODEL_BASE_URL`, `get_shared_analyzer` / `close_shared_analyzers`,
  `PymecariError.status`, `NativeEngine.closed`. `ModelNotFoundError` also subclasses `FileNotFoundError`.
- `phonemes` functions accept keyword-only options (`extended`, `n_variants`, `devoice`, `style`).
- `AccentPhrase.accent_type` is also `None` when a non-special part with kana but `has_accent=False`
  (e.g. over upstream's accent limit) comes before the nucleus; a nucleus found only after it is not
  used. `phonemes.MoraProsody` follows the same rule: `accent_type: int | None` and
  `high: bool | None` (`None` = unknown; `a1` is then the heiban formula as a placeholder), and
  `to_prosody_symbols` emits no `[` / `]` for such phrases. See `docs/ARCHITECTURE.md` §10.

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
                                             # (since preprocess --workers: also cgroup v1, nested paths)
```

- With a minor >= 1 library, `analyze()` reads `MECARI_OUTPUT_COMPACT_JSON` (`_convert.build_result_compact`),
  `reading()` / `pronunciation()` read `MECARI_OUTPUT_PRON`, and `analyze_batch()` / `analyze_iter()` run
  `mecari_engine_analyze_batch` (native threads, the GIL released for a whole batch). A custom
  `split_moras` passed to `Analyzer._from_engine` keeps the original path.
- `analyze_iter()` keeps at most two batches in memory, raises (or yields, with `on_error="return"`)
  per-text errors, and cancels pending work when closed or interrupted.
  Lone surrogates are per-text AnalysisError values with no native status.
  Type errors and input iterator exceptions surface after the valid prefix.
  They are terminal even in return mode. Stream indices count from zero across batches.
- `num_threads=None` now follows `usable_cpu_count()` (still capped at 32); before it ignored cgroup quotas.

## Additions for memory-mapped model loading (2026-12-17, ABI v1 minor 2)

Native (`pymecari._native`), available when `abi_minor_version() >= 2`:

```python
def has_no_copy_create() -> bool               # mecari_engine_create_ex with MECARI_CREATE_NO_COPY
NativeEngine(data, *, max_decompressed_bytes=0, no_copy=True)
    # data: a writable buffer (an mmap.ACCESS_COPY mapping of a raw .bin) that the library may use in
    # place; the engine keeps it and closes an mmap only after the native engine is destroyed.
    # no_copy=True with an older library -> PymecariError
```

Models: `ModelSpec.bin_size` / `bin_sha256` (pinned for the current raw Mecari models),
`bin_path()`, `ensure_model_bin()` (see above).

`Analyzer(model)` (by name): `ensure_model_bin()` -> mmap the verified `.bin` -> check `bin_sha256`
on every load -> `NativeEngine(..., no_copy=True)`. Legacy `.bin.xz` files are decompressed into a
verified `.bin` when possible. `PYMECARI_MMAP` = `0` / `false` / `no` / `off` selects the copy path.
`Analyzer(model_path=...)` accepts a raw `.bin` or legacy `.bin.xz`; explicit paths are not checked
against a release pin. Results are identical; `model_info.sha256` is the loaded artifact digest.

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
pymecari.UserDictionary(entries=())            # pymecari._markup; .add(), .load(path), .save(path), .find(text)
pymecari.ContextRule(surface, pron, left="", right="", accent_type=None)
pymecari.ContextMatch(start, end, rules, override)
pymecari.ContextDictionary(rules)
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

`UserDictionary` accepts UTF-8 TSV or CSV files (including a UTF-8 BOM and quoted CSV fields).
`load(path, format="auto", duplicate="replace")` validates the three columns
`surface`, `pron`, and optional `accent_type`; `duplicate="error"` rejects repeated surfaces.
`save(path, format="auto")` writes a deterministic LF-delimited file through a temporary file and
atomic replacement. `copy()`, `snapshot()`, `with_entry()`, `updated()`, `without()`, and
`remove()` return independent dictionaries and do not mutate the source. A dictionary snapshot is
used for one analysis configuration, so concurrent updates cannot change an in-flight lookup.

ContextDictionary is a separate, read-only snapshot of ContextRule values.
It exposes iteration in input order, find(text), explain(text), save(path)
and load(path). Report original Python str offsets even when `normalize=True`
enables NFKC matching. By default, `boundary=True` prevents matches inside
ASCII identifiers and decimal or thousands groups, including wide forms.
Scan left to right, skip ineligible surfaces, prefer the longest surface,
then highest integer `priority` (default 0), then the largest combined length of immediately adjacent literal left and right contexts.
Reserve the matched span even for ties. Equal (pron, accent_type) outputs
collapse to one ReadingOverride. Distinct outputs mean no override at this
span. ContextMatch.rules records the top-ranked rules in input order and
ContextMatch.override records the choice before explicit overrides are applied.

The CLI recognizes the case-insensitive suffix `.context.json` for `--user-dict`.
Read `pymecari-context-v1` with `format` and `rules` (array) and default
normalization off. Write `pymecari-context-v2` with the additional boolean
`normalize`. Rules may include integer `priority` and boolean `boundary`.
Each rule requires `surface` and `pron`, with optional `left`, `right`
(single-line strings defaulting to empty) and `accent_type` (integer >= 0 or null).
Unknown fields, duplicate keys, identical duplicate rules and invalid readings
are rejected. Output is atomic UTF-8 JSON with LF line endings. Input accepts
a UTF-8 BOM. Checkpoints use the SHA-256 of the original file bytes.

When requested, `include_accent=True` returns the original and normalized
token envelopes and half-open indices into the flattened mora and phoneme
sequences for each phrase. The mapper reuses the converter's grouping by
pronunciation part. Two phrases can cover the same token without duplicating
output units. The nucleus is a global zero-based mora index only when the
kana sequence agrees and the accent has a known fall. The mapping preserves
the original accent type including 0 and None. No phrases gives an empty tuple.
Without the option, `AnalysisMapping.accent_phrases` is None and serialization
retains its previous keys.

`pymecari.map_analysis(result, *, extended=False, aligner=None, robust=False, include_accent=False)` returns an
`AnalysisMapping` containing token, mora, phoneme, and uncovered-text records. `TextSpan.start`
and `end` are Python code-point offsets; `byte_start` and `byte_end` are UTF-8 byte offsets.
Without `aligner`, mora and phoneme spans are deliberately token-granular (`exact=False`). An
explicit `PronAligner` may narrow them to an aligner source chunk, marked
`granularity="aligned"`; this remains non-exact when one source chunk covers multiple moras.
Failed alignment falls back to token-granular spans. The function never constructs an aligner,
downloads a model, or claims character-level positions that the aligner did not provide.

The two coordinate spaces are independent: `original` is sliced from
`AnalysisResult.text`, while `normalized` is sliced from
`AnalysisResult.normalized_text`. Both use half-open `[start, end)` ranges, so an empty
normalization span is valid (for example, when a source character is removed). Byte offsets are
computed from the UTF-8 encoding of the corresponding complete text; they are not UTF-16 offsets
and must not be used as Python string indices. This distinction is important for combining marks,
emoji, full-width characters, and NFKC changes.

An aligner result is accepted only when its pairs cover the complete token surface and
pronunciation. Inserted pronunciation text, deleted source text, or a non-contiguous source union
does not justify a fabricated character position: the affected unit falls back to the containing
token span. `granularity="aligned"` therefore means “the aligner supplied a contiguous source
chunk”, not “this mora or phoneme is known to start and end at these exact characters”.
Whitespace and other uncovered input are returned as explicit `GapMapping` records. Non-whitespace
uncovered text is `ignored`, special pronunciation markers are `pause` or `ignored`, and no
character-level alignment is invented for any of them. A normalized string is not a reversible
representation of the original string.

## Additions for auxiliary models (2026-12-24, ABI v1 minor 4)

Native (`pymecari._native`), available when `abi_minor_version() >= 4`:

```python
def has_aux_api() -> bool
def has_tenji_api() -> bool               # minor >= 5
def has_standalone_foreign_api() -> bool # minor >= 6
class NativeEngine:
    def foreign_to_kana(self, text: str) -> list[dict[str, Any]]   # [{"surface", "pron" | None}]
class NativePronAligner:                                          # mecari_pron_aligner_*
    def __init__(self, data: bytes | bytearray | memoryview) -> None
    def align(self, surface: str, pron: str, *, robust: bool = False) -> dict[str, Any]
    def to_pron(self, surface: str, reading: str, *, for_tenji: bool = False) -> str
    def close(self) -> None
```

`ModelSpec.kind` is `"analyzer"` for `MODELS` and the corresponding key for
`AUX_MODELS` (`"pron_aligner"`, `"foreign_to_kana"` or `"tenji_whitespace"`). `resolve_model` and the cache functions accept aux
names; `Analyzer` raises `ValueError` for them before touching the cache.

Public:

```python
Analyzer.foreign_to_kana(text: str) -> list[tuple[str, str | None]]
pymecari.PronAligner(*, model_path=None, offline=None)            # pymecari.aligner
PronAligner.align(surface, pron, *, robust=False) -> PronAlignment
PronAligner.to_pron(surface, reading, *, for_tenji=False) -> str
pymecari.PronAlignment(surface, pron, pairs: tuple[tuple[str, str], ...], cost: int | None)  # types
```

`PronAligner(model_path=...)`: a missing file raises `ModelNotFoundError` (no hash check). The
aligner raises `NativeLibraryError` with a library older than minor 4 and `PymecariError` after
`close()`; `Analyzer.foreign_to_kana` raises `PymecariError` with an older library. Both have
`closed` (property) and `close()`; `PronAligner.path` (property) is the loaded file.
`PronAlignment.aligned` is `cost is not None`.

## Command line: `pymecari.cli` (`pymecari`, `python -m pymecari`)

```text
pymecari preprocess INPUT [--input-file PATH|GLOB ...] -o OUTPUT [--format auto|txt|jsonl|csv|tsv|parquet|arrow]
         [--output-format jsonl|csv|tsv|parquet|arrow] [--compression auto|none|gzip|zstd|xz]
         [--row-group-size 10000] [--text-field text] [--fields pron] [--prosody-style piper-plus|espnet] [--batch-size 1024]
         [--checkpoint-every 10000] [--resume] [--overwrite] [--keep-checkpoint] [--no-meta]
         [--on-error fail|skip|record] [--retry-errors] [--on-input-error fail|skip] [--replace-fields]
         [--limit N] [--cache FILE] [--progress SEC] [--workers N|auto [--shards N]]
         [--memory-limit BYTES|KiB|MiB|GiB|TiB] [--max-text-chars N] <model args>
         [--whitespace-model-path FILE] [--pron-aligner-model-path FILE]
         [--use-pron-aligner] [--max-decompressed-bytes N]
pymecari analyze [TEXT ...] [--fields full] [--config FILE] [--profile GROUP ...]
         [--explain] [--progress] [--table] <model args>
pymecari readings ACTION ...
pymecari cache ACTION [MODEL ...] [--directory DIR] [--apply]
pymecari diagnostics [TEXT ...] [--max-output-bytes N] <model args>
pymecari corpus INPUT [-o OUTPUT] [--input-format plain|corpus|ltsv|detect]
         [--output-format json|compact|pron|mcorpus|ltsv] [--on-error fail|skip]
         [--max-text-chars N] <model args>
pymecari tenji OPERATION [TEXT ...] [--model-path FILE] [--offline]
         [--profile GROUP ... | --user-dict FILE] [--overrides FILE] [--explain]
         [--whitespace-model-path FILE] [--pron-aligner-model-path FILE]
         [--use-pron-aligner] [--max-decompressed-bytes N] [--max-text-chars N]
pymecari train --train TRAIN --dev DEV [--holdout FILE] [--check]
         [--model MODEL] [--train-accent | --no-train-accent] [--offline]
         [--tools KIT | --auto-tools] [--output DIRECTORY] [--keep-unquantized]
         [--epochs N] [--arow-r R] [--arow-c C] [--margin-bonus M]
pymecari download [MODEL ...] [-q/--quiet]    # default: every key of MODELS (tenji included)
pymecari info
<model args>: [--user-dict FILE] [-m/--model prons_pitch] [--model-path PATH] [--offline] [-t/--threads 0]
```

- Repeat `--input-file` with `--workers`. The primary input comes first,
  then each extra path or sorted glob in argument order. Resume checks the
  ordered file identities. Stdin and duplicate files are invalid.
- For training data, validation mode, parameters and exit codes see
  [the training guide](../TRAINING.md). For corpus flags and Tenji
  operations see the [command reference](../API.md#command-line).
- `--fields`: comma-separated `pron`, `moras`, `accent`, `phonemes`, `prosody`, `normalized`,
  `tokens`, or the Tenji-only fields `tenji_kana`, `tenji`, `tenji_kana_edits`, `tenji_edits`,
  `tenji_hiragana`, and `tenji_hiragana_edits`; `analyze` also takes `full` (`to_dict()`).
  `-t 0` = `usable_cpu_count()` (max 32).
- Exit status: 0 success, 1 `PymecariError` or an I/O error (or the input changed during a run), 2 usage
  or input error, 130 SIGINT / 143 SIGTERM (preprocess stops at a record boundary and writes a checkpoint
  first).
- `<output>.ckpt.json` (format `cli.CHECKPOINT_VERSION` = 2) and `<output>.meta.json`
  (`cli.META_VERSION` = 1) carry the run's settings: input identity, output options, model SHA-256,
  user dictionary SHA-256, pymecari version and native build info (and the pyarrow version when
  Parquet / Arrow is used). `--resume` refuses any difference and refuses format 1 (0.2.x) checkpoints.
- Parquet / Arrow (`parquet`, `arrow`) need the optional pyarrow (`pymecari[parquet]` / `[arrow]`),
  imported only when used; missing pyarrow is a usage error (2). Their output is staged in
  `<output>.parts/` and assembled into `<output>` when the run completes (docs/API.md). zstd input needs
  `compression.zstd` (3.14+) or `zstandard` (`pymecari[zstd]`).
- `--max-text-chars N` is an optional positive code-point limit on decoded analysis
  text. Exceeding it always stops with input-error status 2 before cache/native calls,
  even with skip/record policies. It does not bound parsing or other columns. When
  set, it is part of checkpoint settings and must match on resume; when absent,
  existing settings retain their shape.
- `cli.main(argv=None) -> int` and `cli.build_parser()` are the entry points.

## `preprocess --workers` and the CPU budget (internal modules `_parallel`, `_cpu`)

- `cli._cmd_preprocess(args)` runs the parallel path when `args.workers` is not `None` (an `int` or
  `"auto"`), after its common checks (fields, path conflicts, settings), by calling
  `_parallel.run(args, input_path=, output=, in_fmt=, out_fmt=, settings=)`.
- A worker runs `cli._cmd_preprocess` itself with `args.worker`: a `_parallel.WorkerContext` with
  `identity() -> dict` (added to `settings["input"]["shard"]`: `index`, `start`, `end`, `header_end`),
  `open_input(path) -> IO[bytes]` (the CSV/TSV header bytes, then the shard's byte range),
  `write_header: bool` (shard 0 only), `attach(stop: cli._StopRequest)` (the parent's stop requests set
  `stop.signum`; a second one interrupts at once) and `progress(pos.value)` (called instead of the
  `--progress` message). These five hooks are the only coupling between `cli` and `_parallel`;
  `args.worker` is absent (`getattr(..., None)`) in a normal run.
- Files: `<output>.parts/manifest.json` (`"pymecari_preprocess_parts": 1`, `output`, `settings` (the
  single-process settings), `header_end`, `shards: [{index, start, end, status, records, errors,
  input_errors, error}]`, `state`: `running|stopped|failed|merged`), `part-NNNNN.<fmt>` with its
  format-2 checkpoint, `part-NNNNN.<fmt>.lock`, `lock`. `<output>.meta.json` gains
  `parallel: {workers, threads, header_end, shards}`.
- `_parallel._unsupported(...)` refuses (status 2) stdin, stdout, `--limit`, compressed input
  (`settings["input"]["compression"]` other than `none`) and text -> columnar output.
  IPC streams are refused while discovering boundaries, before workers start.
- Boundaries: `_parallel.line_boundaries(f, size, n) -> list[int]` (TXT/JSONL, seek + scan to the next
  `\n`), `_parallel.csv_boundaries(f, size, n, delimiter) -> (header_end, list[int])` (one sequential
  `csv` parse, lines split as by `newline=""`). Shards are non-empty except the only shard of an empty
  file.
- Workers: `multiprocessing` `spawn` processes (`_parallel._ProcessHandle`), each with a control pipe
  (parent -> worker: `("stop", signum)`) and a report pipe (worker -> parent: `("progress", records,
  errors, input_bytes_read)`, `("error", message)`); the exit status is the worker's preprocess status.
  Tests replace `_parallel._launcher` with `_parallel._InlineHandle` (shards run in the calling process)
  and set `_parallel._ANALYZER_FACTORY = "module:function"` for spawned workers.
- `pymecari._cpu`: `cgroup_cpu_quota(root, proc_cgroup) -> float | None`,
  `cgroup_cpu_limit(...) -> int | None` (rounded up), `affinity_cpu_count()`, `env_num_threads()`,
  `plan_workers(budget, workers | None, threads | None) -> (workers, threads, warning | None)`
  (`AUTO_THREADS_PER_WORKER = 6`, `MAX_DEFAULT_THREADS = 32`), `cpu_report() -> dict` (`pymecari info`
  key `cpu`). `analyzer._cgroup_cpu_limit()` delegates to it; the Python API's defaults are unchanged.

### Explicit upstream analysis options (ABI v1 minor 6)

`Analyzer.analyze_options(text, *, input_format="plain", output_format="compact", normalize_input=True, predict_accents=True, apply_markup_constraints=False, ignore_markup_pitch_accent=False)` exposes one in-memory line of the upstream `mecari_analyze_main` pipeline. `input_format="corpus"` accepts one mcorpus sentence and `input_format="ltsv"` accepts one complete LTSV sentence block. LTSV input requires ABI v1 minor 9 or later and LTSV or mcorpus output. It is parsed by the pinned upstream LTSV parser and rejects a block containing multiple sentences. `"detect"` is rejected because this API has no filename. `output_format="json"` and `"compact"` return `AnalysisResult`; `"pron"`, `"mcorpus"`, and `"ltsv"` return UTF-8 `str`.

The four boolean options map directly to the upstream flags. Markup options require corpus input. The native method is optional and requires C ABI v1 minor 6; existing `Analyzer.analyze()` and older native libraries retain their previous behavior.

### Columnar process additions (0.4.0; ABI unchanged)

- `Shard.unit` defaults to `"bytes"` (old manifests remain readable), or `"rows"`.
  Row manifests add `range_unit: "rows"` and `input_rows`, with contiguous half-open
  row ranges. `identity()` adds `unit` for row shards. Worker `progress` reports
  rows consumed, rather than bytes, for these ranges.
- `ArrowInput.boundaries(n)` returns at most n shards at Row Group / IPC file
  RecordBatch boundaries. `records(start, bad, end=None)` stops at the exclusive
  end row. `ArrowInput(..., use_threads=True)` preserves the single-process read
  default; workers set it false. IPC streams cannot provide boundaries.
- `cli` reads row workers from `max(checkpoint.input_rows, shard.start)` through
  `shard.end`; input positions remain absolute. Columnar workers checkpoint committed
  streams without assembling an output. `_complete_counts` verifies part names,
  sizes and total output rows. `_merge_arrow` builds the original output schema
  and passes committed streams in shard order to `ArrowSink.assemble`.
- `ArrowSink.validate_parts(directory, parts)` validates committed checkpoint entries
  without mutating files. Assembly verifies every part's schema and row count.
  Fixed output row groups make bytes independent of worker/checkpoint boundaries.
- User-facing API signatures and C ABI do not change. Checkpoint version 2 and
  manifest version 1 remain; row manifests add fields instead of changing text ones.
- New manifests also retain `requested_shards` (positive int or None). Resume
  accepts the original request or actual shard count when fewer boundaries exist.
  Symlink/junction staging roots and nested worker staging are refused.

### Advisory preprocessing memory budget (0.4.0)

- `_memory.memory_report()` reports current host/cgroup available bytes and
  `advisory_only`. `_memory.cgroup_memory(root, proc_cgroup)` returns smallest
  finite limit and headroom across v1/v2 parent groups; unknown limits are None.
  When usage cannot be read, a finite limit caps the planning estimate; that
  fallback is not measured free headroom.
- `_memory.plan(...) -> Plan` caps auto worker counts and batch size using planning
  allowances, counting the intended shared mmap once. Explicit worker counts that
  cannot fit the estimated minimum raise ValueError. It is not runtime enforcement.
- `cli._plan_memory(args, workers, auto=False)` applies an explicit
  `args.memory_limit` (positive bytes) or detected headroom for `--workers auto`,
  mutates `args.batch_size`, records `args.memory_plan` and returns Plan or None.
  The parent applies it once; workers inherit the selected batch size. CPU threads
  are recalculated when the auto worker count is reduced.
- `preprocess --memory-limit BYTES|KiB|MiB|GiB|TiB` and `info.memory` are additions.
  Execution plans go in metadata, not checkpoint settings: changing a budget is
  resume-compatible. Analyzer public API/defaults and native ABI are unchanged.

## Tenji conversion contract (ABI minor 5)

`pymecari.tenji.TenjiConverter` is the explicit bridge to Google Tenji. It does not silently add
foreign-script conversion to the `tenji` analyzer. The model-backed methods are:

```python
TenjiConverter.japanese_to_kana_for_tenji(text) -> TenjiResult
TenjiConverter.japanese_to_tenji(text) -> TenjiResult
kana_to_tenji(kana) -> TenjiResult
tenji_to_hiragana(tenji) -> TenjiResult
```

`TenjiResult.edits` uses UTF-8 byte offsets for native `icu::Edits`; `TenjiResult` also exposes
validated Python code-point spans. It does not promise recovery of the original kanji or other
information removed by normalization. `kana_to_tenji` and `tenji_to_hiragana` are model-free.
The native model-backed path requires `mecari_tenji.bin` and `ja_tenji_whitespace.bin`, with the
pronunciation aligner optional. See the [0.6 audit](../audit/v060.md#pr-117) for the independent reference comparison.

## Standalone foreign-to-kana contract (ABI minor 6)

`pymecari.ForeignToKanaConverter` explicitly loads the separate
`mecari_foreign_to_kana.bin` model. It is independent of `Analyzer` and is never
loaded during import or ordinary analysis:

```python
ForeignToKanaConverter(model_path=None, *, offline=None,
                       max_decompressed_bytes=0)
converter.convert(text) -> list[tuple[str, str | None]]
converter.convert_batch(texts) -> list[list[tuple[str, str | None]]]
converter.iter_convert(texts) -> Iterator[list[tuple[str, str | None]]]
```

The result order and surfaces come directly from upstream's whitespace-delimited
`WordResult` list. `None` means the upstream Viterbi decoder found no complete
path for that word; pymecari does not guess or substitute a pronunciation.
Raw and XZ models are verified by the native FlatBuffers adapter, which owns a
16-byte aligned model copy. `close()` is idempotent, and a handle inherited
across a process boundary must be recreated in the child. See [platform coverage](../PLATFORMS.md) for the installed wheel checks.

### Corpus streaming and failed-record selection (0.5)

The `corpus` subcommand maps each nonempty line to one `analyze_options` call.
Filename detection selects mcorpus for `.mcorpus` and LTSV for `.ltsv`.
LTSV input requires ABI v1 minor 9 or later and LTSV or mcorpus output.
Native LTSV output keeps its sentence separator. See [the CLI reference](../API.md#corpus-conversion-05).

`preprocess --retry-errors --on-error record --replace-fields` filters prior
structured output before cache lookup and inference. It writes a separate
ordered subset and records the selection in checkpoint identity.
Forward and reverse Tenji field families are mutually exclusive. The reverse
family uses no model. Forward cache keys include auxiliary SHA-256 and aligner mode.

## Optional workflows in 0.6

- `Analyzer.analyze_batch_with` preserves order and shares immutable results for duplicates.
- `pymecari.review` compares decisions and verifies approved JSONL or Parquet corrections.
- `to_ipa` is a broad transcription. `tts.style_bert_vits2_features` requires
  caller-supplied original spans and known pitch. `tts.check_inventory`
  reports missing symbols. `compat.g2pflow.convert_readings` takes an explicit converter.
- `tenji.japanese_to_tenji_with_reading` maps a user-supplied full reading
  to braille, with edit positions relative to that reading.
- `training.train` and the CLI share the [training contract](../TRAINING.md).
  `training_kit` verifies optional downloads and installations. Import is offline.
  A candidate is never installed as the shared default.
  Within a split, non-overlapping corrections to the same text form one corpus
  line. Repeated sentence IDs become `id@start-end` for per-span evaluation.
  Training counts are corrections. `sentences` counts unique texts by split.
  `split_examples` keeps same-text corrections with distinct IDs together.

- `profiles.profile` produces finite rules. `review.scan` only proposes changes.
  A browser approval must pass `review.apply` against original source offsets.
- `registry.ModelRegistry` selects a verified reference within one directory.
  Removing a reference preserves the candidate and the global default.
- `training.render_report` aggregates target matches. Missing alignment is unknown.
  `expected_ids` requires explicit positive results, including any annotated pitch.
- Partial Tenji overrides expose original-to-reading `source_edits` separately
  from the conversion's reading-to-braille `edits`. See [frontends](../API.md#optional-speech-frontends).

## Additional 0.6 contracts

- `profiles.merge` preserves surface length precedence and ranks later dictionaries higher within an equal span. `usage` counts only resolved matches. `import_rules` validates input before returning a snapshot.
- Training input accepts equivalent CSV, TSV and Parquet columns. Only explicitly approved rows can be used. `audit_examples` and `split_examples` run without training. Splits preserve connected target and context groups. `compare_settings` writes a fresh directory for each offline trial and never activates a model.
- `tts.frontend` returns separate inventory diagnostics and untimed mora features. `token_overlaps` flags split tokens without inferring phone counts.
- Extended Tenji CLI responses keep original-to-reading edits separate from reading-to-braille edits. No C ABI changes.

- `Analyzer.analyze_iter_with` processes one bounded batch at a time with the same dictionary precedence as `analyze_batch_with`. Results are ordered. A failing batch does not yield partial output.
- `ModelRegistry.history` checks file digests before summing candidate metrics. Historical registrations without a report digest stay readable without claiming verified scores.

## Optional N-best and ambiguity contracts in 0.7

- `training.train(..., user_dictionary=path)` and `train --user-dictionary`
  merge a separate pronunciation lexicon with the approved training pairs.
  Only the opt-in path records its SHA-256, entry count and surface matches
  against development and holdout examples. Duplicate surfaces inside the
  file, conflicts with approved pronunciations, and accent annotations fail
  during preflight. A matching holdout surface warrants a leakage review.
- `Analyzer.analyze_nbest(text, k=5, max_output_bytes=0)` is opt-in and
  bounded (`1 <= k <= 64`). Both this method and `diagnostics` check
  `0 <= max_output_bytes <= 16 MiB` before crossing the ABI. Zero selects
  the native default. `analyze_nbest_batch` and `analyze_nbest_iter`
  preserve input order. The regular top-1 API does not call this path.
- `AnalysisCandidate.score` is the native decoder's raw path score when
  available; it is not a probability or calibrated confidence. The native
  response marks candidate-set completeness as `unknown`, represented by
  `complete is None`. Nested `analysis` is retained without adding inferred
  fields. Malformed known fields are rejected rather than dropped.
- Candidate token `start`/`end` are half-open Python code-point offsets into
  the original input. `AmbiguitySpan` repeats these as `start`/`end` and adds
  `byte_start`/`byte_end` for UTF-8 offsets. Ambiguity is emitted only for
  genuinely overlapping token ranges with different candidate pronunciations;
  segmentation-only differences with the same full pronunciation are not
  ambiguity. If no usable token ranges exist, whole-input fallback is allowed.
- No calibrated threshold or automatic acceptance is provided. Unknown words,
  ignored/semiotic material, and normalization edits are exposed only when
  native fields carry them; Python does not invent category labels or offset
  mappings.
