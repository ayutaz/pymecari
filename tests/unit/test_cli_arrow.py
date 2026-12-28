"""``pymecari preprocess`` with Parquet / Arrow IPC files (fake engine; needs pyarrow).

Every test here is marked ``arrow``: without pyarrow they are deselected, not
skipped (tests/conftest.py). Compressed text input without pyarrow is tested in
test_cli_compressed.py.
"""

from __future__ import annotations

import datetime
import decimal
import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from pymecari import _arrow_io, cli
from pymecari.errors import AnalysisError

pytestmark = pytest.mark.arrow


@pytest.fixture
def pa() -> Any:
    import pyarrow

    return pyarrow


@pytest.fixture
def pq() -> Any:
    import pyarrow.parquet

    return pyarrow.parquet


@pytest.fixture
def fake(monkeypatch: pytest.MonkeyPatch, make_analyzer: Callable[..., Any]) -> Callable[..., None]:
    """Fake analyzer: ``BAD`` is an analysis error, ``hook(text)`` runs for every text."""

    def install(hook: Callable[[str], None] | None = None, interrupt_at: str | None = None) -> None:
        def delay(text: str) -> None:
            if text == "BAD":
                raise AnalysisError("bad text", status=3)
            if interrupt_at is not None and text == interrupt_at:
                raise KeyboardInterrupt
            if hook is not None:
                hook(text)

        def factory(model: str = "prons_pitch", **_: Any) -> Any:
            return make_analyzer(model, delay=delay)

        monkeypatch.setattr(cli, "Analyzer", factory)

    return install


def _run(*args: str | Path) -> int:
    return cli.main(["preprocess", *map(str, args)])


def _sample_table(pa: Any, n: int = 30) -> Any:
    """Input with many column types; text ``None`` at row 5, ``BAD`` at row 9."""
    texts: list[str | None] = [f"文{i}" for i in range(n)]
    texts[5] = None
    texts[9] = "BAD"
    schema = pa.schema(
        [
            pa.field("id", pa.int32(), nullable=False, metadata={b"doc": b"row id"}),
            pa.field("text", pa.string()),
            pa.field("score", pa.float64()),
            pa.field("tags", pa.list_(pa.string())),
            pa.field("meta", pa.struct([("speaker", pa.string()), ("n", pa.int16())])),
            pa.field("when", pa.timestamp("ms")),
            pa.field("kind", pa.dictionary(pa.int8(), pa.string())),
            pa.field("blob", pa.binary()),
            pa.field("price", pa.decimal128(7, 2)),
        ],
        metadata={b"origin": b"unit test"},
    )
    base = datetime.datetime(2026, 1, 2, 3, 4, 5)
    return pa.table(
        {
            "id": list(range(n)),
            "text": texts,
            "score": [None if i % 4 == 0 else i / 3 for i in range(n)],
            "tags": [[f"t{i}", "x"] if i % 3 else None for i in range(n)],
            "meta": [{"speaker": f"s{i % 2}", "n": i} if i % 5 else None for i in range(n)],
            "when": [base + datetime.timedelta(seconds=i) for i in range(n)],
            "kind": pa.array([["a", "b", "c"][i % 3] for i in range(n)]).dictionary_encode(),
            "blob": [bytes([i, 255]) for i in range(n)],
            "price": [decimal.Decimal(f"{i}.25") for i in range(n)],
        },
        schema=schema,
    )


def _write_parquet(pq: Any, table: Any, path: Path, row_group_size: int = 7) -> Path:
    pq.write_table(table, path, row_group_size=row_group_size)
    return path


def _jsonl(path: Path) -> list[dict[str, Any]]:
    return [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines()]


ALL_FIELDS = "pron,moras,accent,phonemes,prosody,normalized,tokens"


# --------------------------------------------------------------------------- columns and types


