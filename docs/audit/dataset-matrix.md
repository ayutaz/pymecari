# Dataset processing capability matrix

This is the v0.5.0 dataset audit for the implementation currently checked out.
It describes the combinations that were inspected in the source and unit tests;
an entry marked `not run` is not a support claim.  The matrix is deliberately
separate from benchmark results because a format combination can be correct
without being fast.

## Windows investigation at `93422ce`

Both historical dumps showed an access violation at the same offset in
`ntdll.dll` during module loading. PyArrow, pandas extensions and
`_zoneinfo.pyd` were present in both module lists. The second dump had
no `mecari_capi.dll` in its loaded or unloaded module list. This limits
what can be attributed to native inference. It does not identify the
component responsible for the invalid heap access.

A control on Windows 11 x64 (Ryzen 9 5900X, CPython 3.12.13, PyArrow 27.0.0,
pandas 3.1.2) started 24 fresh interpreters without importing pymecari.
The native library was absent before and after the test. In 12 processes,
the first array conversion loaded `_zoneinfo`. In the other 12, importing
`zoneinfo` first had already loaded the extension. All 24 exited normally.
The control did not exercise a full worker or reproduce the fault.

Windows workers now initialize Arrow conversion before analysis for
columnar input as well as output. A local check of the PR wheel used
801-row Arrow IPC input, all five output formats and 1, 2, 4 and 8 workers
without pandas or the debug allocator. On the third invocation all
comparisons reported success but the probe process exited unsuccessfully.
The numeric status was not captured. Two repeats with explicit exit-code
capture both returned zero. This does not establish a recurrence of the
historical access violation. The anomalous invocation is excluded from
the successful results.

On the [develop wheel](windows-93422ce.json) the first local run without
pandas used reduced process priority under heavy CPU load. Seven matrix
cases and two IPC repetitions timed out. The run failed. We repeated the
test at normal priority with only the subprocess deadlines in the local
test script extended from 180 and 300 seconds to 900 seconds. Both the
core and pandas configurations exited with status zero after 25 cases
(including five serial baselines) and 12 IPC repetitions each. These
runs skipped recovery and did not use the debug allocator. The change of
conditions prevents attributing the timeouts to any single cause.

In [CI](wheel-audit-93422ce.json), all five platforms with PyArrow
completed 250 cases and a 100,000-row recovery. Windows x64 ran both
with and without pandas under the debug allocator, including 12 IPC
repetitions per configuration. Windows ARM64 was outside this matrix.
<!-- TODO(verify): Explain both the historical heap fault and the separate probe exit. -->

## Installed wheels at `795ad4d`

The [worker reports](wheel-audit-795ad4d.json) cover five targets. Each
ran the 250 comparisons described below and recovered a 100,000-row job.
Windows x64 repeated both tests after installing pandas 3.1.2. With the
debug allocator enabled, both Windows configurations also passed 12 IPC
runs on 801 rows, cycling through 1, 2, 4 and 8 workers three times.
Windows ARM64 remains outside this PyArrow test.

The hosted Windows x64 job used CPython 3.12.10. A local check on
Windows 11 x64 (Ryzen 9 5900X, CPython 3.12.13, PyArrow 27.0.0) used
the same wheel and debug allocator. With and without pandas 3.1.2,
the five Arrow-to-Arrow comparisons and 12 IPC repetitions passed.
The local check did not repeat the 100,000-row recovery test.

The new regression test simulates an unexpected worker exit **after**
the final checkpoint. It failed before the fix because the parent returned
success. The parent now records the failure and leaves the parts for
explicit resume. A local Windows x64 check with CPython 3.12.13 used two
spawned processes and a stand-in analyzer. One process deliberately exited
with code `0xc0000005` after finishing its part. The parent returned 1 and
left no merged output. Resuming produced the same 100 JSONL records as
the control and restored all 100 rows in a separate Arrow IPC run.

This exercise tested exit handling. The [earlier Windows access violation](security-audit.md)
during module loading remains unexplained.
<!-- TODO(verify): Identify the original fault and retest the final Windows wheel. -->

## Installed wheels at `4b4f362`

The [worker reports](comparisons-4b4f362.json) cover CPython 3.12 with
PyArrow 27 on Linux x86-64 and ARM64, macOS x86-64 and ARM64, and Windows
x64. Windows ARM64 did not have the required PyArrow wheel.

Each platform ran 250 cases on 81 rows with the `prons` model. The ten
inputs were TXT, CSV, TSV, JSONL, gzip/XZ/zstd JSONL, Parquet, Arrow
IPC file and Arrow IPC stream. Each was written as JSONL, CSV, TSV,
Parquet and Arrow IPC file. The single-process result for each pair was
compared byte for byte with 1, 2, 4 and 8 workers.

