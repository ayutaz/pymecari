# Upstream parity ledger: Google Tenji and Mecari

This is an audit of the fixed Tenji source used for the v0.5 integration work
and of the pymecari tree at the time of the audit. It records source facts and
integration decisions; it does not claim a feature is shipped until an installed
wheel and the corresponding native tests exercise it.

## Fixed references

| Component | Revision used for this audit | Evidence and consequence |
| --- | --- | --- |
| `google/tenji` | `18dbfae69ce89557cf8c4c9a14490e8ce2849590` (`main`, 2026-12-23) | `.cache/v050/tenji`; source contains the C++ converter, embedded rule tables, web demo, and tests. |
| Mecari integration pin | `e6e47b6bf48fe26dff37d8eb224374674626a676` (`models-20261223` candidate) | This is the current pymecari native source at checkpoint `863d985`; the final release must retain the exact SHA in the build manifest. |
| Tenji Mecari pin | `ff0b7ea4807b7977d67d478d5ace3a0b55405b19` (`models-20261223`) | `tenji/MODULE.bazel` uses this compatible Mecari model pin. The integrated build uses one resolved native dependency graph; it must not link a second Mecari/ICU copy. |
| Tenji whitespace model | `ja_tenji_whitespace.bin`, 2,392,672 bytes, SHA-256 `8affe6b4b2e150c27d2a253635d698f6243c747f01b5fb174559274674f494ed` | Downloaded from `google/tenji` `models-20261222` and recorded in [model-assets.json](model-assets.json). |
| Mecari Tenji model | `mecari_tenji.bin`, 15,419,296 bytes, SHA-256 `bffd8bcc0a4df0cf92d6f44b0c5e5b206e4fd532e7f493dc8912e54eb28a712` | Raw asset from `models-20261223`, verified against the official manifest and exercised by the native/API comparisons below. |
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

**Historical 0.4 snapshot (superseded):** the earlier audit described
`Analyzer("tenji")` as unsupported and recorded Mecari `00416d6` with
`models-20261217`. Those statements describe the pre-integration baseline only;
they are retained here to explain the migration and are not the current parity
result below.

| Area | Current state | Evidence | v0.5 action / blocker |
| --- | --- | --- | --- |
| Five Mecari model names | Implemented and exercised, including `tenji`; raw `models-20261223` assets and auxiliary manifest entries are pinned. | `src/pymecari/models.py`, `docs/audit/model-assets.json`, Linux integration evidence. | Repeat on the final committed source and every release wheel; no claim that all platform wheels are complete yet. |
| `Analyzer(model="tenji")` | Usable for the tested analyzer scope and intentionally has no pitch-accent fields. | Independent Tenji analyzer comparison: 411 cases, 0 mismatches; `docs/audit/reference-testing.md`. | Keep Tenji output separate from readings/prons pitch APIs and retain the explicit no-pitch contract. |
| `normalize(..., for_braille=True)` | Existing Mecari normalization entry point. | `native/src/engine.cc`, `src/pymecari/_native.py` | Reuse and compare it with Tenji `NormalizeInput`; preserve trailing whitespace behavior and record edits separately. |
| Kana → Unicode Braille | Implemented through the official Tenji rule API with UTF-8 edit serialization. | 5 independent reference cases, 0 mismatches; native/API tests in the v0.5 evidence. | Keep the model-free path available in installed wheels and rerun it in the final artifact. |
| Unicode Braille → Hiragana | Implemented through the official reverse conversion API. | 4 independent reference cases, 0 mismatches; malformed UTF-8 and lifecycle tests are present. | Preserve U+0020/U+2800/U+3000 distinctions and verify the final wheel. |
| Japanese → Tenji kana | Implemented with the official model-backed converter and whitespace model. | 10 independent reference cases, 0 mismatches; actual model smoke passed. | Complete final installed-wheel and dataset-column coverage. |
| Japanese → Unicode Braille | Implemented as the official staged conversion with edits and diagnostics. | 10 independent reference cases, 0 mismatches; 29/29 total conversion cases. | Complete final installed-wheel and large-column coverage; do not claim untested inputs. |
| PronAligner for fine edits | Existing `PronAligner` is passed explicitly to the Tenji converter when requested. | Verified aligner asset and 29-case reference comparison; no hidden foreign-to-kana dependency. | Keep it optional and preserve coarse alignment when omitted. |
| Whitespace insertion | Implemented with the verified Google Tenji whitespace model and bounded diagnostics. | Model manifest plus model-backed reference comparison; native tests cover malformed model handling. | Keep the model in its separate cache namespace and verify packaged offline loading. |
| Position information | UTF-8 byte edits and validated Python code-point spans are exposed. | 29 conversion cases compare complete edit streams; `TenjiResult` tests cover boundaries and gaps. | Complete final wheel and columnar position tests. |
| Batch / iter / preprocess | Forward Tenji fields are integrated; reverse fields `tenji_hiragana` and `tenji_hiragana_edits` use a separate model-free field family. | `src/pymecari/cli.py`, `src/pymecari/_tenji_preprocess.py`, Tenji integration evidence. | Recheck on the final six installed wheels. See [10k forward recovery](../benchmarks/v0.5.0/tenji-preprocess-resume-10k-rc1.json). |
| Model-free dependency footprint | Rule-only conversion is available without Tenji model files. | `kana_to_tenji` and `tenji_to_hiragana` tests pass independently. | Keep model-free imports lazy and do not add a second ICU/Mecari graph. |
| ABI / symbol safety | Tenji symbols are added as ABI minor 5 capabilities with old-library checks. | C++ native tests: 60 passed, 3 documented skips; Python ctypes lifecycle tests pass. | Re-run exports and ABI checks on the final wheel; preserve old-library capability errors. |
| Reverse conversion fidelity | Not promised. | Official Tenji docs say inverse output is Hiragana and may choose full-width spaces. | Document non-invertibility and test only defined round trips. |

