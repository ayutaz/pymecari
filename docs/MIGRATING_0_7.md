# Moving from 0.6 to 0.7

The 0.7 development branch keeps the single-result Python API and CLI. Use
`pymecari==0.6.0` to reproduce a 0.6 environment. Finish a resumable job with
the same package, models, options and input. Use a fresh output and sidecar
when changing versions. Keep the previous output for comparison.

## Reuse a dictionary or a cache

Keep your existing TSV user dictionary. With the same model, you can also
reuse its downloaded files offline. The SQLite file passed to `--cache`
separates results by package version, native build and settings. Expect the
first run after an upgrade to compute fresh results.

A checkpoint belongs to the run that created it. If `--resume` reports a
version mismatch, switch back to the original environment to finish the job.
To start over with 0.7, choose a new output path and omit `--resume`.

## Select an API

| Need | API | Output |
|---|---|---|
| Usual pronunciation | `Analyzer.analyze(text)` | One analysis |
| Alternate paths | `Analyzer.analyze_nbest(text, k=5)` | Ranked candidates, including paths with the same reading |
| Review a disagreement | `Analyzer.analyze_ambiguity(text, k=5)` | Candidate differences with Python string offsets |
| Inspect an artifact | `pymecari.validate_model(path)` | File hash, origin information and structural checks |
| Keep decisions on disk | `pymecari review-dataset` | SQLite sidecar, optional JSONL export |
| Enrich one batch | `pymecari.arrow.add_analysis_columns` | Arrow record batch, requires PyArrow |

```bash
pymecari nbest -k 5 "目下の課題です。"
pymecari ambiguity -k 5 "目下の課題です。"
pymecari review-dataset rows.jsonl --database review.sqlite --candidates 5
```

Use UTF-8 JSON Lines with a unique string `id` and a `text` field. See the
[dataset guide](DATASET_PREPROCESSING.md) for Parquet, recovery and exporting
review decisions. Review scores within one input and model only. A top path
can be wrong even when every returned candidate agrees. Keep labelled test
examples out of dictionaries and training.

## Native libraries and custom models

The C ABI retains major 1. Minor 11 adds structural validation and minor 12
adds bounded candidate output. Remove an old `PYMECARI_NATIVE_LIB` override
when trying those calls. Install matching native and Python code together.
The new loader can reject inputs accepted by an older build. Back up custom
models and check their provenance, size, SHA-256 and structural validation
before changing the inference environment. See [models](MODELS.md).

The [native optimization](benchmarks/v0.7.0-perf.md#native-feature-reuse)
reuses features within one sentence. It needs no model update, training,
GPU or new flag. It works even when the Python result cache is disabled.

## Corrections and additional training

Reading rules remain opt-in. Re-run [profile checks](API.md) before applying a
profile to a whole corpus. Check the escaped HTML and restricted SSML formats
in the [ruby reference](reference/ruby.md) before accepting annotated text.

Training is optional and uses separate tools. Use a fresh directory per run,
freeze train, development and holdout files, and evaluate both the changed
words and unaffected controls. `--initial-model` loads compatible weights.
Exact resumption of an optimizer is unavailable. For a development build,
supply verified tools explicitly until the matching kit is published.
See [training](TRAINING.md) and the [candidate audit](audit/v070.md).
