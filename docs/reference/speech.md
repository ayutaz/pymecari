# Speech features, mapping and phonemes

See [speech features](../API.md#speech-features-06) for an example
and [Open JTalk migration](../OPENJTALK.md) for compatibility limits.

## Speech features

::: pymecari.tts
    options:
      members: [Frontend, frontend, token_overlaps, SpeechFeatures, speech_features, StyleBertVITS2Features, style_bert_vits2_features, check_inventory]

## Open JTalk migration

::: pymecari.compat.pyopenjtalk
    options:
      members: [g2p, g2p_batch, DictionaryImport, import_user_dictionary]

## Mapping text to speech units

[Offset conventions](../API.md#offsets) explain character and byte positions.
See [the top-level API](pymecari.md) for `AnalysisMapping` and `map_analysis`.

::: pymecari.mapping
    options:
      members: [TextSpan, PhonemeMapping, MoraMapping, GapMapping, TokenMapping, AccentPhraseMapping]

## `pymecari.phonemes`

::: pymecari.phonemes

## Kana adapters

::: pymecari.compat.g2pflow
    options:
      members: [convert_readings, ReadingSpan, convert_spans, iter_spans]

## Speech model inputs

These adapters prepare inputs. For vocabulary checks and integration limits,
see [optional speech frontends](../API.md#optional-speech-frontends).

::: pymecari.compat.espnet
    options:
      members: [SequenceFeatures, frontend]

::: pymecari.compat.mecari_vv
    options:
      members: [run_pymecari_batch]

## Braille with an explicit reading

::: pymecari.tenji
    options:
      members: [TenjiReadingResult, japanese_to_tenji_with_reading]
