# Process Japanese text files

Start with a small UTF-8 JSONL file. Keep a stable ID on each line so you can reconnect the results to the original records.

```json
{"id": "1", "text": "人気の映画"}
{"id": "2", "text": "人気のない夜道"}
```

## Write pronunciations

```bash
pymecari preprocess input.jsonl -o first.jsonl --fields pron --on-error record
```

Check the `error` field before using the output. JSONL retains extra fields such as your ID. When exporting to CSV or TSV, check which columns will be preserved.

## Retry failed rows

```bash
pymecari preprocess first.jsonl -o retry.jsonl --fields pron --retry-errors --replace-fields --on-error record
```

The retry file contains only failed rows. Replace the corresponding records by ID. Appending the file would duplicate those rows. If a row was skipped, repair the original input and process it again.

## Resume a long job

Keep the same input, model, package version and options. If you started a job on 0.5.1, finish it there or rerun the entire input on 0.6.0. For very large files, test your memory budget and number of workers on a representative sample first.

[CLI options](API.md) · [Performance measurements](BENCHMARKS.md) · [Full file processing guide in Japanese](https://ayutaz.github.io/pymecari/ja/DATASET_PREPROCESSING/)

## Import approved corrections { #34-確認済みの訂正を辞書に追加する06 }

Check the original text and span of each reviewed correction before importing it. Test sentences where the same word should keep its original reading. See the [worked example in Japanese](https://ayutaz.github.io/pymecari/ja/DATASET_PREPROCESSING/#34-確認済みの訂正を辞書に追加する06).

## Review candidates in the 0.7 preview

Use one unique string ID per input row. For example, run
`pymecari review-dataset rows.jsonl --database review.sqlite --candidates 5`.
The SQLite file keeps review decisions between sessions. Reuse it with the same input, model, package and settings. When upgrading, keep a copy and use a new database. Review a candidate before adding it to a dictionary.

For an in-memory PyArrow RecordBatch, use `pymecari.arrow.add_analysis_columns`. See the [migration guide](MIGRATING_0_7.md) for the output and model checks.