def test_parquet_keeps_order_columns_types_nulls_and_metadata(
    tmp_path: Path, fake: Callable[..., None], pa: Any, pq: Any
) -> None:
    fake()
    table = _sample_table(pa)
    src = _write_parquet(pq, table, tmp_path / "in.parquet")
    out = tmp_path / "out.parquet"
    args = ["--fields", "pron,moras", "--row-group-size", "4", "--on-input-error", "skip"]
    assert _run(src, "-o", out, *args) == 1  # BAD fails with the default --on-error
    assert _run(src, "-o", out, "--overwrite", *args, "--on-error", "record") == 0
    got = pq.read_table(out)
    # The input columns keep their types, nullability, field and schema metadata (as
    # pyarrow reads them back from the input: Parquet names list items "element").
    for field in pq.read_schema(src):
        assert got.schema.field(field.name).equals(field, check_metadata=True)
    assert got.schema.metadata[b"origin"] == b"unit test"
    assert got.schema.names == [*table.schema.names, "pron", "moras", "error"]
    kept = [i for i in range(30) if i != 5]  # the null text is a malformed record
    assert got.column("id").to_pylist() == kept
    expected = table.take(kept)
    for name in table.schema.names:
        assert got.column(name).to_pylist() == expected.column(name).to_pylist(), name
    rows = got.to_pylist()
    assert rows[1]["pron"] == "文1"  # the fake engine reads each character as itself
    assert rows[1]["moras"] == ["文", "1"]
    bad = rows[kept.index(9)]
    assert (bad["pron"], bad["moras"]) == (None, None)
    assert "bad text" in bad["error"]
    assert all(r["error"] is None for r in rows if r["id"] != 9)
    meta = pq.ParquetFile(out).metadata
    assert [meta.row_group(i).num_rows for i in range(meta.num_row_groups)] == [4] * 7 + [1]


@pytest.mark.parametrize(
    "field", ["pron", "moras", "accent", "phonemes", "prosody", "normalized", "tokens"]
)
def test_generated_field_types_and_values(
    tmp_path: Path, fake: Callable[..., None], pa: Any, pq: Any, field: str
) -> None:
    fake()
    src = tmp_path / "in.txt"
    src.write_text("あいう\n今日は\n\nABC\n", encoding="utf-8")
    out = tmp_path / "out.parquet"
    as_json = tmp_path / "out.jsonl"
    assert _run(src, "-o", out, "--fields", field) == 0
    assert _run(src, "-o", as_json, "--fields", field) == 0
    key = cli._output_keys([field])[0]
    got = pq.read_table(out)
    assert got.schema.names == ["text", key]
    assert got.schema.field(key).type == _arrow_io.generated_types()[key]
    # The same values as the JSONL output.
    assert got.to_pylist() == _jsonl(as_json)


def test_all_fields_together_and_accent_types(
    tmp_path: Path, fake: Callable[..., None], pa: Any, pq: Any
) -> None:
    fake()
    src = tmp_path / "in.txt"
    src.write_text("今日は良い天気です。\nあ\n", encoding="utf-8")
    out = tmp_path / "out.arrow"
    as_json = tmp_path / "out.jsonl"
    assert _run(src, "-o", out, "--fields", ALL_FIELDS) == 0
    assert _run(src, "-o", as_json, "--fields", ALL_FIELDS) == 0
    with pa.OSFile(str(out), "rb") as f:
        got = pa.ipc.open_file(f).read_all()
    phrase = got.schema.field("accent_phrases").type.value_type
    assert phrase.field("accent_type").type == pa.int32()
    assert phrase.field("mora_count").type == pa.int32()
    assert got.to_pylist() == _jsonl(as_json)


def test_token_struct_matches_to_dict(pa: Any) -> None:
    from pymecari.types import PronPart, Token

    part = PronPart("あ", ("あ",), False, False, True, True, 0)
    token = Token("a", "a", "", 0, 1, 0, 1, 0, 1, 0, 1, False, None, (part,))
    t = _arrow_io.generated_types()["tokens"].value_type
    assert [f.name for f in t] == list(token.to_dict())
    assert [f.name for f in t.field("pron_parts").type.value_type] == list(part.to_dict())
    # The struct accepts to_dict() values as they are.
    arr = pa.array([[token.to_dict()]], type=_arrow_io.generated_types()["tokens"])
    assert arr.to_pylist() == [[token.to_dict()]]


# --------------------------------------------------------------------------- input errors, options


