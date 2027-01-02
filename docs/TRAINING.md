# Adapt pronunciation to your text

Start with a [context rule](index.md#when-the-reading-is-wrong) for a specific phrase. If you have many reviewed corrections, you can train a separate model. The default model stays unchanged.

## Prepare reviewed examples

Use UTF-8 JSONL, CSV, TSV or Parquet. Each correction needs the text, an exact span and a reviewed pronunciation. For example, 目下 means “current” in this sentence.

```json
{"id":"t1","text":"目下の問題を解く。","start":0,"end":2,"surface":"目下","pron":"もっか","approved":true,"reason":"current"}
```

Keep the training, development and final evaluation sentences separate. Check the input before training.

```bash
pymecari train --train train.jsonl --dev dev.jsonl --check
```

## Train and evaluate

The training tools run on Linux x86_64, including WSL2, and Linux aarch64. Set `KIT` to the matching verified tool archive. The inference wheel does not contain the training tools.

```bash
pymecari train --tools "$KIT" --train train.jsonl --dev dev.jsonl --output my-run --keep-unquantized
```

Compare the original, trained and quantized models on held-out text. Include sentences without the target words and check for unexpected changes in both pronunciation and accent phrases.

[Measured effects](benchmarks/v0.6.0.md) · [Detailed training instructions in Japanese](https://ayutaz.github.io/pymecari/ja/TRAINING/)

## Evaluate changes in the 0.7 preview

Use `pymecari readings report my-run/report.json` to review a completed run.
For each development or holdout split the report compares the original model
with the floating-point model, the original with fixed8, and the float model
with fixed8. This separates the effect of quantization.

- **Boundary** counts sentences where the character spans of accent phrases changed.
- **Nucleus** counts a different known accent type on a phrase with the same span
  and pronunciation. **Nucleus only** requires every span and pronunciation
  in the sentence to stay the same. The counts can overlap.
- **Availability** records a switch between a known and missing accent.
  A flat accent (`0`) is known.
- **Outside** excludes sentences containing any literal training surface.
  This is a check for side effects, not a test of unseen vocabulary.

Each sentence counts once for changes. Every labelled correction counts once
for accuracy. For nucleus gains and losses both models must match the
annotated pronunciation and phrase boundaries. Check the unscored count too.
A change without a reference label says nothing about correctness.

### Compare the same sentences against reference labels

From a repository checkout, point `JSUT` at the local
[jsut-label](https://github.com/sarulab-speech/jsut-label/tree/1978271ca6212e1ea742da8f149160f5679e8971)
checkout. The script checks both input hashes and runs offline.

```bash
python benchmarks/eval_accent_changes.py --train train.jsonl \
  --candidate my-run/candidate.bin --jsut-dir "$JSUT" > accent.json
```

The default baseline is the cached standard `prons_pitch`. To isolate accent
training, pass `--base pronunciation-only/candidate.bin` from a matching run
without accent labels. For a change count without accuracy, replace
`--jsut-dir "$JSUT"` with `--regression rows.jsonl`. Each line needs a unique
string `id` and a `text`. Use opaque IDs since the output includes changed IDs.
[See the paired comparison](benchmarks/v0.7.0.md#accent-training-comparison)
and the [migration guide](MIGRATING_0_7.md).
