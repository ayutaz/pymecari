# Upstream parity ledger: Google Tenji and Mecari

This is an audit of the fixed Tenji source used for the v0.5 integration work
and of the pymecari tree at the time of the audit. It records source facts and
integration decisions; it does not claim a feature is shipped until an installed
wheel and the corresponding native tests exercise it.

## Fixed references

| Component | Revision used for this audit | Evidence and consequence |
| --- | --- | --- |
| `google/tenji` | `18dbfae69ce89557cf8c4c9a14490e8ce2849590` (`main`, 2026-12-23) | `.cache/v050/tenji`; source contains the C++ converter, embedded rule tables, web demo, and tests. |
| Tenji Mecari pin | `ff0b7ea4807b7977d67d478d5ace3a0b55405b19` (`models-20261223`) | `tenji/MODULE.bazel`; this is a descendant of pymecari's current submodule `00416d6d72baf77b68d848cb88bb68dd93cab6fe` (`models-20261217`). It still requires a dedicated upstream update and compatibility run; a newer model/revision must not be silently mixed into the existing pin. |
| Tenji whitespace model | `ja_tenji_whitespace.bin` from the matching Tenji release | The converter requires this FlatBuffer in addition to `mecari_tenji.bin`; its release hash and size must be added to the v0.5 model manifest before publication. |
| Mecari Tenji model | `mecari_tenji.bin` (or the release's `.bin.xz`) from `models-20261223` | The current model release entry exists in pymecari but its uncompressed digest is not pinned and its `Analyzer("tenji")` path is intentionally unsupported. |
| Fine alignment model | `mecari_pron_aligner.bin` from the matching Mecari release | Optional in the official converter. It is needed for fine-grained kanji-to-reading edits; coarse subnode alignment remains valid without it. |

Tenji's `MODULE.bazel` also pins Subako NLP `56c1f956ba336cbff24255c93a65836b8e9fe93d`, Gloop
`ecf1492b40015f1958f4cf2f66a25ed0c64ddc4b`, Abseil C++
`c74b5eef58a62c50fff819c69773e93ef9afd356`, and TCMalloc
`5cdc16a61ceb97d4e06a4fa6f8957f8aca353684`. These are part of the Tenji
compatibility graph, not independent versions to link alongside the versions
already resolved by Mecari. A v0.5 build must resolve one graph and must not
produce two copies of ICU, FlatBuffers, Subako, Gloop, or Mecari across the
native boundary.

## Official Tenji surface

The following signatures are present in `tenji/japanese_to_tenji_converter.h`,
`tenji/kana_to_tenji.h`, and `tenji/tenji_to_kana.h` at the fixed revision:

```text
JapaneseToTenjiConverter<>::Create(
    const void* mecari_flatbuffer,
    const void* tenji_whitespace_flatbuffer,
    const void* pron_aligner_data_flatbuffer = nullptr)
  -> absl::StatusOr<JapaneseToTenjiConverter>

ToKanaForTenji(absl::string_view input,
               icu::Edits* edits = nullptr,
               std::string* whitespace_model_diagnostics = nullptr) const
  -> absl::StatusOr<std::string>

ToTenji(absl::string_view input,
        icu::Edits* edits = nullptr,
        std::string* whitespace_model_diagnostics = nullptr) const
  -> absl::StatusOr<std::string>

KanaToTenji(absl::string_view text, icu::Edits* edits = nullptr)
  -> absl::StatusOr<std::string>
KanaToTenjiSupportedPrefixLen(absl::string_view text) -> size_t
TenjiToHiragana(absl::string_view text, icu::Edits* edits = nullptr)
  -> absl::StatusOr<std::string>
```

`JapaneseToTenjiConverter` is explicitly thread-compatible. Its FlatBuffer
arguments must outlive the converter. The implementation runs
`NormalizeInput(for_braille)`, the Tenji `PronOnly` Mecari analyzer,
`PredictAccents`, kanji numeral handling, whitespace insertion, and then
`KanaToTenji`. `mecari_pron_aligner.bin` is optional and only refines the
`icu::Edits` mapping within a multi-character token. The rule-only functions
use embedded lookup tables and require no model file or external ICU data.

The web demo's `TenjiWebDemoEngine` is a useful reference for ownership and
validation, but is not itself a Python API. It keeps 16-byte-aligned backing
buffers alive while FlatBuffers are read, verifies top-level and nested tables,
and exposes these result fields:

```text
normalized_text, normalization_edits, has_normalization_changes,
spaced_kana, ja_to_kana_edits, tenji, kana_to_tenji_edits,
ja_to_tenji_edits, lattice_json, whitespace_diagnostics
```

## Coordinate and result contract

The upstream implementation deliberately records `icu::Edits` lengths using
UTF-8 byte counts (`addUnchanged(input.size())`, `addReplace(byte_count, ...)`).
The Tenji web demo therefore converts edit spans through UTF-8 boundary maps
before displaying JavaScript UTF-16 positions. A pymecari API must document a
single unit for each field:

| Field | Unit / meaning |
| --- | --- |
| `start` / `end` in a Python source result | Python code-point half-open interval, if exposed by the wrapper |
| `byte_start` / `byte_end` | UTF-8 byte half-open interval |
| serialized Tenji edit `source_index`, `old_length`, `destination_index`, `new_length` | UTF-8 bytes, matching upstream `icu::Edits` calls |
| Braille cells | Unicode code points in the output string; U+2800 is the Braille blank cell |

Inserted and deleted ranges are first-class edits. A reverse conversion can
insert U+3000 (ideographic space), and it cannot reconstruct the original
Kanji or other source spelling. U+0020, U+2800, and U+3000 must remain distinct
in Python results and tests.

The fixed upstream README's acceptance chain is:

```text
東京の23区
  -> とーきょーの 23く
  -> ⠞⠒⠈⠪⠒⠎⠀⠼⠃⠉⠩
  -> とーきょーの　23く
```

## Current pymecari parity

| Area | Current state | Evidence | v0.5 action / blocker |
| --- | --- | --- | --- |
| Five Mecari model names | Partial: `MODELS` has a `tenji` entry, but `Analyzer("tenji")` is documented and tested as unsupported. | `src/pymecari/models.py`, `docs/MODELS.md`, `tests/unit/test_models.py` | Replace the unsupported branch only after the `models-20261223` model and matching Tenji graph pass native compatibility tests. |
| `Analyzer(model="tenji")` | Absent as a usable end-to-end API. | `src/pymecari/analyzer.py` and current docs reject or disclaim the model. | Add a model-backed Tenji analyzer/converter with explicit whitespace model loading; do not fabricate pitch fields. |
| `normalize(..., for_braille=True)` | Existing Mecari normalization entry point. | `native/src/engine.cc`, `src/pymecari/_native.py` | Reuse and compare it with Tenji `NormalizeInput`; preserve trailing whitespace behavior and record edits separately. |
| Kana → Unicode Braille | Newly staged native adapter in `native/src/tenji.{h,cc}`; BUILD/C ABI wiring is present in the working tree but not yet wheel-validated. | Adapter calls official `tenji::KanaToTenji`, validates UTF-8, serializes byte edits, and returns supported prefix length. | Finish ctypes/public Python/CLI wiring and run a clean wheel test. The adapter is not a shipped feature until that test passes. |
| Unicode Braille → Hiragana | Newly staged native adapter in `native/src/tenji.{h,cc}`; BUILD/C ABI wiring is present in the working tree but not yet wheel-validated. | Adapter calls official `tenji::TenjiToHiragana` and serializes byte edits. | Finish ctypes/public Python/CLI wiring and test context-sensitive spaces, numbers, Latin, punctuation, pass-through, and invalid UTF-8. |
| Japanese → Tenji kana | Absent from current native/Python surface. | Current C ABI has no Tenji converter symbol; Tenji source's `JapaneseToTenjiConverter::ToKanaForTenji` is not linked. | Add aligned model ownership, verifier checks, converter lifecycle, and a structured result containing kana plus edits/diagnostics. |
| Japanese → Unicode Braille | Absent from current native/Python surface. | Same C ABI gap; current `tenji` model only exposes Mecari analysis if loaded. | Compose Japanese→kana and kana→Tenji edits exactly as upstream; preserve order and inserted/deleted spans. |
| PronAligner for fine edits | Existing `PronAligner` API is usable separately. | `native/src/engine.*`, C ABI minor 4, `src/pymecari/aligner.py`. | Pass its verified FlatBuffer into Tenji converter when requested; do not make it a hidden second conversion path. |
| Whitespace insertion | Absent from current pymecari. | Tenji `TenjiWhitespaceModel` and `ja_tenji_whitespace.bin` are not in current native BUILD/API. | Add the matching model manifest, verifier and bounded diagnostics; no arbitrary pitch-boundary whitespace heuristic. |
| Position information | Existing Mecari tokens expose original and normalized UTF-8/code-point spans; no Tenji edit chain. | `native/include/pymecari/mecari_capi.h`, `_convert.py`. | Expose both code-point and byte spans where applicable; use byte-unit edit records and explicit mapping helpers. |
| Batch / iter / preprocess | No Tenji conversion fields or column operation. | `src/pymecari/analyzer.py`, `cli.py`, `_arrow_io.py`. | Add selected-field output (`tenji_kana`, `tenji`, optionally `tenji_reverse`) without loading unused models; test ordered, resumed, null, and error rows. |
| Model-free dependency footprint | Not yet linked. | Current `native/BUILD` has no Tenji targets. | Prefer a single Bazel module graph; model-free symbols should not force Tenji models or a second Mecari/ICU copy. |
| ABI / symbol safety | Existing ABI v1 minor 4 has no Tenji symbols. | `mecari_capi.h`, `native/mecari_capi.def`, linker scripts. | Add compatible minor symbols with capability checks; keep old libraries loadable and avoid calling absent symbols. |
| Reverse conversion fidelity | Not promised. | Official Tenji docs say inverse output is Hiragana and may choose full-width spaces. | Document non-invertibility and test only defined round trips. |

## Acceptance matrix for the Tenji P0 scope

| Required case | Official behavior to verify | Current result |
| --- | --- | --- |
| `東京の23区` four-stage example | Exact strings above and all three edit stages | Not run in pymecari; upstream source/test vector confirmed. |
| Model-free kana rules | Kana, long vowel, dakuten/handakuten, yōon, sokuon, ASCII/full-width spaces, Braille passthrough | Upstream unit tests contain broad coverage; pymecari adapter wiring test pending. |
| Numbers and units | Number sign, decimals, comma, units, mixed kana/numbers | Upstream `kana_to_tenji_test.cc` covers representative cases; wheel test pending. |
| Latin and punctuation | Latin span indicators, case, punctuation, URL/email contexts | Upstream tests cover these; wheel test pending. |
| Reverse context | Japanese/Latin/number contexts, U+3000 insertion, newline reset, non-Braille pass-through | Upstream `tenji_to_kana_test.cc` covers these; wheel test pending. |
| Empty and invalid UTF-8 | Empty output; malformed UTF-8 rejected before upstream call | Empty behavior is upstream-defined; adapter rejects malformed UTF-8; C ABI test pending. |
| Japanese numerals | `五`, `十九`, `三百五十五`, `二〇二六`, `〇〇`, `〇三`, `3000本`, `3千本`, `3千3百円`, dates/times/amounts | Tenji source has `kanji_numerals` implementation and tests; no pymecari integration evidence yet. |
| `は` / `へ` / `を`, `東京`, `平成` | Tenji pronunciation and whitespace follow the pinned upstream model | Requires `mecari_tenji.bin` + `ja_tenji_whitespace.bin`; not run in current tree. |
| Coarse vs fine alignment | Optional PronAligner changes granularity only, not output text | Source contract confirmed; integration test pending. |
| `icu::Edits` positions | Insert/delete/replace spans use UTF-8 bytes; Python mapping remains explicit | Adapter serializer uses byte records; C ABI and Python mapping pending. |
| Thread lifecycle | Rule functions are safe for independent calls; converter is thread-compatible | Must serialize converter calls or give each worker a converter; no shared mutable scratch without a lock. |
| Close and model cache | Model buffers outlive converter; close is idempotent; offline cache is atomic | Existing model cache helpers need Tenji specs and concurrent-download tests. |
| Columnar / large input | Ordered output, bounded memory, checkpoint/resume, error rows | Existing preprocess has no Tenji fields; implementation and million-row test pending. |

## Integration blockers and explicit non-claims

1. The current pymecari submodule is `00416d6`, while Tenji's fixed module
   requests its descendant `ff0b7ea`. A Tenji model cannot be declared
   compatible until the native graph is built at one chosen Mecari revision
   and compared with the official Tenji tests. The update must be a dedicated
   upstream change, with the full SHA and model hashes recorded.
2. Tenji's model-backed converter needs ICU and aligned FlatBuffer backing.
   A normal `std::string` from XZ decompression does not by contract guarantee
   the 16-byte alignment used by Tenji's web demo. A dedicated aligned owner is
   required; it must keep model memory alive until converter destruction.
   The staged adapter routes Mecari validation through the existing
   `Engine::Create` path, including feature-indexer static-cache and scorer
   checks, instead of maintaining a weaker duplicate table check. Whitespace
   validation additionally checks nested MaxEnt entries and constructs the
   official classifier once before the converter is retained.
3. The official `JapaneseToTenjiConverter` is thread-compatible, not a promise
   of concurrent mutation. The Python layer must either lock a shared instance
   or instantiate one per worker/process, and must test close versus in-flight
   conversion.
4. `mecari_foreign_to_kana.bin` is not an implicit Tenji dependency. The Tenji
   model does not embed Mecari's foreign-to-kana model; explicit standalone
   conversion, if retained, must remain a separate API.
5. No speed, memory, accuracy, or full-platform support claim follows from the
   source inspection. Those require an installed wheel, matching models, and
   the P0 compatibility/performance matrix.

## Reproduction pointers

```text
git -C .cache/v050/tenji rev-parse HEAD
git -C .cache/v050/tenji show 18dbfae --stat
rg -n "JapaneseToTenjiConverter|ToKanaForTenji|ToTenji|KanaToTenji|TenjiToHiragana|Edits" .cache/v050/tenji/tenji
rg -n "tenji|braille" src native tests docs
```

The official Tenji tree is kept under `.cache/` and is not a vendored or
publishable dependency. It must not be committed as generated model or cache
content; the eventual source integration should use a reproducible upstream
pin and license/notice entry.