def test_null_text_and_on_input_error(
    tmp_path: Path,
    fake: Callable[..., None],
    pa: Any,
    pq: Any,
    capsys: pytest.CaptureFixture[str],
) -> None:
    fake()
    src = _write_parquet(pq, _sample_table(pa), tmp_path / "in.parquet")
    out = tmp_path / "out.parquet"
    assert _run(src, "-o", out, "--on-error", "skip") == 2
    assert "row 6: field 'text' is null" in capsys.readouterr().err
    assert not out.exists()
    assert _run(src, "-o", out, "--on-error", "skip", "--on-input-error", "skip") == 0
    err = capsys.readouterr().err
    assert "skipped malformed input (row 6)" in err
    assert "1 malformed input records skipped" in err
    meta = json.loads((tmp_path / "out.parquet.meta.json").read_text(encoding="utf-8"))
    assert (meta["records"], meta["errors"], meta["input_errors"]) == (29, 1, 1)
    assert pq.read_table(out).num_rows == 28  # BAD dropped by --on-error skip


def test_bad_text_column(
    tmp_path: Path,
    fake: Callable[..., None],
    pa: Any,
    pq: Any,
    capsys: pytest.CaptureFixture[str],
) -> None:
    fake()
    src = tmp_path / "in.parquet"
    pq.write_table(pa.table({"text": [1, 2]}), src)
    assert _run(src, "-o", tmp_path / "o.jsonl") == 2
    assert "has type int64, not a string type" in capsys.readouterr().err
    assert _run(src, "-o", tmp_path / "o.jsonl", "--text-field", "sentence") == 2
    assert "column 'sentence' not in the columns ['text']" in capsys.readouterr().err
    (tmp_path / "junk.parquet").write_bytes(b"not parquet at all")
    assert _run(tmp_path / "junk.parquet", "-o", tmp_path / "o.jsonl") == 2
    assert "not a readable Parquet file" in capsys.readouterr().err


def test_replace_fields(
    tmp_path: Path,
    fake: Callable[..., None],
    pa: Any,
    pq: Any,
    capsys: pytest.CaptureFixture[str],
) -> None:
    fake()
    src = tmp_path / "in.parquet"
    pq.write_table(pa.table({"pron": ["old"], "text": ["あい"], "n": [1]}), src)
    out = tmp_path / "out.parquet"
    assert _run(src, "-o", out) == 2
    assert "--replace-fields" in capsys.readouterr().err
    assert not out.exists()
    assert _run(src, "-o", out, "--replace-fields") == 0
    got = pq.read_table(out)
    assert got.schema.names == ["text", "n", "pron"]
    assert got.to_pylist() == [{"text": "あい", "n": 1, "pron": "あい"}]
    # Same rule for JSONL / CSV output from Parquet input.
    as_json = tmp_path / "out.jsonl"
    assert _run(src, "-o", as_json, "--replace-fields") == 0
    assert _jsonl(as_json) == [{"text": "あい", "n": 1, "pron": "あい"}]


def test_limit_and_extending_it(
    tmp_path: Path, fake: Callable[..., None], pa: Any, pq: Any
) -> None:
    fake()
    src = tmp_path / "in.parquet"
    pq.write_table(pa.table({"text": [f"文{i}" for i in range(23)]}), src, row_group_size=5)
    clean = tmp_path / "clean.parquet"
    assert _run(src, "-o", clean, "--row-group-size", "4") == 0
    out = tmp_path / "out.parquet"
    args = [src, "-o", out, "--row-group-size", "4", "--keep-checkpoint"]
    assert _run(*args, "--limit", "6") == 0
    assert pq.read_table(out).num_rows == 6
    assert (tmp_path / "out.parquet.parts").is_dir()  # kept with the checkpoint
    assert _run(*args, "--limit", "6", "--resume") == 0  # already complete
    assert _run(*args, "--limit", "13", "--resume") == 0
    assert pq.read_table(out).num_rows == 13
    assert _run(*args, "--resume") == 0
    assert out.read_bytes() == clean.read_bytes()
    ckpt = json.loads((tmp_path / "out.parquet.ckpt.json").read_text(encoding="utf-8"))
    assert (ckpt["complete"], ckpt["assembled"], ckpt["input_rows"]) == (True, True, 23)


