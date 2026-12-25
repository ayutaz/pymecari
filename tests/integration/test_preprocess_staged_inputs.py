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


@pytest.mark.zstd
def test_compressed_retry_order_and_ipc_stream(tmp_path: Path) -> None:
    """Retain only failed IDs in source order, including with parallel staging."""
    import pyarrow as pa
    import pyarrow.parquet as pq

    try:
        from compression import zstd
    except ImportError:
        import zstandard as zstd

    rows = [
        {"id": i, "text": "東京へ。", "pron": "stale", "error": "retry" if i % 3 == 0 else ""}
        for i in range(18)
    ]
    sources = []
    for key, batch in zip(("second", "first"), (rows[:9], rows[9:]), strict=True):
        path = tmp_path / f"{key}.jsonl.zst"
        raw = "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in batch)
        path.write_bytes(zstd.compress(raw.encode()))
        sources.append(path)
    dest = tmp_path / "retry.jsonl"
    _ok(
        str(sources[0]),
        "--input-file",
        str(sources[1]),
        "--format",
        "jsonl",
        "--compression",
        "zstd",
        "--fields",
        "pron",
        "--retry-errors",
        "--replace-fields",
        "--on-error",
        "record",
        "-o",
        str(dest),
        "--workers",
        "2",
        "-t",
        "1",
    )
    retried = [json.loads(line) for line in dest.read_bytes().splitlines()]
    assert [r["id"] for r in retried] == list(range(0, 18, 3))
    assert all(r["pron"] and r["pron"] != "stale" and not r.get("error") for r in retried)

    table = pa.table(
        {
            "id": [r["id"] for r in retried],
            "text": [r["text"] for r in retried],
            "tags": [None, ["ja"]] * 3,
        }
    ).replace_schema_metadata({b"origin": b"stream"})
    ipc = tmp_path / "stream.arrow"
    with pa.OSFile(str(ipc), "wb") as sink, pa.ipc.new_stream(sink, table.schema) as writer:
        writer.write_table(table, max_chunksize=2)
    single, parallel = tmp_path / "same.parquet", tmp_path / "workers.parquet"
    for out, extra in ((single, []), (parallel, ["--workers", "2"])):
        _ok(str(ipc), "-o", str(out), "--fields", "pron", "-t", "1", *extra)
    expected, actual = pq.read_table(single), pq.read_table(parallel)
    assert actual.equals(expected, check_metadata=True)
    # Parquet standardizes the child name of a list from item to element.
    # Compare to an independent Parquet round trip, including schema metadata.
    reference = tmp_path / "reference.parquet"
    pq.write_table(table, reference)
    assert actual.select(table.column_names).equals(pq.read_table(reference), check_metadata=True)
    assert actual.schema.metadata == table.schema.metadata
    assert actual["pron"].to_pylist() == [r["pron"] for r in retried]


@pytest.mark.parametrize("fmt", ["jsonl", "arrow", "parquet"])
@pytest.mark.parametrize(("field", "text"), [("tenji", "東京"), ("tenji_hiragana", "⠁")])
def test_tenji_retry_preserves_error_order(tmp_path: Path, fmt: str, field: str, text: str) -> None:
    pa = pytest.importorskip("pyarrow")
    pq = pytest.importorskip("pyarrow.parquet")
    rows = [
        {"id": i, "text": text, field: "stale", "error": error}
        for i, error in enumerate([None, "failed", "", "again", None, ""])
    ]
    src = tmp_path / f"in.{fmt}"
    if fmt == "jsonl":
        src.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
    else:
        table = pa.Table.from_pylist(rows)
        if fmt == "parquet":
            pq.write_table(table, src, row_group_size=2)
        else:
            with pa.OSFile(str(src), "wb") as out, pa.ipc.new_file(out, table.schema) as writer:
                writer.write_table(table, max_chunksize=2)
    outputs = []
    for mode, args in (("serial", []), ("parallel", ["--workers", "2"])):
        dest = tmp_path / f"{mode}.{fmt}"
        _ok(
            str(src),
            "-o",
            str(dest),
            "--output-format",
            fmt,
            "--fields",
            field,
            "--model",
            "tenji",
            "--offline",
            "--on-error",
            "record",
            "--retry-errors",
            "--replace-fields",
            "-t",
            "1",
            *args,
        )
        if fmt == "jsonl":
            result = [json.loads(line) for line in dest.read_bytes().splitlines()]
        elif fmt == "parquet":
            result = pq.read_table(dest).to_pylist()
        else:
            with pa.OSFile(str(dest), "rb") as stream:
                result = pa.ipc.open_file(stream).read_all().to_pylist()
        assert [r["id"] for r in result] == [1, 3]
        assert all(r[field] and r[field] != "stale" and not r.get("error") for r in result)
        outputs.append(result)
    assert outputs[0] == outputs[1]
