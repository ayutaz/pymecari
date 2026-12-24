"""Real native regression coverage for staged multi-input routes."""

from __future__ import annotations

import gzip
import json
import subprocess
import sys
from pathlib import Path

import pytest

pytestmark = pytest.mark.arrow


def _run(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-m", "pymecari", "preprocess", *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
        timeout=180,
    )


def _ok(*args: str) -> None:
    result = _run(*args)
    assert result.returncode == 0, result.stderr


def test_real_staged_text_and_columnar_inputs(tmp_path: Path) -> None:
    pa = pytest.importorskip("pyarrow")
    pq = pytest.importorskip("pyarrow.parquet")

    # JSONL gzip inputs: explicit order is preserved and compared to one
    # uninterrupted reference stream.
    json_a = tmp_path / "a.jsonl.gz"
    json_b = tmp_path / "b.jsonl.gz"
    rows_a = [{"id": 0, "text": "東京"}, {"id": 1, "text": "平成"}]
    rows_b = [{"id": 2, "text": "23区"}]
    for path, rows in ((json_a, rows_a), (json_b, rows_b)):
        with gzip.open(path, "wt", encoding="utf-8", newline="") as stream:
            for row in rows:
                stream.write(json.dumps(row, ensure_ascii=False) + "\n")
    reference_json = tmp_path / "reference.jsonl.gz"
    with gzip.open(reference_json, "wt", encoding="utf-8", newline="") as stream:
        for row in rows_a + rows_b:
            stream.write(json.dumps(row, ensure_ascii=False) + "\n")
    json_single = tmp_path / "json-single.parquet"
    json_multi = tmp_path / "json-multi.parquet"
    _ok(str(reference_json), "-o", str(json_single), "--format", "jsonl", "--fields", "pron")
    _ok(
        str(json_a),
        "--input-file",
        str(json_b),
        "-o",
        str(json_multi),
        "--format",
        "jsonl",
        "--fields",
        "pron",
        "--workers",
        "2",
    )
    assert pq.read_table(json_multi).to_pylist() == pq.read_table(json_single).to_pylist()

    # CSV quoted-newline headers survive the same staged route.
    header = '"id","note\nlabel","text"\n'
    csv_a = tmp_path / "a.csv"
    csv_b = tmp_path / "b.csv"
    csv_a.write_text(header + '1,"a","東京"\n', encoding="utf-8")
    csv_b.write_text(header + '2,"b","平成"\n', encoding="utf-8")
    csv_reference = tmp_path / "csv-reference.csv"
    csv_reference.write_text(header + '1,"a","東京"\n2,"b","平成"\n', encoding="utf-8")
    csv_single = tmp_path / "csv-single.jsonl"
    csv_multi = tmp_path / "csv-multi.jsonl"
    _ok(str(csv_reference), "-o", str(csv_single), "--format", "csv", "--fields", "pron")
    _ok(
        str(csv_a),
        "--input-file",
        str(csv_b),
        "-o",
        str(csv_multi),
        "--format",
        "csv",
        "--fields",
        "pron",
        "--workers",
        "2",
    )
    assert csv_multi.read_bytes() == csv_single.read_bytes()

    first = pa.table({"text": ["東京", "平成"], "nullable": [1, None]})
    second = pa.table({"text": ["23区", "令和"], "nullable": [None, 2]})

    # Arrow IPC stream staging, including a completed --resume check.
    stream = tmp_path / "input.arrows"
    with pa.OSFile(str(stream), "wb") as output, pa.ipc.new_stream(output, first.schema) as writer:
        writer.write_table(pa.concat_tables([first, second]), max_chunksize=1)
    stream_single = tmp_path / "stream-single.parquet"
    stream_multi = tmp_path / "stream-multi.parquet"
    _ok(str(stream), "-o", str(stream_single), "--fields", "pron")
    _ok(
        str(stream),
        "-o",
        str(stream_multi),
        "--fields",
        "pron",
        "--workers",
        "2",
        "--keep-checkpoint",
    )
    _ok(str(stream), "-o", str(stream_multi), "--fields", "pron", "--workers", "2", "--resume")
    assert pq.read_table(stream_multi).to_pylist() == pq.read_table(stream_single).to_pylist()

    # Multiple Parquet files are combined through PyArrow batches, preserving
    # order and nullable columns.
    parquet_a = tmp_path / "a.parquet"
    parquet_b = tmp_path / "b.parquet"
    pq.write_table(first, parquet_a, row_group_size=1)
    pq.write_table(second, parquet_b, row_group_size=1)
    parquet_reference_input = tmp_path / "reference-input.parquet"
    pq.write_table(pa.concat_tables([first, second]), parquet_reference_input, row_group_size=1)
    parquet_single = tmp_path / "parquet-single.parquet"
    parquet_multi = tmp_path / "parquet-multi.parquet"
    _ok(str(parquet_reference_input), "-o", str(parquet_single), "--fields", "pron")
    _ok(
        str(parquet_a),
        "--input-file",
        str(parquet_b),
        "-o",
        str(parquet_multi),
        "--fields",
        "pron",
        "--workers",
        "2",
    )
    assert pq.read_table(parquet_multi).to_pylist() == pq.read_table(parquet_single).to_pylist()