# --------------------------------------------------------------------------- resume


def _numbered_parquet(pa: Any, pq: Any, path: Path, n: int = 40, row_group: int = 7) -> Path:
    texts = [f"文{i}" for i in range(n)]
    texts[11] = None  # type: ignore[call-overload]
    texts[17] = "BAD"
    table = pa.table({"id": list(range(n)), "text": texts, "x": [[i] * (i % 3) for i in range(n)]})
    pq.write_table(table, path, row_group_size=row_group)
    return path


@pytest.mark.parametrize("out_fmt", ["parquet", "arrow", "jsonl"])
@pytest.mark.parametrize("at", ["文3", "文13", "文21", "文35"])  # in / at the end of row groups
def test_resume_equals_uninterrupted_run(
    tmp_path: Path, fake: Callable[..., None], pq: Any, out_fmt: str, at: str
) -> None:
    import pyarrow as pa

    src = _numbered_parquet(pa, pq, tmp_path / "in.parquet")
    common = ["--fields", "pron,moras,accent", "--on-error", "record", "--on-input-error", "skip"]
    common += ["--row-group-size", "6"]
    fake()
    clean = tmp_path / f"clean.{out_fmt}"
    assert _run(src, "-o", clean, *common) == 0
    out = tmp_path / f"out.{out_fmt}"
    args = [src, "-o", out, *common, "--batch-size", "2", "--checkpoint-every", "4"]
    fake(interrupt_at=at)
    assert _run(*args) == 130
    ckpt = json.loads((tmp_path / f"out.{out_fmt}.ckpt.json").read_text(encoding="utf-8"))
    assert ckpt["records"] < 39
    assert ckpt["input_rows"] >= ckpt["records"]
    fake()
    assert _run(*args) == 2  # protected without --resume
    assert _run(*args, "--resume") == 0
    assert out.read_bytes() == clean.read_bytes()
    assert not (tmp_path / f"out.{out_fmt}.ckpt.json").exists()
    assert not (tmp_path / f"out.{out_fmt}.parts").exists()
    meta = json.loads((tmp_path / f"out.{out_fmt}.meta.json").read_text(encoding="utf-8"))
    assert (meta["records"], meta["errors"], meta["input_errors"]) == (39, 1, 1)


