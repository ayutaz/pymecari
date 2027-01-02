# Ruby and SSML input/output

`pymecari` can export a result as HTML ruby and can import a deliberately small
markup subset into the existing `ReadingOverride` path. The conversion uses
Python `str` offsets, then `Analyzer.analyze_with()` performs the same span and
pronunciation validation used by dictionaries and explicit overrides.

```python
from pymecari import Analyzer, analyze_ruby, analyze_ssml, parse_ruby, to_reading_text, to_ruby

with Analyzer("readings") as analyzer:
    result = analyzer.analyze("今日は東京です")
    ruby = to_ruby(result)
    plain_reading = to_reading_text(result)

    parsed = parse_ruby("今日は<ruby><rb>東京</rb><rt>とうきょう</rt></ruby>です")
    constrained = analyzer.analyze_with(parsed.text, parsed.overrides)
    constrained = analyze_ruby(analyzer, ruby)
    constrained_ssml = analyze_ssml(
        analyzer,
        '<speak>今日は<sub alias="とうきょう">東京</sub>です</speak>',
    )
```

`to_ruby()` escapes `&`, `<` and `>` and keeps all source whitespace. Tokens
without a pronunciation remain plain text. `parse_ruby()` accepts only
`ruby`, `rb`, `rt` and `rp`, and rejects unknown tags, nested ruby and a base
that follows its reading. `parse_ssml()` accepts `speak`, `sub alias` and
`phoneme alphabet="x-mecari" ph`. It rejects timing, breaks, voices, prosody
and other speech controls. The supported `phoneme` value is Mecari hiragana,
not IPA or an audio-engine-specific symbol set.

The returned `MarkupOverrides.text` is the text after markup is removed, and
`MarkupOverrides.overrides` contains non-overlapping `ReadingOverride` spans.
Malformed entities, unsupported tags, empty spans and invalid pronunciations
raise `ValueError`. Newline handling remains the same as `analyze_with()`.

Ruby and SSML do not contain or infer audio timing. For subtitles, keep the
original cue start/end timestamps in the subtitle format and transform only
the cue text with `to_ruby()` or `to_reading_text()`.

::: pymecari.ruby
    options:
      members: [MarkupOverrides, parse_ruby, parse_ssml, to_reading_text, to_ruby, analyze_ruby, analyze_ssml]