A separate 100,000-row JSONL test stopped a two-worker run after a
checkpoint appeared, checked that there was no final output and resumed
with four workers. All five results matched the single-process output.
Windows x64 also ran ten Arrow file round trips with two workers in
each dependency environment, plus the Arrow worker matrix with pandas.
See the [Windows diagnostic record](security-audit.md) for the unresolved
earlier crash. Recovery here was tested on JSONL only.

## Current implementation

`pymecari preprocess --workers` uses `_parallel._Run` and the same
`cli._cmd_preprocess` record loop as a single-process run.  Text shards use
byte/record boundaries, while Parquet and Arrow IPC **files** use row-group or
record-batch row ranges.  Worker output is an Arrow IPC stream in a private
parts directory; the parent validates each checkpoint and assembles parts in
shard order with `ArrowSink`.  It never concatenates Parquet bytes.

Compressed text is staged once to a temporary uncompressed file before byte
sharding.  This uses disk space roughly equal to the decompressed input while
the run is active; it does not load the whole input into RAM.  The manifest
still fingerprints the original compressed path, size, mtime and SHA-256.  A resume
recreates the staging file and rejects a changed original input.  Staging is
removed in a `finally` path after success or failure; a disk-full error is
reported before workers start and leaves no output parts from that attempt.

`--input-file` adds files in explicit argument order; glob arguments are sorted.
The manifest records every source identity and resume checks all of them.
Text files must use the same format, compression, and (for CSV/TSV) exact
header.  Inputs are concatenated as a stream, so memory does not grow with the
number of files.  Malformed-input and analysis diagnostics identify the
one-based input ordinal.  Text diagnostics use the source-relative staged byte
end; Parquet/Arrow diagnostics use the source-relative row.  Paths and full
input text are intentionally not embedded in the diagnostic string.

The following recovery/output controls are part of the audited contract:

| Control | Verified behavior |
|---|---|
| `--on-error record` | Keeps the record and writes an `error` field instead of dropping it; the diagnostic includes the input ordinal and source-relative byte end/row when multiple inputs are staged. |
| `--retry-errors` | Reprocesses only records with a non-empty `error` value from a prior recorded run. It requires structured input, one error column, `--on-error record`, and `--replace-fields`; invalid combinations fail before output. |
| `--replace-fields` | Allows generated fields to replace colliding input keys/columns. Without it, collisions are rejected to avoid silent overwrite. |
| `tenji_hiragana`, `tenji_hiragana_edits` | Reverse Tenji fields return hiragana and validated edit spans; they do not reconstruct original kanji. |
| `xz` input | Bounded XZ decoder for single-process text and temporary staging for parallel workers. Both support concatenated streams. |

