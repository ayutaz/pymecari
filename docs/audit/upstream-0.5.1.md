# 0.5.1 upstream comparison

Local verification on 2026-12-29 JST used WSL2 Linux x86_64, AMD Ryzen 9
5900X, CPython 3.12.16, clang 18.1.3 and the opt build. The separate Tenji
reference used clang 22 and libc++ 22. These measurements cover the release
candidate on this machine. For package validation see [platforms](../PLATFORMS.md).

## Source and model selection

The binding uses Mecari `651b2de` and eleven [patches](../../patches/README.md).
Mecari `models-20261226` points to `f4c4817`. Later commits add dictionary
input checks, mcorpus validation and a PronAligner lookup change.
Full lexicon payload validation is optional upstream. Tenji `26ff4c9` adds
kanji decimals after `models-20261227` at `18dbfae`. Its standalone build
resolves Mecari `b5e9c94`. Six of the eight raw model digests changed.
The pron aligner and foreign-to-kana artifacts retained their digests.

## Output checks

- Compared the Python binding with the CLI built from the same patched source.
  All five models matched the applicable metrics on 411 units per model.
  Four constrained output modes matched on 409, 777, 410 and 778 lines for
  readings, readings with pitch, pronunciations and pronunciations with pitch.
  See the [comparison method](../benchmarks/v0.5.0/official-cli-comparison-20261224.md)
  for unit selection and the limits of the Tenji CLI normalization path.
- The independent [Tenji comparison](../../scripts/compare_tenji.py)
  matched all 33 conversion cases (5 kana, 4 reverse, 12 Japanese to kana,
  12 Japanese to braille) including edit records. The separate analyzer
  comparison matched 411 units including original and normalized UTF-8 byte
  positions, surfaces, pronunciation parts and accent flags.
- For the same Japanese-to-kana and Japanese-to-braille calls on 383 nonblank
  golden texts plus seven numeric probes, changing only the whitespace model
  changed 23 output pairs. Changing only Mecari's Tenji model changed 12.
  Changing both changed 27. The baseline here uses the **new** native library
  with both previous models. On the 383 texts alone, 26 output pairs differed
  between the 0.5.0 Linux wheel and the new build with their own models.
- The [changelog](../../CHANGELOG.md) records the golden differences.
  各務原 improved in the tested context. The 目下 regression follows the
  model file across both native builds. The phrase break in 東京へ行きます
  needs contextual judgment. Output differences do not measure accuracy.

## Regression reports

- Mecari `651b2de` rejected U+200D U+3000 U+88F9 in the four reading and
  pronunciation models. The previous engine accepted the reduced input with
  either model release. Patch 0015 keeps whitespace expansion from moving a
  fallback node across invalid boundaries. The reduced input and seeded
  random suite pass on the patched build.
- To reproduce the upstream reading change, use `mecari_readings.bin`
  and input 目下の課題は人手不足だ。 The earlier model reads 目下 as
  もっか. The new one splits it into もく and か.
  See the [span override](../MODELS.md#051-output-changes).

## PronAligner spot check

Compared the 0.5.0 Linux wheel library and the candidate opt library using
the same Python wrapper and identical aligner model. Eight robust alignment
results matched (東京, 百円, 今日, 日本語, two readings of 一日, 明日, 五月).
Five alternating runs of 4,000 calls each gave median times of 212.94 ms
and 202.92 ms respectively. The timings varied substantially during concurrent
builds and the compiler environments differ. No speedup is inferred.