def test_resume_skips_row_groups_without_reading_them(
    tmp_path: Path,
    fake: Callable[..., None],
    pa: Any,
    pq: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    src = _numbered_parquet(pa, pq, tmp_path / "in.parquet", n=60, row_group=5)
    out = tmp_path / "out.parquet"
    args = [src, "-o", out, "--on-error", "skip", "--on-input-error", "skip"]
    args += ["--batch-size", "1", "--checkpoint-every", "3"]
    fake(interrupt_at="文47")
    assert _run(*args) == 130
    ckpt = json.loads((tmp_path / "out.parquet.ckpt.json").read_text(encoding="utf-8"))
    assert ckpt["input_rows"] >= 40
    requested: list[list[int]] = []
    real = pq.ParquetFile.iter_batches

    def spy(self: Any, *a: Any, **kw: Any) -> Any:
        requested.append(list(kw.get("row_groups") or []))
        return real(self, *a, **kw)

    monkeypatch.setattr(pq.ParquetFile, "iter_batches", spy)
    fake()
    assert _run(*args, "--resume") == 0
    assert requested
    assert requested[0][0] == ckpt["input_rows"] // 5  # earlier row groups never read
    clean = tmp_path / "clean.parquet"
    assert _run(src, "-o", clean, "--on-error", "skip", "--on-input-error", "skip") == 0
    assert out.read_bytes() == clean.read_bytes()


@pytest.mark.parametrize(("signame", "rc"), [("SIGINT", 130), ("SIGTERM", 143)])
def test_signals_stop_at_a_record_boundary(
    tmp_path: Path, fake: Callable[..., None], pq: Any, signame: str, rc: int
) -> None:
    import signal

    import pyarrow as pa

    src = tmp_path / "in.parquet"
    pq.write_table(pa.table({"text": [f"文{i}" for i in range(50)]}), src, row_group_size=8)
    fake()
    clean = tmp_path / "clean.parquet"
    assert _run(src, "-o", clean) == 0
    out = tmp_path / "out.parquet"
    args = [src, "-o", out, "--batch-size", "2", "--checkpoint-every", "7"]

    def hook(text: str) -> None:
        if text == "文25":
            signal.raise_signal(getattr(signal, signame))

    fake(hook)
    with cli._sigterm_as_interrupt():
        assert _run(*args) == rc
    ckpt = json.loads((tmp_path / "out.parquet.ckpt.json").read_text(encoding="utf-8"))
    assert 25 <= ckpt["records"] < 50
    assert ckpt["output_rows"] == ckpt["records"]
    assert sum(p["rows"] for p in ckpt["parts"]) == ckpt["records"]
    fake()
    assert _run(*args, "--resume") == 0
    assert out.read_bytes() == clean.read_bytes()


def test_resume_discards_parts_written_after_the_checkpoint(
    tmp_path: Path,
    fake: Callable[..., None],
    pa: Any,
    pq: Any,
    capsys: pytest.CaptureFixture[str],
) -> None:
    src = tmp_path / "in.txt"
    src.write_text("".join(f"文{i}\n" for i in range(30)), encoding="utf-8")
    fake()
    clean = tmp_path / "clean.parquet"
    assert _run(src, "-o", clean) == 0
    out = tmp_path / "out.parquet"
    args = [src, "-o", out, "--batch-size", "2", "--checkpoint-every", "5"]
    fake(interrupt_at="文22")
    assert _run(*args) == 130
    parts = tmp_path / "out.parquet.parts"
    ckpt_path = tmp_path / "out.parquet.ckpt.json"
    ckpt = json.loads(ckpt_path.read_text(encoding="utf-8"))
    n = len(ckpt["parts"])
    # A crash after a part was renamed but before the checkpoint, and a half-written part.
    (parts / f"part-{n:06d}.arrows").write_bytes(b"junk")
    (parts / f"part-{n + 1:06d}.arrows.tmp").write_bytes(b"junk")
    fake()
    assert _run(*args, "--resume") == 0
    assert out.read_bytes() == clean.read_bytes()
    # A damaged part directory is refused.
    fake(interrupt_at="文22")
    assert _run(*args, "--overwrite") == 130
    first = parts / "part-000000.arrows"
    first.write_bytes(first.read_bytes() + b"x")
    capsys.readouterr()
    fake()
    assert _run(*args, "--resume") == 2
    assert "bytes, the checkpoint" in capsys.readouterr().err
    first.unlink()
    assert _run(*args, "--resume") == 2
    assert "missing" in capsys.readouterr().err


def test_interrupted_assembly_is_finished_by_resume(
    tmp_path: Path,
    fake: Callable[..., None],
    pa: Any,
    pq: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    src = tmp_path / "in.txt"
    src.write_text("".join(f"文{i}\n" for i in range(20)), encoding="utf-8")
    fake()
    clean = tmp_path / "clean.parquet"
    assert _run(src, "-o", clean) == 0
    out = tmp_path / "out.parquet"
    real = _arrow_io.ArrowSink.assemble

    def crash(self: Any, *a: Any, before_replace: Callable[[], None]) -> None:
        before_replace()
        raise KeyboardInterrupt

    monkeypatch.setattr(_arrow_io.ArrowSink, "assemble", crash)
    assert _run(src, "-o", out) == 130
    ckpt = json.loads((tmp_path / "out.parquet.ckpt.json").read_text(encoding="utf-8"))
    assert (ckpt["complete"], ckpt["assembled"], ckpt["records"]) == (True, False, 20)
    assert not out.exists()
    monkeypatch.setattr(_arrow_io.ArrowSink, "assemble", real)
    assert _run(src, "-o", out, "--resume") == 0
    assert out.read_bytes() == clean.read_bytes()


def test_write_errors_keep_the_last_checkpoint(
    tmp_path: Path,
    fake: Callable[..., None],
    pq: Any,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:

    import errno

    src = tmp_path / "in.txt"
    src.write_text("".join(f"文{i}\n" for i in range(40)), encoding="utf-8")
    fake()
    clean = tmp_path / "clean.parquet"
    assert _run(src, "-o", clean) == 0
    out = tmp_path / "out.parquet"
    args = [src, "-o", out, "--batch-size", "2", "--checkpoint-every", "6"]
    real = _arrow_io.ArrowSink.commit
    calls = {"n": 0}

    def failing(self: Any, rows: int) -> None:
        calls["n"] += 1
        if calls["n"] == 4:
            raise OSError(errno.ENOSPC, "No space left on device")
        real(self, rows)

    monkeypatch.setattr(_arrow_io.ArrowSink, "commit", failing)
    assert _run(*args) == 1
    err = capsys.readouterr().err
    assert "No space left on device" in err
    assert "--resume" in err
    monkeypatch.setattr(_arrow_io.ArrowSink, "commit", real)
    assert _run(*args, "--resume") == 0
    assert out.read_bytes() == clean.read_bytes()


def test_resume_refuses_other_row_group_size(
    tmp_path: Path,
    fake: Callable[..., None],
    pa: Any,
    pq: Any,
    capsys: pytest.CaptureFixture[str],
) -> None:
    src = tmp_path / "in.txt"
    src.write_text("".join(f"文{i}\n" for i in range(20)), encoding="utf-8")
    out = tmp_path / "out.parquet"
    args = [src, "-o", out, "--batch-size", "1", "--checkpoint-every", "2"]
    fake(interrupt_at="文9")
    assert _run(*args) == 130
    fake()
    capsys.readouterr()
    assert _run(*args, "--resume", "--row-group-size", "3") == 2
    assert "output.row_group_size" in capsys.readouterr().err


def test_fresh_run_removes_stale_parts(
    tmp_path: Path, fake: Callable[..., None], pa: Any, pq: Any
) -> None:
    src = tmp_path / "in.txt"
    src.write_text("".join(f"文{i}\n" for i in range(20)), encoding="utf-8")
    out = tmp_path / "out.parquet"
    args = [src, "-o", out, "--batch-size", "1", "--checkpoint-every", "2"]
    fake(interrupt_at="文9")
    assert _run(*args) == 130
    (tmp_path / "out.parquet.ckpt.json").unlink()  # parts without a checkpoint
    fake()
    assert _run(*args) == 2  # the part directory is protected too
    assert _run(*args, "--overwrite") == 0
    assert pq.read_table(out).num_rows == 20
    assert not (tmp_path / "out.parquet.parts").exists()


# --------------------------------------------------------------------------- conversions


def test_parquet_to_jsonl_and_csv(
    tmp_path: Path, fake: Callable[..., None], pa: Any, pq: Any
) -> None:
    fake()
    table = _sample_table(pa, 12)
    src = _write_parquet(pq, table, tmp_path / "in.parquet")
    common = ["--on-input-error", "skip", "--on-error", "record"]
    as_json = tmp_path / "out.jsonl"
    assert _run(src, "-o", as_json, *common) == 0
    rows = _jsonl(as_json)
    assert [r["id"] for r in rows] == [i for i in range(12) if i != 5]
    first = rows[0]
    assert list(first)[: len(table.schema)] == table.schema.names
    assert first["when"] == "2026-01-02T03:04:05"
    assert first["blob"] == "AP8="  # base64
    assert first["price"] == "0.25"
    assert first["kind"] == "a"
    assert first["meta"] is None
    assert rows[1]["meta"] == {"speaker": "s1", "n": 1}
    as_csv = tmp_path / "out.csv"
    assert _run(src, "-o", as_csv, *common) == 0
    lines = as_csv.read_text(encoding="utf-8").splitlines()
    assert lines[0] == "id,text,score,tags,meta,when,kind,blob,price,pron,error"
    assert lines[2].startswith('1,文1,0.3333333333333333,t1 x,"{""speaker"":""s1"",""n"":1}",')


def test_jsonl_to_parquet_infers_a_schema(
    tmp_path: Path, fake: Callable[..., None], pa: Any, pq: Any
) -> None:
    fake()
    src = tmp_path / "in.jsonl"
    records = [
        {"id": 1, "text": "あ", "w": 0.5, "tags": ["a"], "m": {"k": 1}, "z": None},
        {"text": "い", "id": 2, "w": 1, "late": True, "z": None},
        {"id": 3, "text": "う", "w": None, "tags": [], "m": None},
    ]
    src.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in records) + "\n", "utf-8")
    out = tmp_path / "out.parquet"
    assert _run(src, "-o", out) == 0  # the output name selects Parquet
    got = pq.read_table(out)
    assert got.schema.names == ["id", "text", "w", "tags", "m", "z", "late", "pron"]
    types = {f.name: f.type for f in got.schema}
    assert types["id"] == pa.int64()
    assert types["w"] == pa.float64()
    assert types["tags"] == pa.list_(pa.string())
    assert types["z"] == pa.string()  # null in every sampled record
    assert types["late"] == pa.bool_()
    assert got.column("w").to_pylist() == [0.5, 1.0, None]
    assert got.column("late").to_pylist() == [None, True, None]
    assert got.column("pron").to_pylist() == ["あ", "い", "う"]


def test_jsonl_records_that_do_not_fit_the_schema(
    tmp_path: Path,
    fake: Callable[..., None],
    pq: Any,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:

    monkeypatch.setattr(_arrow_io, "JSONL_SCHEMA_SAMPLE", 2)
    fake()
    src = tmp_path / "in.jsonl"
    lines = [
        {"id": 1, "text": "あ"},
        {"id": 2, "text": "い"},
        {"id": "three", "text": "う"},
        {"id": 4, "text": "え", "new": 1},
        {"id": 5, "text": "お"},
    ]
    src.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in lines) + "\n", "utf-8")
    out = tmp_path / "out.parquet"
    assert _run(src, "-o", out) == 2
    err = capsys.readouterr().err
    assert "line 3: key 'id' is str, not an integer as in the first 2 records" in err
    assert _run(src, "-o", out, "--on-input-error", "skip") == 0
    err = capsys.readouterr().err
    assert "(line 4): key 'new' is not in the Arrow schema" in err
    assert pq.read_table(out).column("id").to_pylist() == [1, 2, 5]
    # Mixed types inside the sample cannot become one column.
    src.write_text('{"text": "あ", "v": 1}\n{"text": "い", "v": "x"}\n', encoding="utf-8")
    assert _run(src, "-o", out, "--overwrite") == 2
    assert "key 'v' has values of different types" in capsys.readouterr().err
    # A nested value of another type stops the run when the rows are converted.
    src.write_text(
        '{"text": "あ", "v": [1]}\n{"text": "い", "v": [2]}\n{"text": "う", "v": ["x"]}\n',
        encoding="utf-8",
    )
    assert _run(src, "-o", out, "--overwrite") == 2
    assert "output row 3: 'v' = ['x'] cannot be converted" in capsys.readouterr().err


