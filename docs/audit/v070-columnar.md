# v0.7 columnar, CPU budget and Datasets audit

This note covers B03, B05 and B09. It records the implementation and the
small, reproducible checks that were possible without making PyArrow a core
dependency.

## B03 Arrow RecordBatch boundary

`pymecari.arrow.add_analysis_columns` accepts one `pyarrow.RecordBatch` and
returns a batch with selected analysis fields appended. Supported fields are
`pron`, `normalized_text`, `accent_phrases`, `phonemes`, `prosody` and `tokens`.
The input text column is read once for that batch. Null text rows are retained
as null and are not sent to Mecari. Existing columns are never overwritten.
The helper imports PyArrow lazily and does not claim zero-copy output. It limits
Python materialisation to one bounded batch and builds only selected output
columns.

The unit test `tests/unit/test_arrow_api.py` covers nulls, order, duplicate
columns, unsupported fields and non-RecordBatch input. The test passed with
PyArrow 27.0.0. The example `examples/arrow_frames.py` now uses the same helper
as the public example path.

## B05 CPU budget

The existing `_cpu` implementation remains the source of truth. It combines
process affinity, cgroup v1/v2 CPU quota and `PYMECARI_NUM_THREADS`, then uses
`plan_workers` to avoid accidental oversubscription for `preprocess --workers
auto`. Existing tests cover nested cgroups, malformed quota files, affinity
caps and worker/thread plans. No second CPU planner was added.

## B09 Hugging Face Datasets

`examples/hf_datasets.py` keeps the optional `datasets` dependency outside the
package. Each worker creates its own Analyzer and passes the thread count and
model digest through `fn_kwargs`. The example now keeps `pymecari` and native
Analyzer imports out of the transform's module globals. This prevents ctypes
state from entering the Datasets transform fingerprint.

On Windows 11 x64 with CPython 3.12.13, `datasets` 5.2.0 and PyArrow 27.0.0,
the released 0.6.0 native DLL and offline verified model cache were used for a
four-row `--pron-only --num-proc 2` smoke. All four rows were written to a
Parquet output and no random-fingerprint warning was emitted. This is a smoke
test, not a large-corpus throughput claim. The existing WSL large-corpus
results remain in `docs/DATASET_PREPROCESSING.md`.

The hosted Hugging Face service and a distributed cluster were not tested.
`num_proc` remains an optional Datasets feature, while `pymecari preprocess`
remains the checkpointed and dependency-light path for large jobs.
