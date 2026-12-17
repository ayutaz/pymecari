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
Changes per version: [CHANGELOG](../CHANGELOG.md).

## Which page to read

Pages marked (Japanese) are written in Japanese; the others are in English.

### Using pymecari

| Page | Read it for |
|---|---|
| [API overview](API.md) | Every public function and class, with examples: results, offsets, accents, errors, forced readings, user dictionaries, auxiliary models, the `pymecari` command, environment variables |
| [Reference](reference/pymecari.md) | Signatures and docstrings, generated from the code |
| [Models](MODELS.md) | The models, download and SHA256 checks, the cache, offline use |
| [Dataset preprocessing](DATASET_PREPROCESSING.md) (Japanese) | Millions of texts: which API, streaming, `pymecari preprocess`, several processes, HPC, Hugging Face Datasets |
| [piper-plus](PIPER_PLUS.md) (Japanese) | Phonemes and prosody symbols for piper-plus |
| [Platforms](PLATFORMS.md) | What is verified where (✅ verified / 🚧 being verified / ❌ not supported) |
| [Troubleshooting](TROUBLESHOOTING.md) | Symptom → cause → fix |

### Performance

| Page | Read it for |
|---|---|
| [Benchmarks](BENCHMARKS.md) (Japanese) | Speed, memory and accuracy compared with other libraries, and how they are measured |
| [Memory](MEMORY_OPTIMIZATION.md) (Japanese) | Memory-mapped model loading: how it works, how safe it is, measurements |
| [Profile](PERFORMANCE_PROFILE.md) (Japanese) | Detailed measurements behind each optimization (threads, stages, perf, sanitizers) |
| [Plan](PERFORMANCE_PLAN.md) (Japanese) | The performance and large-scale work: task list and status |

### Contributing and internals

| Page | Read it for |
|---|---|
| [Building](BUILDING.md) | Building the native library and wheels from source |
| [Architecture](ARCHITECTURE.md) | How the package, the C ABI and the native engine fit together |
| [Roadmap](ROADMAP.md) (Japanese) | Design decisions and what is next |
| [Releasing](RELEASING.md) | How a version is published (maintainers) |
| [Python API contract](design/python_api_contract.md) | The internal contract between modules |
| [Accent semantics](design/accent_semantics.md) (Japanese) | How accent phrases are built from the native output |
| [Windows notes](design/windows.md) (Japanese) | How the Windows build was made to work |
