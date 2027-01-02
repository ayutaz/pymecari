# pymecari

Get readings, pronunciations, pitch accents and braille for Japanese text.
pymecari is an unofficial community binding for [Google Mecari](https://github.com/google/mecari).

```bash
pip install pymecari
```

```python
import pymecari

print(pymecari.reading("今日はいい天気です。"))        # きょうはいいてんきです
print(pymecari.pronunciation("今日はいい天気です。"))  # きょーわいーてんきです
```

The first analysis downloads a model. See [offline setup](MODELS.md#offline-and-air-gapped-use)
or try the [quickstart notebook](../examples/colab/README.md).

## Choose a task

| Task | Guide |
|---|---|
| Inspect tokens, accents or braille | [Python and command-line API](API.md) |
| Correct readings in context | [Overrides and dictionaries](API.md#forced-readings-and-user-dictionaries) |
| Review proposed changes offline | [Local review and approval](API.md#review-pronunciations-before-applying-changes) |
| Move models to an offline machine | [Cache export and import](API.md#model-cache-management) |
| Prepare speech inputs | [Phone alignment and pitch](reference/speech.md), [piper-plus](PIPER_PLUS.md) (Japanese) |
| Move from pyopenjtalk | [G2P and dictionary import](OPENJTALK.md) |
| Process a corpus in batches | [Preprocessing](DATASET_PREPROCESSING.md) (Japanese), [Hugging Face Datasets example](../examples/hf_datasets.py) |
| Adapt a pronunciation model | [Training kit for Linux x86_64, WSL2 and aarch64](TRAINING.md) (Japanese) |
| Try an interactive app | [Gradio Space example](../examples/spaces/README.md) |

The notebook and demo were tested locally. Hosted execution remains unverified.
<!-- TODO(verify): Run the notebook on Colab and test the hosted Space. -->

## Previewing 0.7

See the [migration guide](MIGRATING_0_7.md) for alternative readings, model
validation, SQLite review and Arrow batches. Finish existing 0.6 jobs with
the version that wrote their checkpoints. The [measurements](benchmarks/v0.7.0.md)
and [verification record](audit/v070.md) apply to development builds.

The preview reuses calculations within a sentence automatically.
The [CPU comparison](benchmarks/v0.7.0-perf.md#native-feature-reuse) measures
two local builds on the same machine. Release-wheel results are pending.

## Upgrading from 0.5.1

Phoneme mapping and braille output can change. Finish existing jobs with
`pymecari==0.5.1`. See the [migration guide](MIGRATING_0_6.md),
[release notes](release-notes/v0.6.0.md) and [tested platforms](PLATFORMS.md).

[Source](https://github.com/ayutaz/pymecari) · [Report an issue](https://github.com/ayutaz/pymecari/issues) · [Changelog](../CHANGELOG.md) · [Contributing](../CONTRIBUTING.md)
