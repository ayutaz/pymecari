# Upgrading from 0.5.1 to 0.6.0

pymecari is an unofficial community binding for Google Mecari.

## Check automation before switching

Use `pymecari doctor` to verify the default model offline. A named `cache inspect`
now fails for missing files. Bare `cache inspect` still lists optional missing models.
`analyze --config` cannot turn off an explicit offline request. Capture stdout for
JSON and stderr for the cause and suggested action. When importing corrections,
[check span IDs and sentence counts](TRAINING.md) before comparing reports.

## Finish or restart a job

For a 0.5.1 checkpoint, keep `pymecari==0.5.1`, the original models,
dictionary and options. Append `--resume` to the original command. Preserve
the output and checkpoint together. If the run began with 0.5.0, use
`pymecari==0.5.0` and its [model versions](MODELS.md#051-output-changes).

For a new 0.6.0 run, use a separate environment and output path. Check the
installed version with `pymecari info`. Reprocess from the beginning when
the package or model changes. A new cache namespace is selected automatically.
For example, with an existing JSONL input containing a string `text` field,

```sh
pymecari preprocess input.jsonl -o output-06.jsonl --fields pron,phonemes --on-error record
```

Inspect the `error` field before downstream processing. A text containing a
lone surrogate now gets a row-level error. Use `--on-error skip` only when
dropping the failed row is acceptable. Broken JSON has a separate
`--on-input-error` policy. If a cached result is malformed, preserve the
cache for diagnosis and retry with another `--cache` path or omit that option.

## Compare outputs

- Long vowels can now use the preceding token's vowel up to a pause.
  Compare phone sequences and original-text spans together.
- The Tenji update changes whitespace candidates at node boundaries. Check
  braille output and its edit offsets on representative text.
- The default Mecari models, Tenji whitespace model and C ABI 1 minor 10
  are unchanged. The [changelog](../CHANGELOG.md) lists the source pins.

## Adopt only the features you need

1. Keep existing TSV or CSV dictionaries. For context-specific readings,
   create a separate [context dictionary](API.md#context-dependent-dictionaries-06)
   with a `.context.json` suffix. Resolve conflicts before a batch run.
   Context rules guard numeric and identifier boundaries by default.
   For deliberate substring matches set `boundary=False` on that rule.
   NFKC matching is opt-in. Keep the original file when saving in the new format.
   Use `pymecari readings inspect` on the merged dictionary and check
   [the proposed changes](API.md#review-pronunciations-before-applying-changes).
2. Follow the [correction example](DATASET_PREPROCESSING.md) to keep row IDs,
   unnormalized character spans and the reviewer's reason. Only use changed-row
   processing if the dictionary is the sole change.
3. For [pronunciation training](TRAINING.md) prepare separate training and
   validation sentences. Use `train --check` to validate JSONL, CSV, TSV or Parquet inputs before fitting. The extra tools run on Linux x86_64 (including WSL2) or aarch64.
   Inference needs no kit. A trained model is selected explicitly with
   `Analyzer("prons_pitch", model_path=...)`. Omit the path to roll back.
4. For TTS, check your model's vocabulary and token counts. The
   [Open JTalk adapter](OPENJTALK.md) preserves selected return shapes.
   Readings and word boundaries can differ.