## Acceptance matrix for the Tenji P0 scope

| Required case | Official behavior to verify | Current result |
| --- | --- | --- |
| `東京の23区` four-stage example | Exact strings above and all three edit stages | Included in the 29-case independent reference comparison, 0 mismatches. |
| Model-free kana rules | Kana, long vowel, dakuten/handakuten, yōon, sokuon, ASCII/full-width spaces, Braille passthrough | 5 rule conversion cases and native/Python tests pass; final wheel rerun remains. |
| Numbers and units | Number sign, decimals, comma, units, mixed kana/numbers | Included in the model-backed reference vectors; 0 mismatches in the recorded scope. |
| Latin and punctuation | Latin span indicators, case, punctuation, URL/email contexts | Covered by the reference and upstream vectors used by the comparison driver. |
| Reverse context | Japanese/Latin/number contexts, U+3000 insertion, newline reset, non-Braille pass-through | 4 reverse conversion cases, 0 mismatches; broader final-wheel matrix remains. |
| Empty and invalid UTF-8 | Empty output; malformed UTF-8 rejected before upstream call | Native and Python validation tests pass; malformed-model fixture limits remain documented separately. |
| Japanese numerals | `五`, `十九`, `三百五十五`, `二〇二六`, `〇〇`, `〇三`, `3000本`, `3千本`, `3千3百円`, dates/times/amounts | Included in the 10 Japanese-to-kana/Tenji reference cases, 0 mismatches. |
| `は` / `へ` / `を`, `東京`, `平成` | Tenji pronunciation and whitespace follow the pinned upstream model | Actual model smoke and independent reference comparison passed for the recorded cases. |
| Coarse vs fine alignment | Optional PronAligner changes granularity only, not output text | Optional aligner path is exercised in the model-backed reference setup; broader alignment matrix remains. |
| `icu::Edits` positions | Insert/delete/replace spans use UTF-8 bytes; Python mapping remains explicit | Complete edit streams compare 29/29; Python span validation tests pass. |
| Thread lifecycle | Rule functions are safe for independent calls; converter is thread-compatible | Must serialize converter calls or give each worker a converter; no shared mutable scratch without a lock. |
| Close and model cache | Model buffers outlive converter; close is idempotent; offline cache is atomic | Existing model cache helpers need Tenji specs and concurrent-download tests. |
| Columnar / large input | Ordered output, bounded memory, checkpoint/resume, error rows | General 1M recovery equality is complete; Tenji-specific column output and multi-model memory tests remain open. |

## Integration blockers and explicit non-claims

1. The current pymecari native source is pinned to `e6e47b6` at checkpoint
   `863d985`, while Tenji's fixed module records its own Mecari model pin
   `ff0b7ea`. The local Linux graph and reference comparisons are complete for
   the recorded scope, but the final release must preserve one resolved graph,
   record the full SHAs, and rerun the wheel matrix after any pin change.
2. Tenji's model-backed converter needs ICU and aligned FlatBuffer backing.
   A normal `std::string` from XZ decompression does not by contract guarantee
   the 16-byte alignment used by Tenji's web demo. A dedicated aligned owner is
   required; it must keep model memory alive until converter destruction.
   The integrated adapter routes Mecari validation through the existing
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
5. The 29/29 conversion and 411/411 structured-reference results establish
   equality only for those fixed inputs and the tested Linux build. They do
   not establish speed, memory, independent accuracy labels, or full-platform
   support. Those require the installed-wheel and P0 compatibility/performance
   matrix.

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