| Input | Output | `--workers` | Resume/order/schema | Evidence | Status |
|---|---|---:|---|---|---|
| TXT / JSONL | JSONL / CSV / TSV | yes | byte boundaries, ordered concatenation, shard checkpoints | `tests/unit/test_parallel.py` (`test_processes_same_output`, signal/crash/kill resume tests) | ✅ verified by unit/integration tests |
| CSV / TSV | JSONL / CSV / TSV | yes | CSV-aware quoted-newline boundaries, header once, ordered concatenation | `tests/unit/test_parallel.py` CSV boundary and process tests | ✅ verified by unit/integration tests |
| Parquet | JSONL / CSV / TSV | yes | row-group ranges; input rows and malformed-row accounting | `_parallel._Run._prepare`, `_arrow_io.ArrowInput`; Arrow unit tests | ✅ implemented; full spawned Arrow matrix is still limited by optional native/model fixtures |
| Arrow IPC file (`.arrow`, `.feather`) | JSONL / CSV / TSV | yes | record-batch ranges; ordered output | `_arrow_io.ArrowInput.boundaries`; Arrow unit tests | ✅ implemented; full spawned Arrow matrix is still limited by optional native/model fixtures |
| Parquet | Parquet / Arrow IPC file | yes | bounded Arrow parts, schema/metadata/null/nested preservation, ordered assembly | `tests/unit/test_cli_arrow.py`, `_parallel._merge_arrow` | ✅ verified in the existing Arrow test suite |
| Arrow IPC file | Parquet / Arrow IPC file | yes | bounded Arrow parts and ordered assembly | `_arrow_io.ArrowInput`, `_parallel._merge_arrow`; Arrow tests | ✅ implemented; full spawned Arrow matrix is still limited by optional native/model fixtures |
| Arrow IPC stream (`.arrows`) | any | yes | parent copies RecordBatches to a temporary IPC file, then uses row-batch shards | `_parallel._stage_arrow_stream`; `tests/unit/test_parallel_arrow.py::test_ipc_stream_is_staged_for_workers`, `test_ipc_stream_staging_resume_matches_uninterrupted` | ✅ verified with byte comparison and resume; requires temporary disk space |
| gzip / zstd text | any with `--workers` | yes | parent stages a bounded stream to a temporary file, then uses ordinary byte shards; original compressed identity is retained for resume | `_parallel._stage_compressed_input`; `tests/unit/test_parallel.py::test_compressed_input_is_staged_for_parallel_workers`; `tests/unit/test_fault_recovery.py::test_zstd_multiple_inputs_stage_and_resume_without_reordering` | ✅ verified for gzip and zstd staging/resume with the optional `zstandard` decoder |
| XZ text | text or columnar | yes | stages decoded bytes before sharding | `tests/unit/test_compression.py`, `tests/unit/test_failure_selection.py` | Multi-input XZ → Parquet tested with inline workers |
| TXT / CSV / TSV | Parquet / Arrow IPC file | yes | parent freezes the deterministic text/header schema before workers start | `_parallel._prepare_text_arrow_schema`; `tests/unit/test_parallel.py::test_text_to_arrow_parallel_matches_single_process` | ✅ implemented and byte-compared with single process |
| JSONL | Parquet / Arrow IPC file | yes | first 1,000 valid records define one schema; the serialized schema is shared by all workers | `_arrow_io.schema_to_bytes`; `tests/unit/test_parallel.py::test_text_to_arrow_parallel_matches_single_process` | ✅ implemented and byte-compared with single process |
| multiple TXT / JSONL / CSV / TSV files | text output | yes | explicit order, sorted globs, all-source identity in manifest; CSV/TSV headers must match | `_input_set.expand_inputs`; `tests/unit/test_parallel.py::test_ordered_multiple_inputs_and_glob_are_byte_stable`; native smoke `tests/integration/test_preprocess_staged_inputs.py` | ✅ verified; source-level error attribution remains limited |
| multiple Parquet / Arrow files | text / Parquet / Arrow | yes | PyArrow record-batch staging, exact schema and metadata check, ordered rows and all-source identity | `_parallel._stage_columnar_inputs`; `tests/unit/test_parallel_arrow.py::test_multiple_columnar_inputs_preserve_order_and_values`; native smoke `tests/integration/test_preprocess_staged_inputs.py` | ✅ verified for values, nulls, nested fields and dictionary values; Arrow staging normalizes dictionary columns to plain values |
| any input | stdout / stdin / `--limit` | yes | no durable random-access/merge contract | `_parallel._unsupported`; `tests/unit/test_parallel.py::test_refused_combinations` | ❌ intentionally rejected |

## Text to columnar multiprocessing implementation

The worker invokes `cli._cmd_preprocess` independently, so JSONL schema
inference is performed once in the parent and serialized as an Arrow IPC schema
message. Workers no longer sample their own byte shard. This preserves the
single-process first-1,000-valid-record schema contract while preventing output
schema and key-order changes as the worker count changes.

The implementation has the following contract:

1. The parent performs the same schema inference as a single-process run and
   records a schema SHA-256 fingerprint in manifest/checkpoint settings. A
   failed inference happens before worker output starts.
2. `_Job` carries the serialized schema and JSONL sample size to every worker.
   `cli._cmd_preprocess` consumes the worker-provided schema instead of
   sampling the shard again. TXT and CSV/TSV use deterministic string schemas.
3. The worker checkpoint includes the schema fingerprint. Resume compares it
   through the existing settings-difference check, and `_merge_arrow` verifies
   every part schema before ordered assembly.
4. Tests compare single-process and parallel output bytes for TXT, CSV, TSV and
   JSONL, including a real `spawn` worker path and interrupted resume.

## Error and recovery contract checked

- Worker parts are written as `*.tmp`, fsynced, and atomically renamed before a
  checkpoint records them.
- The manifest and each shard checkpoint are validated before resume.  Completed
  shards are reused; unfinished shards resume from their own checkpoint.
- A worker failure stops peers, retains completed parts, and returns a failure
  that can be retried with `--resume`.
- Input size and modification time are checked before merge. Original file digests are checked again before replacement.  A changed input
  is rejected rather than producing a mixed output.
- Parquet/Arrow final assembly uses PyArrow APIs and preserves the input schema
  metadata through `ArrowSink`; raw Parquet byte concatenation is not used.
- `--memory-limit` remains an advisory planning budget.  It does not enforce an
  OS RSS cap, and this matrix does not upgrade that behavior to a hard limit.

## Verification run

On Windows, Python from `uv`, with the optional `pyarrow` dependency:

```text
uv run --no-project --with pyarrow --with pytest --with ruff \
  pytest tests/unit/test_parallel.py tests/unit/test_cli_arrow.py -q
```

