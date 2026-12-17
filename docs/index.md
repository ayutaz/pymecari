# pymecari

pymecari is an **unofficial**, community-maintained Python binding for
[Google Mecari](https://github.com/google/mecari), which predicts the reading, pronunciation and
pitch accent of Japanese text. It is not an official Google product and is not affiliated with
Google. Mecari is Copyright Google LLC, Apache License 2.0.

```python
import pymecari

pymecari.reading("今日は良い天気です。")      # 'きょうはよいてんきです'  (model "readings")
pymecari.pronunciation("今日は良い天気です。")  # 'きょーわよいてんきです'  (model "prons")
```

- [API overview](API.md): every public function and class, with examples.
- [Reference](reference/pymecari.md): generated from the docstrings.
- [Dataset preprocessing](DATASET_PREPROCESSING.md): millions of texts, streaming, several processes.
- [Models](MODELS.md): the models, the cache and offline use.
- [Platforms](PLATFORMS.md): what is verified where (✅ verified / 🚧 being verified / ❌ not supported).

Source, issues and the README: <https://github.com/ayutaz/pymecari>.
