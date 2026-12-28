"""Stream a pinned public Japanese Wikipedia subset into distinct-text Parquet.

Optional benchmark dependencies: datasets and pyarrow. The derived text stays
local; publish only aggregate measurements/provenance, not the corpus. Article
URLs/titles/IDs are retained for attribution. The pinned dataset card declares
CC BY-SA 3.0/GFDL, with some content available under CC BY-SA only.
"""

from __future__ import annotations

import argparse
import json
import re
import sqlite3
import sys
import tempfile
from contextlib import closing
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq

# The benchmark directory also contains datasets.py (our corpus helper).
# Resolve the optional external package without shadowing it when run as a script.
_paths = sys.path[:]
sys.path = [p for p in sys.path if Path(p).resolve() != Path(__file__).resolve().parent]
from datasets import load_dataset  # noqa: E402

sys.path = _paths

from bench_columnar import sha256  # noqa: E402

REVISION = "b04c8d1ceb2f5cd4588862100d08de323dccfbaa"
DATASET = "wikimedia/wikipedia"
CONFIG = "20231101.ja"
MIN_TEXT_CHARS = 10
MAX_TEXT_CHARS = 500
ROW_GROUP_SIZE = 1000


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rows", type=int, default=1000000)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    if args.rows < 1 or args.out.exists():
        parser.error("positive rows and a new output path required")
    args.out.parent.mkdir(parents=True, exist_ok=True)
    schema = pa.schema(
        [
            ("id", pa.int64()),
            ("text", pa.string()),
            ("article_id", pa.string()),
            ("url", pa.string()),
            ("title", pa.string()),
        ],
        metadata={
            b"dataset": DATASET.encode(),
            b"revision": REVISION.encode(),
            b"config": CONFIG.encode(),
            b"license": b"CC-BY-SA-3.0; see dataset card",
        },
    )
    count = characters = articles = 0
    pending: list[dict[str, object]] = []
    with tempfile.TemporaryDirectory(dir=args.out.parent) as tmp:
        # ``Connection.__exit__`` commits but does not close the handle.  On
        # Windows an open SQLite handle prevents TemporaryDirectory cleanup,
        # which used to make a complete Parquet extraction exit non-zero after
        # writing its footer and before writing provenance.
        with closing(sqlite3.connect(str(Path(tmp) / "seen.sqlite"))) as seen:
            seen.execute("PRAGMA cache_size=-8192")
            seen.execute("CREATE TABLE seen (text TEXT PRIMARY KEY) WITHOUT ROWID")
            stream = load_dataset(DATASET, CONFIG, revision=REVISION, split="train", streaming=True)
            with pq.ParquetWriter(args.out, schema) as writer:
                for article in stream:
                    articles += 1
                    for match in re.finditer(r"[^\n。！？]+[。！？]?", article["text"]):
                        text = match.group().strip()
                        if not MIN_TEXT_CHARS <= len(text) <= MAX_TEXT_CHARS or not re.search(
                            r"[\u3040-\u30ff\u3400-\u9fff]", text
                        ):
                            continue
                        if not seen.execute(
                            "INSERT OR IGNORE INTO seen VALUES (?)", (text,)
                        ).rowcount:
                            continue
                        pending.append(
                            {
                                "id": count,
                                "text": text,
                                "article_id": article["id"],
                                "url": article["url"],
                                "title": article["title"],
                            }
                        )
                        count += 1
                        characters += len(text)
                        if len(pending) == ROW_GROUP_SIZE or count == args.rows:
                            writer.write_table(
                                pa.Table.from_pylist(pending, schema=schema),
                                row_group_size=ROW_GROUP_SIZE,
                            )
                            pending.clear()
                            seen.commit()
                        if count == args.rows:
                            break
                    if count == args.rows:
                        break
                if pending:
                    writer.write_table(pa.Table.from_pylist(pending, schema=schema))
        if count != args.rows:
            raise RuntimeError(f"only {count} eligible distinct texts found")
    result = {
        "source": f"https://huggingface.co/datasets/{DATASET}/tree/{REVISION}",
        "dataset": DATASET,
        "revision": REVISION,
        "config": CONFIG,
        "license": "dataset card: CC-BY-SA-3.0 / GFDL; some content CC-BY-SA only",
        "attribution": "Wikimedia contributors; article IDs, URLs and titles retained locally",
        "selection": (
            "stream order; split at Japanese sentence terminators/newlines; strip; "
            "10-500 code points; Japanese character present; exact-text dedup via SQLite"
        ),
        "rows": count,
        "distinct_texts": count,
        "characters": characters,
        "articles_read": articles,
        "input_sha256": sha256(args.out),
        "input_bytes": args.out.stat().st_size,
        "generator_sha256": sha256(Path(__file__)),
        "corpus_redistributed": False,
    }
    args.out.with_suffix(".provenance.json").write_text(
        json.dumps(result, indent=2) + "\n", encoding="utf-8"
    )
    print(json.dumps(result))


if __name__ == "__main__":
    main()
