# Migrating from 0.4 to 0.5.0

Pin `pymecari==0.4.0` to resume a 0.4.0 job or reproduce earlier model
output. For 0.5.0, start a new checkpoint and compare a representative
sample before processing the full dataset.

On Windows x64, an earlier Arrow worker crashed during module loading.
A concurrent test also stalled on macOS ARM64 on free-threaded CPython
3.13. Both causes remain unknown. If affected, omit `--workers` on
Windows or use a GIL-enabled Python on macOS. See the
[investigation](audit/remaining-scope.md).

## Models and cache

Version 0.5.0 defaults to the `models-20261223` Mecari assets. It adds the
`tenji` analyzer model and the separate Google Tenji
`ja_tenji_whitespace.bin` asset, as well as explicit `foreign_to_kana` and
`pron_aligner` auxiliary models. Existing `.bin.xz` names and explicit older
`ModelSpec(release=...)` values remain accepted for users who need an older
cache. Raw `.bin` is preferred for a verified, read-only mapping path.

The cache namespace includes the release and project. A 0.4 checkpoint or
result cache must not be silently reused when the model digest, model kind,
dictionary, normalization settings, selected fields, or output schema differs.
Keep the old cache until the new model has been downloaded and its SHA-256
checked. `PYMECARI_OFFLINE=1` still forbids network access and reports the
missing artifact with a recovery hint.

## New Tenji stages

```python
import pymecari

with pymecari.TenjiConverter(offline=True) as converter:
    kana = converter.japanese_to_kana_for_tenji("東京の23区")
    braille = converter.japanese_to_tenji("東京の23区")
hiragana = pymecari.tenji_to_hiragana(braille.output)
```

`kana.input` is the original Japanese text and `kana.output` is the
Tenji-compatible reading. `braille.output` is Unicode Japanese braille. The
reverse conversion returns hiragana; it does not reconstruct the original
kanji or punctuation. `EditSpan` exposes both UTF-8 byte offsets and Python
code-point offsets. These are many-to-many edit spans, not a promise of
character-level alignment. `kana_to_tenji()` and `tenji_to_hiragana()` are the
model-free alternatives when the input is already kana or braille.

For reverse conversion in dataset preprocessing, 0.5.0 adds the
selected fields `tenji_hiragana` and `tenji_hiragana_edits`; these are intended
for braille input and remain separate from the forward fields `tenji_kana`,
`tenji`, `tenji_kana_edits`, and `tenji_edits`. The reverse result is hiragana
and does not restore the original kanji.

Version 0.5.0 does not silently load the foreign-script model for Tenji. Pass
an explicit model when standalone foreign-to-kana conversion is required.

## Preprocessing and recovery

The 0.4 preprocessing API remains source-compatible. Parquet/Arrow processing
retains row order, nulls, schema and metadata, and checkpoints include input
identity, model digest, selected fields and output schema. Text input may be
gzip, xz or zstd compressed; parallel processing stages the compressed stream to a
bounded temporary file before assigning byte ranges. This consumes temporary
disk space approximately equal to the decompressed input, so check free space
before starting and keep the staging directory on the intended volume.

For an interrupted job, rerun the same command with `--resume` and the same
input, model, dictionary, fields and output policy. A changed input or model is
rejected. Standard input and a stream that cannot be replayed cannot promise
mid-stream resume; use a named file for recoverable jobs. Error records retain
their file, row or batch identifier and failure reason so failed records can
be rerun without duplicating successful output.

Keep the original input files unchanged, including their order for
`--input-file`. A resume checks the digest of each file even if its size
and modification time match. For checkpoints without a digest, start a new
output and retain the old files until the new output has been verified.

The following examples use cached models and UTF-8 input. Use one sentence
per line for `sentences.txt`. The last command requires PyArrow and a previous
Parquet result with unique `id`, Unicode braille in `text`, and the generated
`tenji_hiragana` and `error` columns.

```bash
pymecari corpus sentences.txt --input-format plain --output-format mcorpus --model prons_pitch --offline -o sentences.mcorpus
pymecari tenji japanese-to-tenji "東京" --offline
pymecari preprocess first.parquet -o retry.parquet --output-format parquet --fields tenji_hiragana --model tenji --offline --retry-errors --replace-fields --on-error record
```

Only rows with a nonempty error string appear in the retry output. Replace
the matching failed rows by ID and check for remaining errors. Appending this
file to the original would duplicate records. Rows skipped during initial
processing must be recovered from the original input.

## Compatibility checklist

Before adopting 0.5.0 in a production job:

1. Run the unit and native test suites with the exact 0.5.0 wheel.
2. Download and verify all five Mecari models and the Tenji whitespace model.
3. Compare 0.5.0 with the matching official Mecari/Tenji revision on
   representative readings, pronunciations, accents, positions and braille.
4. Run a small interrupted/resumed preprocessing job and compare every output
   row, not only the first few lines.
5. Record the OS, CPU, Python build, model digests, output fields, workers,
   threads and memory limit. Version 0.5.0 has a pinned-binary 1M full-record
   equality/recovery result and a 10M stability/retained-memory result; these
   do not replace final installed-wheel and six-platform verification.

For rollback, keep the 0.4 wheel and its model cache, stop the interrupted
0.5.0 job, and resume from the last 0.4 checkpoint only with the 0.4
binary and matching input/model/cache. Do not point a 0.4 process at a 0.5
checkpoint.

## Model and corpus-output differences

The default artifacts change from `models-20261217` to `models-20261223`.
Output changes attributable to the new model are expected: for example, the
verified readings/prons result for `鉛筆を二本ください` now contains `にほん`;
the former model's `ふたほん` expectation is no longer an expected failure.
Keep the old package and model cache when reproducing a historical dataset.

The upstream mcorpus serialization also changes. A constrained pronunciation
may now appear as `今日{こんにち}` (non-pitch) or `今日(^こ!んにち)` (pitch),
rather than the older bracket-based form. Do not parse mcorpus by splitting on
`[`; use the documented structured result or the format-specific parser. The
[corpus API evidence](audit/corpus-api.md) records the tested official-CLI
comparisons. Ordinary `AnalysisResult` field names remain unchanged.

An independent Tenji reference matched 29 conversion cases and 411 structured
analysis cases. Tenji JSON analysis follows braille-specific normalization. The ordinary
official CLI plain-input normalization is not equivalent for every whitespace
or numeric symbol; these paths must not be compared without aligning their
normalization options. See the [comparison report](benchmarks/v0.5.0/official-cli-comparison-20261224.md)
for the tested scope and the independent reference coverage.
