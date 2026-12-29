"""Repeat a local Wikipedia fixture with fresh row IDs to isolate stream scale."""

from __future__ import annotations

import argparse
from pathlib import Path

import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.parquet as pq


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("source", type=Path)
    ap.add_argument("out", type=Path)
    ap.add_argument("--repeat", type=int, default=10)
    args = ap.parse_args()
    if args.repeat < 1:
        ap.error("repeat must be positive")
    schema = pa.schema([("id", pa.int64()), ("text", pa.string())])
    with (
        pq.ParquetFile(args.source) as pf,
        args.out.open("xb") as f,
        pq.ParquetWriter(f, schema) as writer,
    ):
        pos = 0
        for _ in range(args.repeat):
            for batch in pf.iter_batches(batch_size=32768, columns=["text"]):
                writer.write_table(
                    pa.table(
                        {
                            "id": pa.array(range(pos, pos + len(batch)), type=pa.int64()),
                            "text": pc.cast(batch[0], pa.string()),
                        }
                    )
                )
                pos += len(batch)
    print(pos)


if __name__ == "__main__":
    main()
