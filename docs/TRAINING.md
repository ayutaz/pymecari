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
