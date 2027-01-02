# pymecari

[English](https://github.com/ayutaz/pymecari/blob/main/README.md) · [日本語](https://github.com/ayutaz/pymecari/blob/main/README_ja.md) · [Documentation](https://ayutaz.github.io/pymecari/) · [Examples](https://github.com/ayutaz/pymecari/tree/main/examples/)

[![PyPI](https://img.shields.io/pypi/v/pymecari?label=PyPI)](https://pypi.org/project/pymecari/)
[![CI](https://github.com/ayutaz/pymecari/actions/workflows/ci.yml/badge.svg?branch=main&event=push)](https://github.com/ayutaz/pymecari/actions/workflows/ci.yml?query=branch%3Amain+event%3Apush)
[![Build wheels](https://github.com/ayutaz/pymecari/actions/workflows/build-wheels.yml/badge.svg?branch=main&event=push)](https://github.com/ayutaz/pymecari/actions/workflows/build-wheels.yml?query=branch%3Amain+event%3Apush)

Get the **reading, pronunciation and pitch accent** of Japanese text in Python. In 「今日はいい天気です」, the written reading of 「今日は」 is **きょうは**, while the spoken form is **きょーわ**.

pymecari is an unofficial, community-maintained binding for [Google Mecari](https://github.com/google/mecari).

## Try it

Use Python 3.11 or later on Linux, macOS or Windows.

```bash
pip install pymecari
```

```python
import pymecari

text = "今日はいい天気です。"
print(pymecari.reading(text))        # きょうはいいてんきです
print(pymecari.pronunciation(text))  # きょーわいーてんきです
```

The first call downloads the required model and verifies its SHA-256. Later calls reuse the cached file. [Offline setup](https://github.com/ayutaz/pymecari/blob/main/docs/MODELS.md#offline-and-air-gapped-use)

## Find the pitch accent

Use `accent` to inspect each accent phrase in a sentence.

```python
import pymecari

for phrase in pymecari.accent("東京都に行きました。"):
    print(phrase.text, phrase.pron, phrase.accent_type)
# 東京都に とーきょーとに 3
# 行きました いきました 3
```

Here `3` means the pitch drops after the third mora. `0` indicates a flat accent. `None` means accent information is unavailable.

## Process a file

For a text file with one sentence per line, save pronunciations and accents in input order.

```bash
pymecari preprocess corpus.txt -o out.jsonl --fields pron,accent
```

Each line in `out.jsonl` contains `text`, `pron` and `accent_phrases`.
To resume after an interruption, repeat the command with `--resume`. [Batch processing and Parquet](https://github.com/ayutaz/pymecari/blob/main/docs/DATASET_PREPROCESSING.md)

## Compare readings (0.7 preview)

With the 0.7 development build, inspect other possible readings before editing a dictionary. The path score is uncalibrated. Keep using `Analyzer.analyze()` for the usual single result.

```python
from pymecari import Analyzer

with Analyzer("prons_pitch") as analyzer:
    for candidate in analyzer.analyze_nbest("目下の課題です。", k=3):
        print(candidate.rank, candidate.pron)
```

The 0.7 preview also reuses calculations within a sentence. You can use this CPU optimization with your existing code and models.

## What else can I do?

| Task | Start here |
|---|---|
| Check the installation and cached model offline | [`pymecari doctor`](https://github.com/ayutaz/pymecari/blob/main/docs/API.md#model-cache-management) |
| Correct a reading in context | [Reading overrides and dictionaries](https://github.com/ayutaz/pymecari/blob/main/docs/API.md#forced-readings-and-user-dictionaries) |
| Switch between decimal and currency readings | [Reading profiles](https://github.com/ayutaz/pymecari/blob/main/examples/term_profiles.py) |
| Prepare input for speech synthesis | [`speech_features`](https://github.com/ayutaz/pymecari/blob/main/docs/API.md#speech-features-06) |
| Convert Japanese to braille | [`TenjiConverter`](https://github.com/ayutaz/pymecari/blob/main/docs/API.md#tenji-conversion) |
| Move from pyopenjtalk | [G2P and dictionary import](https://github.com/ayutaz/pymecari/blob/main/docs/OPENJTALK.md) |
| Find possible misreadings and review corrections locally | [Reading profiles and offline editor](https://github.com/ayutaz/pymecari/blob/main/docs/API.md#review-pronunciations-before-applying-changes) |
| Move verified models to an offline machine | [Cache export and import](https://github.com/ayutaz/pymecari/blob/main/docs/API.md#model-cache-management) |
| Adapt pronunciation with my own examples | [Optional training kit for Linux x86_64, WSL2 or aarch64](https://github.com/ayutaz/pymecari/blob/main/docs/TRAINING.md) |

The models target standard Japanese as spoken in Tokyo. They do not provide parts of speech or lemmas.

**Upgrading to 0.6?** Phoneme mapping and braille output can change. Finish existing 0.5.1 jobs with `pymecari==0.5.1`. [Migration guide](https://github.com/ayutaz/pymecari/blob/main/docs/MIGRATING_0_6.md)

[API](https://github.com/ayutaz/pymecari/blob/main/docs/API.md) · [Examples](https://github.com/ayutaz/pymecari/tree/main/examples/) · [Platforms](https://github.com/ayutaz/pymecari/blob/main/docs/PLATFORMS.md) · [Troubleshooting](https://github.com/ayutaz/pymecari/blob/main/docs/TROUBLESHOOTING.md) · [Changelog](https://github.com/ayutaz/pymecari/blob/main/CHANGELOG.md) · [Contributing](https://github.com/ayutaz/pymecari/blob/main/CONTRIBUTING.md)

## License

pymecari is an independent project under the [Apache License 2.0](https://github.com/ayutaz/pymecari/blob/main/LICENSE). It is not affiliated with Google.
[Mecari](https://github.com/google/mecari) / [Tenji](https://github.com/google/tenji) — Copyright Google LLC, Apache License 2.0.
[Third-party notices](https://github.com/ayutaz/pymecari/blob/main/THIRD_PARTY_NOTICES.md)
