# Speech features, mapping and phonemes

See [speech features](../API.md#speech-features-06) for an example
and [Open JTalk migration](../OPENJTALK.md) for compatibility limits.

## Speech features

::: pymecari.tts
    options:
      members: [SpeechFeatures, speech_features]

## Open JTalk migration

::: pymecari.compat.pyopenjtalk
    options:
      members: [g2p, DictionaryImport, import_user_dictionary]

## Mapping text to speech units

[Offset conventions](../API.md#offsets) explain character and byte positions.
See [the top-level API](pymecari.md) for `AnalysisMapping` and `map_analysis`.

::: pymecari.mapping
    options:
      members: [TextSpan, PhonemeMapping, MoraMapping, GapMapping, TokenMapping, AccentPhraseMapping]

## `pymecari.phonemes`

::: pymecari.phonemes
