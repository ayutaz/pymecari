# pymecari

[English](https://github.com/ayutaz/pymecari/blob/main/README.md) · [日本語](https://github.com/ayutaz/pymecari/blob/main/README_ja.md) · [Documentation](https://ayutaz.github.io/pymecari/) · [Examples](https://github.com/ayutaz/pymecari/tree/main/examples/)

[![PyPI](https://img.shields.io/pypi/v/pymecari)](https://pypi.org/project/pymecari/)
[![CI](https://github.com/ayutaz/pymecari/actions/workflows/ci.yml/badge.svg)](https://github.com/ayutaz/pymecari/actions/workflows/ci.yml)
[![Build wheels](https://github.com/ayutaz/pymecari/actions/workflows/build-wheels.yml/badge.svg)](https://github.com/ayutaz/pymecari/actions/workflows/build-wheels.yml)

Get **readings, pronunciations, pitch accents and braille** from Japanese text.
pymecari is an unofficial, community-maintained Python binding to the [Google Mecari](https://github.com/google/mecari) C++ engine.

[Migrating from pyopenjtalk](https://github.com/ayutaz/pymecari/blob/main/docs/OPENJTALK.md)

**In 0.6** you can [review corrections and reuse context rules](https://github.com/ayutaz/pymecari/blob/main/docs/DATASET_PREPROCESSING.md)
or [train a pronunciation model](https://github.com/ayutaz/pymecari/blob/main/docs/TRAINING.md) with a separate Linux x86_64
kit (including WSL2). Training is optional and leaves the default model intact.
See the [tested configurations and limitations](https://github.com/ayutaz/pymecari/blob/main/docs/audit/v060.md).

[Measured results](https://github.com/ayutaz/pymecari/blob/main/docs/benchmarks/v0.6.0.md) · On JVS nonpara kana, 0.5.1 matched 2,801 of 3,000 katakana references after punctuation removal (Windows 11 x64, Ryzen 9 5900X, Python 3.12.13, `prons`).

## Quick start

Install with Python 3.11 or later.

```bash
pip install pymecari
# uv add pymecari
```

```python
import pymecari

text = "今日はいい天気です。"
print(pymecari.reading(text))        # きょうはいいてんきです
print(pymecari.pronunciation(text))  # きょーわいーてんきです
```

Use `reading` for furigana and `pronunciation` for speech synthesis.
For 今日は, the written reading is きょうは and the spoken form is きょーわ.

On first use, pymecari downloads the required model, verifies its SHA-256 and caches it.
See [using models offline](https://github.com/ayutaz/pymecari/blob/main/docs/MODELS.md).

## Choose a task

| Task | Python API | Model |
|---|---|---|
| Get furigana | `reading(text)` | `readings` |
| Get readings with pitch accents | `analyze(text, model="readings_pitch")` | `readings_pitch` |
| Get pronunciations | `pronunciation(text)` | `prons` |
| Get accent phrases or phonemes | `accent(text)`, `g2p(text)` | `prons_pitch` |
| Convert Japanese to braille | `TenjiConverter` | `tenji` and the whitespace model |

### Inspect accent phrases

```python
import pymecari

for phrase in pymecari.accent("東京都に行きました。"):
    print(phrase.text, phrase.pron, phrase.accent_type)
# 東京都に とーきょーとに 3
# 行きました いきました 3
```

`accent_type` gives the accent nucleus position. A value of `0` means a flat accent. `None` means no accent information is available.

### Convert Japanese to braille

```python
from pymecari import TenjiConverter

with TenjiConverter() as converter:
    result = converter.japanese_to_tenji("東京の23区")
    print(result.output)  # ⠞⠒⠈⠪⠒⠎⠀⠼⠃⠉⠩
```

Use `kana_to_tenji` for kana to braille and `tenji_to_hiragana` for braille to hiragana.
Both functions work without models.

### Analyze multiple sentences

Reuse one `Analyzer` to avoid loading the same model repeatedly.

```python
from pymecari import Analyzer

with Analyzer("prons_pitch") as analyzer:
    results = analyzer.analyze_batch(["東京へ行きます。", "今日は晴れです。"])
    for result in results:
        print(result.pron)
# とーきょーえいきます
# きょーわはれです
```

Read `tokens` on each result for the original text and its pronunciation.
`start` and `end` are Python string indices. `byte_start` and `byte_end` are UTF-8 byte offsets.

## Command line

Analyze a sentence or convert it to braille from your terminal.

```bash
pymecari analyze "今日はいい天気です。"
pymecari tenji japanese-to-tenji "東京の23区"
```

Convert a text file with one sentence per line to JSONL in input order.

```bash
pymecari preprocess corpus.txt -o out.jsonl --fields pron,accent --workers 4
```

To resume an interrupted run, add `--resume` to the same command.
For Parquet or Arrow IPC, install the optional dependencies with `pip install "pymecari[parquet]"`.

[Batch processing and memory settings](https://github.com/ayutaz/pymecari/blob/main/docs/DATASET_PREPROCESSING.md) · [Retry failed rows](https://github.com/ayutaz/pymecari/blob/main/docs/MIGRATING_0_5.md#preprocessing-and-recovery)

## Compatibility and upgrades

- Wheels are available for Linux (x86_64 / aarch64), macOS (arm64 / x86_64) and Windows (x64 / arm64). See [test results by Python version](https://github.com/ayutaz/pymecari/blob/main/docs/PLATFORMS.md#python-versions).
- **0.6.0 can change phoneme mapping and braille output.** Pin `pymecari==0.5.1` to reproduce results or resume a 0.5.1 job. [Upgrade from 0.5.1](https://github.com/ayutaz/pymecari/blob/main/docs/MIGRATING_0_6.md).
- To resume a 0.5.0 job, pin `pymecari==0.5.0`. See [0.5.1 output changes](https://github.com/ayutaz/pymecari/blob/main/docs/MODELS.md#051-output-changes).
- Models target Tokyo Standard Japanese. They do not provide parts of speech or lemmas.

## Learn more

| Task | Resources |
|---|---|
| Specify readings and use dictionaries | [Reading overrides and user dictionaries](https://github.com/ayutaz/pymecari/blob/main/docs/API.md#forced-readings-and-user-dictionaries) |
| Prepare text for speech synthesis | [Phonemes and prosody](https://github.com/ayutaz/pymecari/blob/main/docs/PIPER_PLUS.md) · [Speech features](https://github.com/ayutaz/pymecari/blob/main/docs/API.md#speech-features-06) · [Use cases](https://github.com/ayutaz/pymecari/blob/main/docs/USE_CASES.md) |
| Compare models and performance | [Models](https://github.com/ayutaz/pymecari/blob/main/docs/MODELS.md) · [Benchmarks](https://github.com/ayutaz/pymecari/blob/main/docs/BENCHMARKS.md) |
| Find settings or diagnose errors | [API](https://github.com/ayutaz/pymecari/blob/main/docs/API.md) · [Troubleshooting](https://github.com/ayutaz/pymecari/blob/main/docs/TROUBLESHOOTING.md) · [Report an issue](https://github.com/ayutaz/pymecari/issues) |
| Upgrade | [Changelog](https://github.com/ayutaz/pymecari/blob/main/CHANGELOG.md) · [0.6.0 release notes](https://github.com/ayutaz/pymecari/blob/main/docs/release-notes/v0.6.0.md) · [0.5 migration guide](https://github.com/ayutaz/pymecari/blob/main/docs/MIGRATING_0_5.md) · [Downloads and checksums](https://github.com/ayutaz/pymecari/releases) |
| Contribute | [Build](https://github.com/ayutaz/pymecari/blob/main/docs/BUILDING.md) · [Architecture](https://github.com/ayutaz/pymecari/blob/main/docs/ARCHITECTURE.md) · [Contributing](https://github.com/ayutaz/pymecari/blob/main/CONTRIBUTING.md) |

## License

pymecari is distributed under the [Apache License 2.0](https://github.com/ayutaz/pymecari/blob/main/LICENSE). It is not an official Google product and is neither affiliated with nor endorsed by Google.
[Mecari](https://github.com/google/mecari) and [Tenji](https://github.com/google/tenji) are Copyright Google LLC, Apache License 2.0.
Models are downloaded at runtime and are excluded from wheels. See [third-party notices](https://github.com/ayutaz/pymecari/blob/main/THIRD_PARTY_NOTICES.md).
