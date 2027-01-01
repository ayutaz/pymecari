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

## Interrupted real Parquet input

On Ubuntu 24.04 WSL2 x86_64, Ryzen 9 5900X, CPython 3.12.16, PyArrow
27.0.0, the locally built `6b0a334` wheel (`0.7.0.dev1`) processed the first
20,000 records of the [fixed Japanese Wikipedia extract](../benchmarks/v0.5.0/real-preprocess-1m.json).
`benchmarks/verify_real_preprocess.py --input "$INPUT" --output-dir "$OUT"
--limit 20000 --workers 2 --threads 2 --model prons --fields pron` compared
sequential processing, parallel processing and recovery after termination.
All three complete Parquet files had SHA-256
`fdb56ceec76f2bdb1aade12cdb49cbb254e226d4863391436dd9514c53bdd9ac`.
No temporary checkpoint remained after recovery. This test checks content,
ordering and recovery on a bounded prefix.

We repeated the check on the entire 1,000,000-record extract using the
same installed wheel, `--limit 1000000 --workers 2 --threads 1`, affinity
0 and 1, nice 19. The sequential, parallel and interrupted/resumed files
all had SHA-256
`55578213341287bea6b66ca603c0c606d3e8bae9e5a070a98f530e87d97d7f9e`
and zero leftover checkpoints. The [source revision and terms](../benchmarks/v0.6.0.md)
are unchanged. These are correctness checks. The 10M tests use synthetic input.

## 100 million input records

Using the `6b0a334` Actions wheel on the same WSL2 machine, one low-priority
process wrote 100,000,000 unique JSONL records (12,100,000,000 bytes). The
package's shard finder and reader processed all bytes in order twice. Both
31 and 32 shards yielded exactly 100,000,000 lines and SHA-256
`eaa71da2fa13b43af2db931ac759dd38cab59c903b64a99c3033f59832dc0c1c`,
identical to the original. The 31-way split exercises non-aligned cuts.
This verifies input handling beyond 32-bit offsets. Inference, output storage
and recovery at that scale remain unverified.
<!-- TODO(verify): full 100M inference and interrupted output recovery -->

Reproduce from the matching checkout with the candidate wheel installed.
The following test checks for twice the input size in free space, creates
a temporary file and removes it on exit.

```python
from pathlib import Path
from tempfile import TemporaryDirectory
import hashlib
import io
import shutil

from benchmarks.sharded_probe import _record
from pymecari._parallel import _find_shards, _ShardReader

rows = 100_000_000
width = len(_record(0))
template = _record(0).replace(b"000000000000", b"%012d")
for i in (0, 10_000, rows - 1):
    assert template % (i, i) == _record(i)
with TemporaryDirectory(dir=".") as tmp:
    path = Path(tmp) / "records.jsonl"
    if shutil.disk_usage(tmp).free < 2 * rows * width:
        raise RuntimeError("insufficient free space")
    original = hashlib.sha256()
    with path.open("wb") as out:
        for i in range(0, rows, 10_000):
            chunk = b"".join(template % (n, n) for n in range(i, i + 10_000))
            original.update(chunk)
            out.write(chunk)
    size = path.stat().st_size
    assert size == rows * width
    print(size, original.hexdigest(), flush=True)
    for count in (31, 32):
        header, parts = _find_shards(path, "jsonl", size, count)
        assert header == 0 and len(parts) == count
        joined = hashlib.sha256()
        pos = lines = 0
        for part in parts:
            assert part.start == pos and part.end % width == 0
            raw = _ShardReader(path, [(part.start, part.end)])
            with io.BufferedReader(raw) as stream:
                first = stream.readline()
                assert first == _record(lines)
                joined.update(first)
                lines += 1
                while block := stream.read(1 << 20):
                    lines += block.count(b"\n")
                    joined.update(block)
                assert raw.consumed == part.end - part.start
            pos = part.end
            assert pos == lines * width
        assert pos == size and lines == rows and joined.digest() == original.digest()
        print(count, lines, joined.hexdigest(), flush=True)
```