def test_csv_txt_stdin_to_arrow(
    tmp_path: Path,
    fake: Callable[..., None],
    pa: Any,
    pq: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import io
    import sys

    fake()
    src = tmp_path / "in.csv"
    src.write_text("id,text,note\n1,あ\n2,い,x\n", encoding="utf-8")
    out = tmp_path / "out.feather"
    assert _run(src, "-o", out) == 0
    with pa.OSFile(str(out), "rb") as f:
        got = pa.ipc.open_file(f).read_all()
    assert got.schema.names == ["id", "text", "note", "pron"]
    assert got.schema.field("id").type == pa.string()
    assert got.to_pylist() == [
        {"id": "1", "text": "あ", "note": None, "pron": "あ"},
        {"id": "2", "text": "い", "note": "x", "pron": "い"},
    ]

    # Invalid UTF-8 in text input cannot be an Arrow string: it becomes U+FFFD.
    def native_like(text: str) -> None:  # the native binding refuses lone surrogates
        try:
            text.encode("utf-8")
        except UnicodeEncodeError as exc:
            raise AnalysisError(f"text is not valid Unicode: {exc}") from exc

    fake(native_like)
    txt = tmp_path / "in.txt"
    txt.write_bytes(b"a\xffb\n")
    out = tmp_path / "out.parquet"
    assert _run(txt, "-o", out, "--on-error", "record") == 0
    got = pq.read_table(out).to_pylist()
    assert got[0]["text"] == "a\ufffdb"
    assert "not valid Unicode" in got[0]["error"]
    # JSONL from stdin: the lines read to infer the schema are processed too.
    data = "".join(
        json.dumps({"text": f"文{i}", "i": i}, ensure_ascii=False) + "\n" for i in range(5)
    )
    stdin = io.TextIOWrapper(io.BytesIO(data.encode()), encoding="utf-8")
    monkeypatch.setattr(sys, "stdin", stdin)
    monkeypatch.setattr(_arrow_io, "JSONL_SCHEMA_SAMPLE", 2)
    out = tmp_path / "stdin.parquet"
    assert _run("-", "-o", out, "--format", "jsonl") == 0
    assert pq.read_table(out).column("i").to_pylist() == [0, 1, 2, 3, 4]


def test_arrow_ipc_input_and_dictionary_columns(
    tmp_path: Path, fake: Callable[..., None], pa: Any, pq: Any
) -> None:
    fake()
    texts = [f"文{i}" for i in range(9)]
    kinds = pa.array([["a", "b"][i % 2] for i in range(9)]).dictionary_encode()
    table = pa.table({"text": texts, "kind": kinds})
    for name, new in (("in.arrow", pa.ipc.new_file), ("in.arrows", pa.ipc.new_stream)):
        with pa.OSFile(str(tmp_path / name), "wb") as f, new(f, table.schema) as w:
            w.write_table(table, max_chunksize=4)
        out = tmp_path / f"{name}.out.arrow"
        assert _run(tmp_path / name, "-o", out, "--row-group-size", "5") == 0
        with pa.OSFile(str(out), "rb") as f:
            reader = pa.ipc.open_file(f)
            got = reader.read_all()
            assert [reader.get_batch(i).num_rows for i in range(reader.num_record_batches)] == [
                5,
                4,
            ]
        # The IPC file format allows one dictionary per column: decoded.
        assert got.schema.field("kind").type == pa.string()
        assert got.column("kind").to_pylist() == kinds.to_pylist()
        assert got.column("pron").to_pylist() == texts
    # Parquet output keeps the dictionary type.
    src = tmp_path / "in.parquet"
    pq.write_table(table, src, row_group_size=4)
    out = tmp_path / "out.parquet"
    assert _run(src, "-o", out, "--row-group-size", "5") == 0
    assert pa.types.is_dictionary(pq.read_table(out).schema.field("kind").type)


def test_format_errors(
    tmp_path: Path,
    fake: Callable[..., None],
    pa: Any,
    pq: Any,
    capsys: pytest.CaptureFixture[str],
) -> None:
    fake()
    src = tmp_path / "in.txt"
    src.write_text("あ\n", encoding="utf-8")
    assert _run(src, "-o", "-", "--output-format", "parquet") == 2
    assert "needs a file" in capsys.readouterr().err
    assert _run("-", "-o", tmp_path / "o.jsonl", "--format", "parquet") == 2
    assert "must be a file, not stdin" in capsys.readouterr().err
    pq.write_table(pa.table({"text": ["あ"]}), tmp_path / "in.parquet")
    assert _run(tmp_path / "in.parquet", "-o", tmp_path / "o.jsonl", "--compression", "gzip") == 2
    assert "compress internally" in capsys.readouterr().err
    assert _run(src, "-o", tmp_path / "o.parquet", "--row-group-size", "0") == 2


def test_cache_gives_the_same_parquet(
    tmp_path: Path, fake: Callable[..., None], pa: Any, pq: Any
) -> None:
    fake()
    src = _numbered_parquet(pa, pq, tmp_path / "in.parquet", n=25)
    args = ["--fields", "pron,accent,tokens", "--on-error", "record", "--on-input-error", "skip"]
    plain = tmp_path / "plain.parquet"
    assert _run(src, "-o", plain, *args) == 0
    cache = tmp_path / "cache.sqlite"
    for name in ("cold.parquet", "warm.parquet"):
        assert _run(src, "-o", tmp_path / name, *args, "--cache", cache) == 0
        assert (tmp_path / name).read_bytes() == plain.read_bytes()
