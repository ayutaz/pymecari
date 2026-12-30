# pymecari

pymecari is an **unofficial**, community-maintained Python binding for
[Google Mecari](https://github.com/google/mecari), which predicts the reading, pronunciation and
pitch accent of Japanese text. It is not an official Google product and is not affiliated with
Google. Mecari is Copyright Google LLC, Apache License 2.0.

```bash
pip install pymecari
```

```python
import pymecari

pymecari.reading("今日は良い天気です。")      # 'きょうはよいてんきです'  (model "readings")
pymecari.pronunciation("今日は良い天気です。")  # 'きょーわよいてんきです'  (model "prons")
```

Source, issues and the README: <https://github.com/ayutaz/pymecari>.
Notebook and demo sources: the [Colab quickstart](https://colab.research.google.com/github/ayutaz/pymecari/blob/main/examples/colab/pymecari_quickstart.ipynb)
(🚧 not yet run on Colab) or the [Hugging Face Spaces demo](../examples/spaces/) (files for a Gradio Space; 🚧 not yet deployed).
Changes per version: [CHANGELOG](../CHANGELOG.md). Plans and open work: [GitHub issues](https://github.com/ayutaz/pymecari/issues).

## Upgrading to 0.6.0

Phoneme mapping and braille output can change. Finish existing 0.5.1 jobs
with `pymecari==0.5.1`. See the [migration guide](MIGRATING_0_6.md) for
reprocessing, context rules, streaming errors and optional pronunciation training.

## Upgrading to 0.5.0

Version 0.5.0 adds Japanese Braille conversion, selected output fields and
corpus conversion. Model updates can change readings and pitch accents.
See the [migration guide](MIGRATING_0_5.md), [input/output matrix](audit/dataset-matrix.md)
and [verification status](audit/remaining-scope.md).

## Which page to read

The tables below indicate which guides are in Japanese.

### Using pymecari

| Page | Read it for |
|---|---|
| [API overview](API.md) | Every public function and class, with examples: results, offsets, accents, errors, forced readings, user dictionaries, auxiliary models, the `pymecari` command, environment variables |
| [0.6.0 release notes](release-notes/v0.6.0.md) | Output changes, migration and rollback |
| [Open JTalk migration](OPENJTALK.md) | G2P arguments, dictionary import and differences in results |
| [Mapping](reference/mapping.md) and [speech features](reference/speech.md) | Trace offsets and prepare speech inputs |
| [Pronunciation training](TRAINING.md) (Japanese) | Validate corrections and train a separate model |
| [Reference](reference/pymecari.md) | Signatures and docstrings, generated from the code |
| [Usage patterns](USE_CASES.md) | Dataset, streaming and interactive starting points with their verification limits |
| [Models](MODELS.md) | The models, download and SHA256 checks, the cache, offline use |
| [Dataset preprocessing](DATASET_PREPROCESSING.md) (Japanese) | Millions of texts: which API, streaming, `pymecari preprocess`, several processes, HPC, Hugging Face Datasets |
| [piper-plus](PIPER_PLUS.md) (Japanese) | Phonemes and prosody symbols for piper-plus |
| [Platforms](PLATFORMS.md) | What is verified where (✅ verified / 🚧 being verified / ❌ not supported) |
| [Troubleshooting](TROUBLESHOOTING.md) | Symptom → cause → fix |

### Performance

| Page | Read it for |
|---|---|
| [0.6 measurements](benchmarks/v0.6.0.md) (Japanese) | Pronunciation evaluation and controls |
| [Benchmarks](BENCHMARKS.md) (Japanese) | Speed, memory and accuracy compared with other libraries; thread scaling, model loading, large datasets the historical optimizations and v0.4.0 candidate comparisons; how everything is measured |

### Contributing and internals

| Page | Read it for |
|---|---|
| [Building](BUILDING.md) | Building the native library and wheels from source |
| [Architecture](ARCHITECTURE.md) | Design decisions; how the package, the C ABI, the native engine and model loading fit together; accent phrases; notes for other-language bindings |
| [0.6 audit](audit/v060.md) (Japanese) | Candidate results and remaining release checks |
| [Releasing](RELEASING.md) | How a version is published (maintainers) |
| [Python API contract](design/python_api_contract.md) | The internal contract between modules |
