---
title: Japanese readings and pronunciation in Python
description: See why 人気 can mean popularity or a human presence. Try both readings in Python, correct mistakes and explore pymecari benchmarks.
hide:
  - toc
  - navigation
---

# Japanese readings and pronunciation in Python

The same two characters, **人気**, can mean *popularity* or *a human presence*.
Which fits here?

<figure class="reading-pair">
  <img src="illustrations/ninki-hitoke.webp" width="1536" height="1024" alt="A crowd outside a cinema on the left and a deserted street at night on the right." fetchpriority="high">
  <figcaption>
    <span><ruby lang="ja">人気<rt>にんき</rt></ruby>の映画<br><small>A popular film · ninki</small></span>
    <span><ruby lang="ja">人気<rt>ひとけ</rt></ruby>のない夜道<br><small>An empty street · hitoke</small></span>
  </figcaption>
</figure>

pymecari is a community-built, unofficial Python binding for [Google Mecari](https://github.com/google/mecari).
It predicts readings, pronunciation and pitch accent, and can convert Japanese text to braille.

[Try it](#try-it){ .md-button .md-button--primary }
[See benchmarks](BENCHMARKS.md){ .md-button }

## Try it

Install with Python 3.11 or newer. The first analysis downloads the model.

```bash
pip install pymecari
```

Pass both captions to the same function. The opening syllables change with the context.

```python
import pymecari

print(pymecari.reading("人気の映画"))       # にんきのえいが
print(pymecari.reading("人気のない夜道"))   # ひとけのないよみち
```

## When the reading is wrong

Even a small change in wording can change the prediction. With pymecari 0.6.0,
`夜道に人気がない` gives `にんき` instead of `ひとけ`. A rule can target just that context.

```python
import pymecari

rule = pymecari.ContextRule("人気", "ひとけ", left="夜道に", right="がない")
dictionary = pymecari.ContextDictionary([rule])
with pymecari.Analyzer("prons_pitch") as analyzer:
    result = analyzer.analyze_with("夜道に人気がない", dictionary=dictionary)
    print(result.pron)  # よみちにひとけがない
```

[Correct more readings](API.md#forced-readings-and-user-dictionaries) · [Train on corrections](TRAINING.md)

## Which output do you need?

For `今日はいい天気です。`, the particle は is spelled *ha* but pronounced *wa*.
Both functions return text. To hear it, pass the pronunciation to a speech synthesizer.

| Goal | Function | Output |
|---|---|---|
| Add furigana | `reading` | きょうはいいてんきです |
| Prepare speech | `pronunciation` | きょーわいーてんきです |

- **Speech** — [Pitch accent](API.md#accent-information) · [piper-plus](PIPER_PLUS.md) · [Open JTalk](OPENJTALK.md)
- **Large files** — [Batch processing and recovery](DATASET_PREPROCESSING.md) · [Offline models](MODELS.md#offline-and-air-gapped-use)
- **Examples** — [Quickstart notebook](../examples/colab/README.md) · [Gradio app](../examples/spaces/README.md)
- **Version 0.6.0** — [Platforms](PLATFORMS.md) · [Release notes](release-notes/v0.6.0.md) · [Upgrade from 0.5.1](MIGRATING_0_6.md)

[GitHub](https://github.com/ayutaz/pymecari) · [PyPI](https://pypi.org/project/pymecari/) · [Troubleshooting](TROUBLESHOOTING.md)

[Preview the 0.7 changes](release-notes/v0.7.0.md) and [plan an upgrade](MIGRATING_0_7.md). The examples for 0.7 require a development build.
