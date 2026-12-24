"""End-to-end failure selection, staging boundaries and provenance."""

from __future__ import annotations

import argparse
import gzip
import json
import lzma
from pathlib import Path
from typing import Any

import pytest

from pymecari import _parallel, cli
from pymecari.errors import AnalysisError


@pytest.fixture
def seen(monkeypatch: pytest.MonkeyPatch, make_analyzer: Any) -> list[str]:
    texts: list[str] = []

    def check(text: str) -> None:
        texts.append(text)
        if text == "BAD":
            raise AnalysisError("invalid", status=3)

    def factory(model: str = "prons_pitch", **kwargs: Any) -> Any:
        return make_analyzer(model, delay=check)

    monkeypatch.setattr(cli, "Analyzer", factory)
    monkeypatch.setattr(_parallel, "_launcher", _parallel._InlineHandle)
    monkeypatch.setattr(_parallel, "_prepare_model", lambda args: None)
    return texts


def run(src: Path, out: Path, *extra: str) -> int:
    return cli.main(
        ["preprocess", str(src), "-o", str(out), "--fields", "pron", "--on-error", "record", *extra]
    )


@pytest.mark.parametrize("workers", [[], ["--workers", "2"]])
def test_retry_does_not_touch_successes(
    tmp_path: Path, seen: list[str], workers: list[str]
) -> None:
    data = tmp_path / "in.jsonl"
    rows = [
        {"text": f"t{n}", "id": n, **({"error": "fix", "pron": "stale"} if n % 3 == 0 else {})}
        for n in range(17)
    ]
    data.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf8")
    out = tmp_path / "out.jsonl"
    args = [
        "--retry-errors",
        "--replace-fields",
        "--keep-checkpoint",
        "--checkpoint-every",
        "1",
        *workers,
    ]
    assert run(data, out, *args) == 0
    results = list(map(json.loads, out.read_bytes().splitlines()))
    assert [r["id"] for r in results] == list(range(0, 17, 3))
    assert all("error" not in r and r["pron"] != "stale" for r in results)
    assert sorted(seen) == sorted(r["text"] for r in results)
    seen.clear()
    assert run(data, out, *args, "--resume") == 0
    assert not seen
    other = tmp_path / "new.jsonl"
    assert run(out, other, "--retry-errors", "--replace-fields", *workers) == 0
    assert not seen
    assert other.read_bytes() == b""


def test_multi_empty_sources_and_fractional_last_line(tmp_path: Path, seen: list[str]) -> None:
    a, b, c = [tmp_path / f"{i}.txt" for i in range(3)]
    a.write_bytes(b"BAD")
    b.write_bytes(b"")
    c.write_bytes(b"OK\nBAD")
    out = tmp_path / "out.jsonl"
    assert (
        run(
            a,
            out,
            "--input-file",
            str(b),
            "--input-file",
            str(c),
            "--workers",
            "2",
            "--shards",
            "3",
        )
        == 0
    )
    rows = list(map(json.loads, out.read_bytes().splitlines()))
    assert [r["text"] for r in rows] == ["BAD", "OK", "BAD"]
    assert rows[0]["error"].startswith("input 1, staged byte end 4:")
    assert rows[-1]["error"].startswith("input 3, staged byte end 6:")


def test_compressed_csv_to_arrow_retry(tmp_path: Path, seen: list[str]) -> None:
    pq = pytest.importorskip("pyarrow.parquet")
    a, b = [tmp_path / f"{i}.csv.gz" for i in range(2)]
    a.write_bytes(gzip.compress(b'id,text\r1,"one\ntwo"\r2,BAD\r'))
    b.write_bytes(gzip.compress(b"id,text\r3,three\r4,BAD\r"))
    out = tmp_path / "out.parquet"
    assert run(a, out, "--input-file", str(b), "--workers", "2") == 0
    values = pq.read_table(out).to_pylist()
    assert [r["id"] for r in values] == ["1", "2", "3", "4"]
    assert values[1]["error"].startswith("input 1, ")
    assert values[3]["error"].startswith("input 2, ")
    retry = tmp_path / "retry.jsonl"
    seen.clear()
    assert run(out, retry, "--workers", "2", "--retry-errors", "--replace-fields") == 0
    assert seen == ["BAD", "BAD"]
    assert [r["id"] for r in map(json.loads, retry.read_bytes().splitlines())] == ["2", "4"]


def test_tenji_aux_changes_cache_key() -> None:
    def key(digest: str) -> dict[str, Any]:
        return cli._cache_settings(
            {
                "native": {"build": "a"},
                "pymecari": "b",
                "model": {"sha256": "c", "auxiliary": {"tenji_whitespace": {"sha256": digest}}},
                "output": {"fields": ["tenji"], "prosody_style": "x"},
                "user_dict_sha256": None,
            }
        )

    assert key("one") != key("two")


def test_retry_requires_explicit_replace(tmp_path: Path, seen: list[str]) -> None:
    data = tmp_path / "in.jsonl"
    data.write_bytes(b'{"text":"OK"}\n')
    out = tmp_path / "out.jsonl"
    assert run(data, out, "--retry-errors") == 2
    assert not seen
    assert not out.exists()


def test_xz_empty_first_source_schema(tmp_path: Path, seen: list[str]) -> None:
    pq = pytest.importorskip("pyarrow.parquet")
    a, b = [tmp_path / f"{i}.jsonl.xz" for i in range(2)]
    a.write_bytes(lzma.compress(b""))
    b.write_bytes(lzma.compress(b'{"text":"OK","id":73}\n'))
    out = tmp_path / "out.parquet"
    assert run(a, out, "--input-file", str(b), "--workers", "2") == 0
    assert pq.read_table(out).column("id").to_pylist() == [73]
    assert seen == ["OK"]


def test_tenji_model_memory() -> None:
    args = argparse.Namespace(fields="tenji_hiragana", model_path=None, model="tenji")
    assert cli._model_budget(args, True) == (0, False)
    args.fields = "tenji_kana"
    args.use_pron_aligner = True
    expected = sum(
        cli.models.resolve_model(key).bin_size or 0
        for key in ("tenji", "tenji_whitespace", "pron_aligner")
    )
    assert cli._model_budget(args, True) == (expected, True)


def test_mixed_forward_and_reverse_rejected(tmp_path: Path, seen: list[str]) -> None:
    a = tmp_path / "text.txt"
    a.write_bytes(b"OK")
    out = tmp_path / "out.jsonl"
    assert run(a, out, "--fields", "tenji,tenji_hiragana", "--workers", "2") == 2
    assert not out.exists()
    assert not seen


def test_arrow_error_at_file_boundary(tmp_path: Path, seen: list[str], capsys) -> None:
    pa = pytest.importorskip("pyarrow")
    pq = pytest.importorskip("pyarrow.parquet")
    first, second = [tmp_path / f"{i}.parquet" for i in range(2)]
    pq.write_table(pa.table({"text": ["ok", "BAD"]}), first, row_group_size=1)
    pq.write_table(pa.table({"text": ["BAD", None]}), second, row_group_size=1)
    out = tmp_path / "errors.jsonl"
    assert (
        run(first, out, "--input-file", str(second), "--workers", "2", "--on-input-error", "skip")
        == 0
    )
    values = list(map(json.loads, out.read_bytes().splitlines()))
    assert values[1]["error"].startswith("input 1, row 2:")
    assert values[2]["error"].startswith("input 2, row 1:")
    assert "input 2, row 2" in capsys.readouterr().err
