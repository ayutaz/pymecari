# v0.7.0 reading, numeric and Unicode follow-up

This note records the reading-side changes made on the `feat/v070`
branch. The standard Mecari model and the default `profile()` groups remain
unchanged.

## Implemented

- `profiles.profile(..., groups=["kana_numbers"])` creates a source-scoped
  correction for the particle `は` before a kana-written number. The following
  kana is retained as literal context, so the rule does not become a global
  `は` replacement. This is an opt-in response to the model-regression pattern
  reported in Google Mecari issue #3.
- Normalized context dictionaries keep BMP and supplementary ideographic
  variation selectors with their base character. A rule for an IVS-bearing
  ideograph now reports the complete original Python span and cannot silently
  split the selector from its base.
- Troubleshooting and API documentation describe the opt-in rule, unknown
  `*` output, and the requirement for a source-backed reading before using a
  `ReadingOverride` or `UserDictionary`.

## Verification

The focused unit suite passed with 45 tests on the Windows checkout using the
repository source tree and Python 3.12. The suite covers numeric profile
generation, source-scoped kana-number matching, normalized offsets, and an
ideographic variation selector in the original span. Ruff check, Ruff format
check, and `git diff --check` passed for the changed Python files.

The kana-number rule is not a precision claim for all phone numbers or all
Japanese numeric text. It is a reviewed, opt-in correction generated from the
caller-provided source text. Unknown or uncovered Mecari spans remain marked
unknown and are not guessed by this change.

## Replaying the upstream context cases

[Google Mecari issue 3](https://github.com/google/mecari/issues/3) illustrates
why a single substitution is unsafe. On Ubuntu 24.04 WSL2 x86_64, Ryzen 9
5900X, CPython 3.12.16, the installed 0.6.0 and `6b0a334` Linux wheels gave
the same first readings below. Run these regression checks with the pinned
`prons_pitch` model cached. Each row gives the source, the observed first
pronunciation and a distinct alternative present in the first five paths.

```python
from pymecari import Analyzer
from pymecari.profiles import profile

cases = [
    ("一人で行った。", "ひとりでおこなった", "ひとりでいった"),
    ("一人で行った調査。", "ひとりでおこなったちょーさ", "ひとりでいったちょーさ"),
    ("電話番号はさん、きゅう、よんです。", "でんわばんごーはさんきゅーよんです", "でんわばんごーわさんきゅーよんです"),
    ("公園には人気がない。", "こーえんにわにんきがない", "こーえんにわひとけがない"),
    ("この歌手は人気がない。", "このかしゅわにんきがない", "このかしゅわひとけがない"),
    ("目下の課題です。", "もくかのかだいです", "もっかのかだいです"),
]
with Analyzer("prons_pitch", offline=True) as analyzer:
    for text, baseline, alternative in cases:
        assert analyzer.analyze(text).pron == baseline
        if hasattr(analyzer, "analyze_nbest"):
            paths = analyzer.analyze_nbest(text, k=5)
            assert paths[0].pron == baseline
            assert alternative in {path.pron for path in paths}
    if hasattr(analyzer, "analyze_nbest"):
        for i in (2, 3, 4, 5):
            text, baseline, alternative = cases[i]
            rules = profile([text], groups=["kana_numbers"]) if i == 2 else profile([text])
            value = analyzer.analyze_with(text, overrides=rules.find(text))
            assert value.pron == (baseline if i == 4 else alternative)
```

The alternative is not a gold label. A speaker might mean that someone
went alone or that someone performed a task alone. The second sentence
supplies context for the latter. For the last four examples, the explicit
rules correct the phone-number particle, select the deserted-park reading,
leave the singer's popularity unchanged and correct `目下` in this phrase.
These known examples cannot establish general accuracy.
