---
title: Japanese reading accuracy and processing speed
description: Compare sentence pronunciation, target word readings and batch processing speed. See the test sets and where the results apply.
hide:
  - toc
---

# How accurate and fast is pymecari?

A furigana tool needs the reading of a specific word. A speech synthesizer needs the pronunciation of the entire sentence. The two tests below measure different things.

## How often was the prediction correct?

| What matched | Correct / total | Rate |
|---|---:|---:|
| Full pronunciation on JVS | 2,801 / 3,000 | 93.4% |
| Target word on Parakeet | 13,169 / 13,536 | 97.3% |

These results come from the 0.6 development build. The test sets differ, so comparing the two percentages directly would be misleading.

[Compare systems on the same inputs](benchmarks/v0.6.0.md#comparisons)

## Can I fix a reading?

Eight unseen sentences contained either 人気 or 目下. The chart counts sentences in which the target word was read correctly.

<figure class="score-figure">
  <figcaption>Correct readings out of eight</figcaption>
  <div><span>Default</span><i aria-hidden="true" style="--hits:5"></i><strong>5/8</strong></div>
  <div><span>Context rules</span><i aria-hidden="true" style="--hits:6"></i><strong>6/8</strong></div>
  <div><span>Fine-tuned</span><i aria-hidden="true" style="--hits:8"></i><strong>8/8</strong></div>
</figure>

A context rule fixed one error. Training fixed all three on these two words. The sample is too small to predict performance on other words.

[Try a rule](index.md#when-the-reading-is-wrong) · [See how training works](TRAINING.md)

## How long does one million lines take?

Writing pronunciations for one million distinct Japanese Wikipedia sentences took **about 4 minutes 40 seconds**, or **3,571 sentences per second**. This measures batch throughput. The latency of an individual request will differ.

Two processes used five threads each, in batches of 512. Tests ran on Windows 11 with a Ryzen 9 5900X and Python 3.12.13. The models were `prons` for pronunciation and `readings` for reading.

[Raw measurements](benchmarks/v0.6.0/million.json) · [Speed and memory](benchmarks/v0.6.0.md#speed) · [Process a file](DATASET_PREPROCESSING.md)

## Earlier measurements

[0.6 results](benchmarks/v0.6.0.md) · [0.5 tests](benchmarks/v0.5.0.md) · [0.4 tests](benchmarks/2026-12-22/README.md)

[Full historical tables in Japanese](https://ayutaz.github.io/pymecari/ja/BENCHMARKS/)

## Memory and earlier model versions

### Model loading and memory { #モデルの読み込みとメモリ }

Model loading is a one-time cost if you reuse the analyzer. See the [startup and memory measurements](https://ayutaz.github.io/pymecari/ja/BENCHMARKS/#モデルの読み込みとメモリ) for the full breakdown in Japanese.

### Free-threaded Python { #free-threaded-python313t314t315tの性能 }

[Compare thread counts and Python versions](https://ayutaz.github.io/pymecari/ja/BENCHMARKS/#free-threaded-python313t314t315tの性能) in the original Japanese tables.

### Earlier model releases { #モデルのリリース間の比較models-20261212--models-20261217 }

[Compare the December 12 and December 17 models](https://ayutaz.github.io/pymecari/ja/BENCHMARKS/#モデルのリリース間の比較models-20261212--models-20261217) in Japanese.

## What the development measurements cover

[CPU throughput](benchmarks/v0.7.0-perf.md#native-feature-reuse) and [reading quality](benchmarks/v0.7.0.md#quality-trials) were measured separately. The 0.7 figures describe development builds.
