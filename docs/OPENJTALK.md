# Migrating a pyopenjtalk caller

This opt-in module is available in 0.6. Install pymecari
alone. A first inference needs the model, so [prepare the cache](MODELS.md)
before going offline. Keep the same text normalization and check the target
voice's symbol inventory before switching a trained model.

For display-only broad IPA, use `pymecari.to_ipa(...)` or
`pymecari.phonemes.to_ipa(...)`. It does not create Open JTalk full-context
labels or infer phonetic detail that Mecari does not provide.

Style-Bert-VITS2 callers can import
`pymecari.compat.style_bert_vits2.style_bert_vits2_features`. Pass explicit
BERT token spans in the original text. The adapter rejects a span that splits
a Mecari token and never invents a subword phone count.

```python
from pymecari.compat import pyopenjtalk as frontend

phones = frontend.g2p("今日は、東京です。", join=False)
kana = frontend.g2p("今日は、東京です。", kana=True)
assert isinstance(phones, list) and isinstance(kana, str)
```

| Request | Adapter behavior | Limits |
|---|---|---|
| Default | Phones joined with one ASCII space | Mecari `prons_pitch`, approximate rule-based vowel devoicing, no BOS/EOS |
| `join=False` | List of phones, internal `pau` where predicted | Boundaries, symbols, unknowns and pauses can differ |
| `kana=True` | Katakana pronunciation joined without spaces | Punctuation-only tokens retained. Unknown non-punctuation with no pronunciation is omitted |
| Both flags | Katakana and punctuation per Mecari token | Segmentation can differ from Open JTalk words |
| Empty or whitespace | Empty string or list | No model load |
| Native `pymecari.g2p(..., kana=True)` | List of katakana moras | Unchanged |
| `run_frontend`, `extract_fullcontext`, synthesis | Unsupported | No POS, base form, NJD or HTS label fabrication |

For example, `東京` has four mora entries in the native kana API and one
token in this adapter with the tested model. Map accents with
`map_analysis(result, include_accent=True)`. Use original character offsets
for edits and byte offsets for UTF-8 storage. Never infer a per-character
phone count by dividing token lengths. Many-to-many links and gaps require
a policy in the consuming TTS frontend.

## Preview a pronunciation dictionary

```python
from pymecari import Analyzer
from pymecari.compat.pyopenjtalk import import_user_dictionary

preview = import_user_dictionary("words.csv")
print(preview.accepted, preview.warnings)
with Analyzer("prons_pitch") as analyzer:
    print(analyzer.analyze_with("東京", dictionary=preview.dictionary).pron)
# After reviewing warnings, explicitly save to a new path if desired.
# preview.dictionary.save("migrated.tsv")
```

Use headerless UTF-8 CSV in the 15-column
[pyopenjtalk example format](https://github.com/r9y9/pyopenjtalk#user-dictionary).
Columns 1, 13 and 14 supply surface, katakana pronunciation and
accent/mora count (including flat `0/N`). Resolve duplicate surfaces manually.
The preview rejects multi-accent specifications, wrong mora counts,
invalid pronunciation, malformed rows and compiled dictionaries. Source costs,
context IDs, part of speech, inflection, lemma, orthographic reading and
chaining do not become lexical features. Use a pronunciation model for
these overrides. Keep the source dictionary and compare outputs on a held-out
set. Importing this module never installs a global dictionary.

## Comparing the two packages

With pyopenjtalk 0.4.1, its dictionary and the `prons_pitch` model already
installed, run `python scripts/ci/check_speech_frontends.py --openjtalk`.
The check compares the list and joined forms of both modes. It reports exact
string matches separately. On WSL2 Ubuntu 24.04 x86_64, Ryzen 9 5900X,
CPython 3.12.16, Mecari `651b2de` and `models-20261226`, both packages
passed the shape checks on three Japanese sentences. Joined phones matched
on two sentences and joined kana on one. These examples test migration
behavior and cannot establish accuracy.

## g2pflow and ordered reading candidates

The optional `g2pflow` bridge can consume Mecari pronunciation spans without
running a second Japanese reading engine. `convert_readings()` remains the
top-1 compatibility path. When a caller has ordered candidates from an
opt-in N-best analysis, pass one candidate list per spoken Mecari token to
`convert_readings_nbest(result, converter, candidate_readings=..., max_readings=5)`.
Candidates may be kana strings or objects exposing `pronunciation`, `pron`, or
`kana`. The bridge preserves the order supplied by the caller and lets
g2pflow bound the number of complete paths. It does not assign scores or turn
path order into confidence.

Use `convert_spans_nbest()` or `iter_spans_nbest()` when punctuation, spaces,
or silent tokens must remain in the original text. Candidate lists are indexed
by the original Mecari token order, while `ReadingSpan.start` and `.end` are
Python string offsets. A candidate that crosses a token boundary must be
split by the caller. Missing candidates, empty lists, and incomplete spans
raise an error instead of silently falling back to the top-1 result.

The adapter only guarantees conversion through the configured g2pflow kana
dictionary. It does not claim that Mecari's pronunciation is a correct human
reading, and it does not provide a calibrated confidence value.

### Alignment hand-off

`convert_spans_nbest()` preserves source-text character offsets and leaves
punctuation or silent ranges as spans with no g2pflow words. This is a text
and pronunciation alignment hand-off. It does not align audio, estimate phone
durations, or create forced-alignment timestamps. Use the returned offsets as
the input to an external CTC or forced-aligner when audio timing is required;
keep that result separate from Mecari's pronunciation and accent predictions.
