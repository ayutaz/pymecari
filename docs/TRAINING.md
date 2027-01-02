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

Keep a copy of the original model and compare unchanged sentences as well as corrected words. Use separate sentences for tuning and final evaluation. Compare quantized and unquantized output on both pronunciation and accent phrases. Install the training tools separately on Linux x86-64 or arm64. On Windows, use WSL2. The inference package requires no training tools. See the [migration guide](MIGRATING_0_7.md).