The latest local run of the focused parallel suite passed **160 tests**.  The
Arrow-specific suites passed **97 tests** with **2 POSIX-only skips** when the
optional dependency was present.  The text-to-columnar cases cover TXT, JSONL,
CSV and TSV to both Parquet and Arrow IPC, compare output bytes with the
single-process path, and exercise a real spawned worker path plus resume.
These tests use the repository's fake analyzer where documented; they validate
shard boundaries, checkpoint and resume behavior, Arrow schema handling,
schema-fingerprint refusal, and the intended refusal paths. They do not prove
native inference performance or a 1-million/10-million-row run.

Native staged-route smoke (WSL2 Ubuntu, CPython 3.12, current local native
library, models-20261223, offline cache) passed on 2026-12-24:
`tests/integration/test_preprocess_staged_inputs.py` (**1 passed**).  It covered
gzip JSONL multi-input to Parquet, quoted-newline CSV, Arrow IPC stream staging
with completed resume, and multi-Parquet input, comparing each result with a
single-input logical reference.

Focused fault/recovery gate (Windows 11 host, CPython 3.12.13, PyArrow 27.0.0,
optional `zstandard` installed, fake analyzer, 2026-12-25) passed **6 tests**:
`tests/unit/test_fault_recovery.py`.  It exercises repeated
interruptions followed by resume, a killed worker followed by resume, disk-full
assembly without replacing an existing output, replacement of a secondary
multi-input source (rejected by checkpoint identity), zstd multi-input staging
with order preservation, and Arrow IPC stream staging with full resume byte
equality.  This is a deterministic fault gate, not a native throughput or
large-dataset result.

## Remaining text-to-columnar checks

Further checks remain outside this focused gate:

- a large-input disk-space failure on each target filesystem (the focused gate
  injects `ENOSPC` at final assembly and checks output preservation, but does
  not fill a real filesystem);
- parent kill/SIGTERM recovery on each supported target OS;
- the full native-model 1/2/4/8-worker benchmark matrix.

The remaining coverage gap is a large native-model run and the full 1/2/4/8
worker benchmark matrix; the unit tests use the repository fake analyzer and
do not claim those performance results.

## Installed retry and memory checks at `da69a3b`

The [development wheel](https://github.com/ayutaz/pymecari/actions/runs/51749332930)
ran on WSL2 Linux x86-64, CPython 3.15.3, Ryzen 9 5900X.
`benchmarks/bench_retry_budget.py` used 10,000 synthetic JSONL rows,
including 40 long records, 16 shards, one native thread per worker,
a batch size of 64 and a 2 GiB advisory budget. All four worker settings
produced byte-identical output. The probe then marked the 40 successful
long rows with synthetic errors and stale values. All reruns emitted only
those IDs in order, with the original pronunciations and matching hashes.
`--max-text-chars` is a pre-inference limit and stops the job even under
`--on-error record`.

| Workers | Peak summed RSS / PSS (KiB) | Retry RSS / PSS (KiB) |
|---:|---:|---:|
| 1 | 118968 / 90867 | 118884 / 90275 |
| 2 | 190988 / 116539 | 187796 / 125837 |
| 4 | 334736 / 167141 | 327656 / 168698 |
| 8 | 616980 / 278950 | 614576 / 270603 |

[Sample counts and hashes](installed-da69a3b.json) include missed polls.
The monitor read the parent and descendants' smaps_rollup, sleeping 50 ms
between polls. It can miss brief peaks. Summed RSS counts shared mappings
more than once. This is not an OS-enforced bound or a full format benchmark.

The native integration suite adds multi-file zstd retry, Arrow stream to
Parquet conversion and metadata comparison against an independent Parquet
round trip. Parquet standardizes a list child's name to `element`.
The Windows x64 installed run (CPython 3.12.13, PyArrow 27.0.0,
zstandard 0.26.0) passed all ten model-buffer and columnar/staged tests,
including parent termination and resume. The Linux installed run passed
the staged-input tests and the buffer checks. A passing Windows rerun
does not explain the earlier module loading fault.

## Installed optional paths at `129ff52`

The [hosted runs](platform-compatibility.md) passed the eight tests
in `test_preprocess_columnar.py` and `test_preprocess_staged_inputs.py`
on each of five CPython 3.12 targets. This includes file-to-file
comparisons for Parquet and IPC, interruption and resume, compressed
multi-file staging and IPC stream conversion. Windows ARM64 ran the
core suite only. The Windows x64 job repeated Arrow-to-Arrow with
pandas installed. For the additional local reruns and the unresolved
access violation see the [incident record](security-audit.md).
<!-- TODO(verify): complete the worker and input/output matrix and resolve the Windows fault. -->
