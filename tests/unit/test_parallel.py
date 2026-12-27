"""``pymecari preprocess --workers`` (fake analyzer; no native library needed).

Most tests run the shards in this process (``_parallel._InlineHandle``) so that the
monkeypatched ``cli.Analyzer`` applies; a few start real worker processes (spawn)
that load the stand-in analyzer of ``_parallel_fake.py``.
"""

from __future__ import annotations

import _thread
import io
import itertools
import json
import os
import random
import signal
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from pymecari import _parallel, cli
from pymecari.errors import AnalysisError

# --------------------------------------------------------------------------- fixtures


@pytest.fixture
def fake(
    monkeypatch: pytest.MonkeyPatch, make_analyzer: Callable[..., Any]
) -> Callable[..., list[str]]:
    """Inline shards with a fake analyzer; ``install(interrupt_at=...)`` returns analyzed texts."""

    def install(
        *, interrupt_at: str | None = None, interrupt: type[BaseException] = KeyboardInterrupt
    ) -> list[str]:
        seen: list[str] = []

        def delay(text: str) -> None:
            if text == "BAD":
                raise AnalysisError("bad text", status=3)
            if interrupt_at is not None and text == interrupt_at:
                raise interrupt
            seen.append(text)

        def factory(model: str = "prons_pitch", **_: Any) -> Any:
            return make_analyzer(model, delay=delay)

        monkeypatch.setattr(cli, "Analyzer", factory)
        monkeypatch.setattr(_parallel, "_launcher", _parallel._InlineHandle)
        monkeypatch.setattr(_parallel, "_prepare_model", lambda args: None)
        return seen

    return install


def _run(*argv: str) -> int:
    return cli.main(["preprocess", *argv, "--batch-size", "3", "--checkpoint-every", "2"])


def _single_path(src: Path, tmp_path: Path, *extra: str) -> Path:
    """Output file of a single-process run (the reference)."""
    out = tmp_path / f"single-{len(list(tmp_path.iterdir()))}.out"
    assert _run(str(src), "-o", str(out), *extra) == 0
    return out


def _single(src: Path, tmp_path: Path, *extra: str) -> bytes:
    return _single_path(src, tmp_path, *extra).read_bytes()


def _numbered(tmp_path: Path, n: int = 30, name: str = "in.txt") -> Path:
    src = tmp_path / name
    src.write_text("".join(f"文{i}\n" for i in range(n)), encoding="utf-8")
    return src


# --------------------------------------------------------------------------- boundaries


def _shards_of(data: bytes, n: int) -> list[bytes]:
    cuts = _parallel.line_boundaries(io.BytesIO(data), len(data), n)
    assert cuts[0] == 0
    assert cuts[-1] == len(data)
    assert cuts == sorted(set(cuts)) or len(data) == 0
    return [data[a:b] for a, b in itertools.pairwise(cuts)]


@pytest.mark.parametrize(
    "data",
    [
        b"",
        b"a",
        b"a\n",
        b"\n\n\n\n",
        b"one\r\ntwo\r\n\r\nthree",
        "あいうえお\nかきくけこ\nさしすせそ\n".encode(),
        b"x" * 1000 + b"\n" + b"y\n",
        b"short\n" + b"z" * 5000,
    ],
)
@pytest.mark.parametrize("n", [1, 2, 3, 7, 64])
def test_line_boundaries_are_line_starts(data: bytes, n: int) -> None:
    shards = _shards_of(data, n)
    assert b"".join(shards) == data
    assert len(shards) <= max(1, n)
    for k, part in enumerate(shards):
        if len(data):
            assert part, "no empty shard"
        if k < len(shards) - 1:
            assert part.endswith(b"\n")


def test_line_boundaries_small_file_gives_fewer_shards() -> None:
    assert len(_shards_of(b"a\nb\n", 8)) == 2
    assert _shards_of(b"", 4) == [b""]
    assert _shards_of(b"one long line without newline", 4) == [b"one long line without newline"]


def _csv_records(data: bytes, delimiter: str) -> list[list[str]]:
    import csv

    text = io.TextIOWrapper(io.BytesIO(data), encoding="utf-8", newline="")
    return list(csv.reader(text, delimiter=delimiter))


CSV_CASES = [
    b"",
    b"text\n",
    b"id,text\n1,a\n2,b\n3,c\n4,d\n",
    b'id,text\n1,"multi\nline\nfield"\n2,"a ""quoted"" one"\n3,"x\r\ny"\n4,z\n5,"\n\n"\n',
    b"id,text\r\n1,a\r\n2,b\r\n\r\n3,c\r\n",
    b"id,text\r1,a\r2,b\r3,c",
    '﻿id,text\n1,あ\n2,"い\nう"\n3,え'.encode(),
    b'id,text\n1,ab"c\n2,d\n3,"e\n4,f\n',  # a stray quote mid-field, then an open quote
]


@pytest.mark.parametrize("data", CSV_CASES)
@pytest.mark.parametrize("n", [1, 2, 3, 5, 40])
def test_csv_boundaries_are_record_starts(data: bytes, n: int) -> None:
    header_end, cuts = _parallel.csv_boundaries(io.BytesIO(data), len(data), n, ",")
    assert cuts[0] == header_end
    assert cuts[-1] == len(data)
    header = data[:header_end]
    pieces = [data[a:b] for a, b in itertools.pairwise(cuts)]
    assert header + b"".join(pieces) == data
    # Header + each shard parses to the shard's rows; together they are the file's rows.
    try:
        whole = _csv_records(data, ",")
    except Exception:  # malformed: only the concatenation must hold
        return
    rows: list[list[str]] = whole[:1]
    for piece in pieces:
        rows += _csv_records(header + piece, ",")[1:]
    assert rows == whole


def test_csv_boundaries_tsv_and_quoted_newlines() -> None:
    data = b'id\ttext\n1\t"a\nb"\n2\tc\n3\t"d\te"\n'
    header_end, cuts = _parallel.csv_boundaries(io.BytesIO(data), len(data), 3, "\t")
    assert data[:header_end] == b"id\ttext\n"
    starts = {data[c : c + 2] for c in cuts[:-1]}
    assert starts <= {b"1\t", b"2\t", b"3\t"}


def test_csv_header_error_is_an_input_error() -> None:
    data = b'"unterminated\n' + b"x" * 200_000
    import csv

    old = csv.field_size_limit(1000)
    try:
        with pytest.raises(cli._InputError):
            _parallel.csv_boundaries(io.BytesIO(data), len(data), 2, ",")
    finally:
        csv.field_size_limit(old)


def test_shard_reader_segments(tmp_path: Path) -> None:
    f = tmp_path / "f"
    f.write_bytes(b"HEADER\nabcdefghij")
    reader = _parallel._ShardReader(f, [(0, 7), (10, 14)])
    with io.BufferedReader(reader, buffer_size=3) as buf:
        assert buf.read() == b"HEADER\ndefg"
    assert reader.consumed == 4


# --------------------------------------------------------------------------- same output


def _write_inputs(tmp_path: Path) -> dict[str, Path]:
    rnd = random.Random(1)
    texts = []
    for i in range(41):
        kind = i % 7
        if kind == 0:
            texts.append("")
        elif kind == 1:
            texts.append("あ" * rnd.randint(1, 40))
        elif kind == 2:
            texts.append(f"文{i}、テスト")
        else:
            texts.append("".join(rnd.choice("かきくけこ漢字🍣") for _ in range(rnd.randint(1, 9))))
    txt = tmp_path / "in.txt"
    txt.write_bytes(("\r\n".join(texts[:20]) + "\n" + "\n".join(texts[20:])).encode())
    jsonl = tmp_path / "in.jsonl"
    lines = [json.dumps({"id": i, "text": t}, ensure_ascii=False) for i, t in enumerate(texts)]
    lines.insert(5, "")
    jsonl.write_text("\n".join(lines), encoding="utf-8")  # no trailing newline
    csv_path = tmp_path / "in.csv"
    rows = ["id,text"] + [
        f'{i},"{t}\n2行目"' if i % 5 == 0 else f"{i},{t}" for i, t in enumerate(texts)
    ]
    csv_path.write_text("\n".join(rows) + "\n", encoding="utf-8")
    tsv = tmp_path / "in.tsv"
    tsv.write_text("text\tid\r\n" + "".join(f"{t}\t{i}\r\n" for i, t in enumerate(texts)), "utf-8")
    return {"txt": txt, "jsonl": jsonl, "csv": csv_path, "tsv": tsv}


@pytest.mark.parametrize("fmt", ["txt", "jsonl", "csv", "tsv"])
@pytest.mark.parametrize("workers", ["1", "2", "3", "7"])
def test_same_output_as_one_process(
    tmp_path: Path, fake: Callable[..., list[str]], fmt: str, workers: str
) -> None:
    fake()
    src = _write_inputs(tmp_path)[fmt]
    extra = ["--fields", "pron,moras"]
    single = _single_path(src, tmp_path, *extra)
    out = tmp_path / f"out.{fmt}"
    assert _run(str(src), "-o", str(out), "--workers", workers, "-t", "1", *extra) == 0
    assert out.read_bytes() == single.read_bytes()
    assert not _parallel.parts_dir(out).exists()
    meta = json.loads(cli._meta_path(out).read_text(encoding="utf-8"))
    single_meta = json.loads(cli._meta_path(single).read_text(encoding="utf-8"))
    assert meta["settings"] == single_meta["settings"]
    for key in ("records", "errors", "input_errors", "input_exhausted"):
        assert meta[key] == single_meta[key]
    assert meta["records"] == sum(s["records"] for s in meta["parallel"]["shards"])


@pytest.mark.parametrize("out_fmt", ["jsonl", "csv", "tsv"])
def test_same_output_other_output_formats_and_more_shards(
    tmp_path: Path, fake: Callable[..., list[str]], out_fmt: str
) -> None:
    fake()
    src = _write_inputs(tmp_path)["csv"]
    extra = ["--output-format", out_fmt, "--fields", "pron,accent", "--on-input-error", "skip"]
    expected = _single(src, tmp_path, *extra)
    out = tmp_path / f"out.{out_fmt}"
    rc = _run(str(src), "-o", str(out), "--workers", "2", "--shards", "9", *extra)
    assert rc == 0
    assert out.read_bytes() == expected


def test_on_error_record_and_skip_counts(tmp_path: Path, fake: Callable[..., list[str]]) -> None:
    fake()
    src = tmp_path / "in.txt"
    src.write_text("あ\nBAD\nい\nBAD\nう\n" * 5, encoding="utf-8")
    for mode in ("record", "skip"):
        expected = _single(src, tmp_path, "--on-error", mode)
        out = tmp_path / f"out-{mode}.jsonl"
        assert _run(str(src), "-o", str(out), "--workers", "3", "--on-error", mode) == 0
        assert out.read_bytes() == expected
        meta = json.loads(cli._meta_path(out).read_text(encoding="utf-8"))
        assert meta["errors"] == 10


def test_empty_input(tmp_path: Path, fake: Callable[..., list[str]]) -> None:
    fake()
    for name in ("e.txt", "e.csv"):
        src = tmp_path / name
        src.write_bytes(b"")
        expected = _single(src, tmp_path)
        out = tmp_path / f"out-{name}"
        assert _run(str(src), "-o", str(out), "--workers", "4") == 0
        assert out.read_bytes() == expected


# --------------------------------------------------------------------------- resume


def test_interrupt_then_resume(tmp_path: Path, fake: Callable[..., list[str]]) -> None:
    src = _numbered(tmp_path, 30)
    fake()
    expected = _single(src, tmp_path)
    out = tmp_path / "out.jsonl"
    parts = _parallel.parts_dir(out)
    fake(interrupt_at="文17")
    # One worker at a time (inline shards run when started): shard 2 never starts.
    assert _run(str(src), "-o", str(out), "--workers", "1", "--shards", "3") == 130
    assert not out.exists()
    manifest = json.loads((parts / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["state"] == "stopped"
    assert [s["status"] for s in manifest["shards"]] == ["done", "stopped", "pending"]
    seen = fake()
    assert _run(str(src), "-o", str(out), "--workers", "2", "--resume") == 0
    assert out.read_bytes() == expected
    assert "文0" not in seen
    assert "文9" not in seen
    assert "文29" in seen
    assert not parts.exists()


def test_sigterm_like_interrupt_exits_143(tmp_path: Path, fake: Callable[..., list[str]]) -> None:
    src = _numbered(tmp_path, 12)
    fake(interrupt_at="文5", interrupt=cli._Terminated)
    out = tmp_path / "out.jsonl"
    assert _run(str(src), "-o", str(out), "--workers", "2") == 143


def test_keep_checkpoint_and_already_complete(
    tmp_path: Path, fake: Callable[..., list[str]], capsys: pytest.CaptureFixture[str]
) -> None:
    fake()
    src = _numbered(tmp_path, 10)
    out = tmp_path / "out.jsonl"
    assert _run(str(src), "-o", str(out), "--workers", "2", "--keep-checkpoint") == 0
    parts = _parallel.parts_dir(out)
    manifest = json.loads((parts / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["state"] == "merged"
    capsys.readouterr()
    assert _run(str(src), "-o", str(out), "--workers", "2", "--resume") == 0
    assert "already complete" in capsys.readouterr().err
    data = out.read_bytes()
    out.unlink()  # merged again from the kept parts
    assert _run(str(src), "-o", str(out), "--workers", "2", "--resume", "--keep-checkpoint") == 0
    assert out.read_bytes() == data


def test_completed_shard_missing_from_manifest_is_not_redone(
    tmp_path: Path, fake: Callable[..., list[str]]
) -> None:
    """The parent died after a worker completed, before the manifest said so."""
    src = _numbered(tmp_path, 20)
    out = tmp_path / "out.jsonl"
    fake(interrupt_at="文15")
    assert _run(str(src), "-o", str(out), "--workers", "2") == 130
    path = _parallel.parts_dir(out) / "manifest.json"
    manifest = json.loads(path.read_text(encoding="utf-8"))
    manifest["shards"][0]["status"] = "running"
    path.write_text(json.dumps(manifest), encoding="utf-8")
    seen = fake()
    assert _run(str(src), "-o", str(out), "--workers", "2", "--resume") == 0
    assert "文0" not in seen


@pytest.mark.parametrize(
    "damage",
    [
        lambda m: "not json",
        lambda m: json.dumps({**m, "pymecari_preprocess_parts": 99}),
        lambda m: json.dumps({**m, "shards": []}),
        lambda m: json.dumps({**m, "shards": [{**m["shards"][0], "end": 3}, *m["shards"][1:]]}),
        lambda m: json.dumps({**m, "shards": [{**m["shards"][0], "status": "?"}]}),
        lambda m: json.dumps({**m, "header_end": -1}),
        lambda m: json.dumps([1, 2]),
    ],
)
def test_damaged_manifest_is_refused(
    tmp_path: Path,
    fake: Callable[..., list[str]],
    capsys: pytest.CaptureFixture[str],
    damage: Callable[[dict[str, Any]], str],
) -> None:
    src = _numbered(tmp_path, 20)
    out = tmp_path / "out.jsonl"
    fake(interrupt_at="文15")
    assert _run(str(src), "-o", str(out), "--workers", "2") == 130
    path = _parallel.parts_dir(out) / "manifest.json"
    path.write_text(damage(json.loads(path.read_text(encoding="utf-8"))), encoding="utf-8")
    fake()
    capsys.readouterr()
    assert _run(str(src), "-o", str(out), "--workers", "2", "--resume") == 2
    err = capsys.readouterr().err
    assert "--overwrite" in err
    # --overwrite starts over
    assert _run(str(src), "-o", str(out), "--workers", "2", "--overwrite") == 0
    assert out.exists()


def test_changed_settings_or_input_are_refused(
    tmp_path: Path, fake: Callable[..., list[str]], capsys: pytest.CaptureFixture[str]
) -> None:
    src = _numbered(tmp_path, 20)
    out = tmp_path / "out.jsonl"
    fake(interrupt_at="文15")
    assert _run(str(src), "-o", str(out), "--workers", "2") == 130
    fake()
    capsys.readouterr()
    assert _run(str(src), "-o", str(out), "--workers", "2", "--resume", "--fields", "moras") == 2
    assert "output.fields" in capsys.readouterr().err
    assert _run(str(src), "-o", str(out), "--workers", "2", "--resume", "--shards", "5") == 2
    with open(src, "a", encoding="utf-8") as f:
        f.write("追加\n")
    assert _run(str(src), "-o", str(out), "--workers", "2", "--resume") == 2
    assert "input.size" in capsys.readouterr().err


def test_part_checkpoint_of_another_range_is_refused(
    tmp_path: Path, fake: Callable[..., list[str]], capsys: pytest.CaptureFixture[str]
) -> None:
    src = _numbered(tmp_path, 20)
    out = tmp_path / "out.jsonl"
    fake(interrupt_at="文15")
    assert _run(str(src), "-o", str(out), "--workers", "2") == 130
    ckpt = _parallel.parts_dir(out) / "part-00001.jsonl.ckpt.json"
    data = json.loads(ckpt.read_text(encoding="utf-8"))
    data["settings"]["input"]["shard"]["start"] += 1
    ckpt.write_text(json.dumps(data), encoding="utf-8")
    fake()
    capsys.readouterr()
    assert _run(str(src), "-o", str(out), "--workers", "2", "--resume") == 2
    assert "input.shard.start" in capsys.readouterr().err


# --------------------------------------------------------------------------- failures


def test_worker_error_fails_the_run(
    tmp_path: Path, fake: Callable[..., list[str]], capsys: pytest.CaptureFixture[str]
) -> None:
    fake()
    src = tmp_path / "in.txt"
    src.write_text("あ\nい\nう\nえ\nお\nか\nBAD\nき\n", encoding="utf-8")
    out = tmp_path / "out.jsonl"
    assert _run(str(src), "-o", str(out), "--workers", "2") == 1
    err = capsys.readouterr().err
    assert "shard 1" in err
    assert "bad text" in err
    assert "--resume" in err
    manifest = json.loads((_parallel.parts_dir(out) / "manifest.json").read_text("utf-8"))
    assert manifest["state"] == "failed"
    assert manifest["shards"][1]["status"] == "failed"
    assert "bad text" in manifest["shards"][1]["error"]
    assert not out.exists()


def test_input_error_exit_status_2(tmp_path: Path, fake: Callable[..., list[str]]) -> None:
    fake()
    src = tmp_path / "in.jsonl"
    src.write_text('{"text": "あ"}\n' * 5 + "{broken\n" + '{"text": "い"}\n' * 5, encoding="utf-8")
    assert _run(str(src), "-o", str(tmp_path / "o.jsonl"), "--workers", "2") == 2


class _Crashed:
    """A worker that was killed (as by the OOM killer) without running."""

    def __init__(self, job: Any) -> None:
        self.job = job

    def waitables(self) -> list[Any]:
        return []

    def drain(self) -> list[tuple[Any, ...]]:
        return []

    def exitcode(self) -> int:
        return -9

    def stop(self, signum: int) -> None:
        pass

    def kill(self) -> None:
        pass

    def join(self, timeout: float | None = None) -> None:
        pass


@pytest.mark.parametrize("rc", [-9, 0xC0000005, 130, 143])
def test_worker_exit_after_final_checkpoint(
    tmp_path: Path,
    fake: Callable[..., list[str]],
    monkeypatch: pytest.MonkeyPatch,
    rc: int,
) -> None:
    src = _numbered(tmp_path, 30)
    fake()
    expected = _single(src, tmp_path)

    class LateExit(_parallel._InlineHandle):
        def exitcode(self) -> int:
            assert super().exitcode() == 0
            return rc

    def launcher(job: Any) -> Any:
        return (LateExit if job.shard.index == 0 else _parallel._InlineHandle)(job)

    monkeypatch.setattr(_parallel, "_launcher", launcher)
    out = tmp_path / "out.jsonl"
    args = [str(src), "-o", str(out), "--workers", "2", "--keep-checkpoint"]
    if rc in (130, 143):
        assert _run(*args) == 0
    else:
        assert _run(*args) == 1
        assert not out.exists()
        path = _parallel.parts_dir(out) / "manifest.json"
        manifest = json.loads(path.read_text(encoding="utf-8"))
        assert manifest["state"] == "failed"
        shard = manifest["shards"][0]
        assert shard["status"] == "failed"
        assert shard["exit_status"] == rc
        monkeypatch.setattr(_parallel, "_launcher", _parallel._InlineHandle)
        assert _run(*args, "--resume") == 0
        resumed = json.loads(path.read_text(encoding="utf-8"))["shards"][0]
        assert resumed["status"] == "done"
        assert resumed["error"] is None
        assert "exit_status" not in resumed
    assert out.read_bytes() == expected


def test_crashed_worker_then_resume(
    tmp_path: Path,
    fake: Callable[..., list[str]],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    src = _numbered(tmp_path, 30)
    fake()
    expected = _single(src, tmp_path)

    def launcher(job: Any) -> Any:
        return _Crashed(job) if job.shard.index == 1 else _parallel._InlineHandle(job)

    monkeypatch.setattr(_parallel, "_launcher", launcher)
    out = tmp_path / "out.jsonl"
    assert _run(str(src), "-o", str(out), "--workers", "3") == 1
    assert "killed (signal 9)" in capsys.readouterr().err
    monkeypatch.setattr(_parallel, "_launcher", _parallel._InlineHandle)
    assert _run(str(src), "-o", str(out), "--workers", "3", "--resume") == 0
    assert out.read_bytes() == expected


# --------------------------------------------------------------------------- refusals


@pytest.mark.parametrize(
    ("argv", "message"),
    [
        (["-", "-o", "{out}", "--workers", "2"], "stdin"),
        (["{src}", "-o", "-", "--workers", "2"], "stdout"),
        (["{src}", "-o", "{out}", "--workers", "2", "--limit", "3"], "--limit"),
        (["{src}", "-o", "{out}", "--shards", "2"], "--shards needs --workers"),
    ],
)
def test_refused_combinations(
    tmp_path: Path,
    fake: Callable[..., list[str]],
    capsys: pytest.CaptureFixture[str],
    argv: list[str],
    message: str,
) -> None:
    fake()
    src = _numbered(tmp_path, 5)
    out = tmp_path / "out.jsonl"
    args = [a.format(src=src, out=out) for a in argv]
    assert _run(*args) == 2
    assert message in capsys.readouterr().err


def test_bad_workers_values() -> None:
    for value in ("0", "-1", "x"):
        with pytest.raises(SystemExit):
            cli.build_parser().parse_args(["preprocess", "a", "-o", "b", "--workers", value])
    args = cli.build_parser().parse_args(["preprocess", "a", "-o", "b", "--workers", "auto"])
    assert args.workers == "auto"


def test_mixing_single_and_parallel_resume_is_refused(
    tmp_path: Path, fake: Callable[..., list[str]], capsys: pytest.CaptureFixture[str]
) -> None:
    src = _numbered(tmp_path, 20)
    out = tmp_path / "out.jsonl"
    fake(interrupt_at="文15")
    assert _run(str(src), "-o", str(out), "--workers", "2") == 130
    fake()
    assert _run(str(src), "-o", str(out), "--resume") == 2
    assert "resume it with --workers" in capsys.readouterr().err
    # without --resume or --overwrite the unfinished parallel run is kept
    assert _run(str(src), "-o", str(out), "--workers", "2") == 2
    assert "unfinished run" in capsys.readouterr().err

    out2 = tmp_path / "out2.jsonl"
    fake(interrupt_at="文15")
    assert _run(str(src), "-o", str(out2)) == 130
    fake()
    assert _run(str(src), "-o", str(out2), "--workers", "2", "--resume") == 2
    assert "without --workers" in capsys.readouterr().err


def test_existing_output_needs_overwrite(
    tmp_path: Path, fake: Callable[..., list[str]], capsys: pytest.CaptureFixture[str]
) -> None:
    fake()
    src = _numbered(tmp_path, 5)
    out = tmp_path / "out.jsonl"
    out.write_text("old\n", encoding="utf-8")
    assert _run(str(src), "-o", str(out), "--workers", "2") == 2
    assert out.read_text(encoding="utf-8") == "old\n"
    assert _run(str(src), "-o", str(out), "--workers", "2", "--overwrite") == 0
    assert out.read_text(encoding="utf-8") != "old\n"


def test_inputs_inside_the_parts_directory_are_refused(
    tmp_path: Path, fake: Callable[..., list[str]], capsys: pytest.CaptureFixture[str]
) -> None:
    fake()
    out = tmp_path / "out.jsonl"
    parts = _parallel.parts_dir(out)
    parts.mkdir()
    src = _numbered(parts, 5)
    assert _run(str(src), "-o", str(out), "--workers", "2") == 2
    assert "inside" in capsys.readouterr().err
    assert src.exists()


def test_foreign_files_in_the_parts_directory_are_kept(
    tmp_path: Path, fake: Callable[..., list[str]], capsys: pytest.CaptureFixture[str]
) -> None:
    fake()
    src = _numbered(tmp_path, 5)
    out = tmp_path / "out.jsonl"
    parts = _parallel.parts_dir(out)
    parts.mkdir()
    (parts / "notes.txt").write_text("mine", encoding="utf-8")
    assert _run(str(src), "-o", str(out), "--workers", "2") == 2
    assert "did not write" in capsys.readouterr().err
    assert (parts / "notes.txt").read_text(encoding="utf-8") == "mine"


# --------------------------------------------------------------------------- locks


def test_run_lock_refuses_a_second_parent(
    tmp_path: Path, fake: Callable[..., list[str]], capsys: pytest.CaptureFixture[str]
) -> None:
    fake()
    src = _numbered(tmp_path, 5)
    out = tmp_path / "out.jsonl"
    parts = _parallel.parts_dir(out)
    with _parallel._lock(parts / _parallel.RUN_LOCK, 0) as locked:
        assert locked
        assert _run(str(src), "-o", str(out), "--workers", "2") == 2
    assert "another pymecari preprocess" in capsys.readouterr().err
    assert _run(str(src), "-o", str(out), "--workers", "2") == 0


def test_shard_lock_prevents_duplicate_processing(
    tmp_path: Path,
    fake: Callable[..., list[str]],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    src = _numbered(tmp_path, 20)
    out = tmp_path / "out.jsonl"
    fake(interrupt_at="文15")
    assert _run(str(src), "-o", str(out), "--workers", "2") == 130
    fake()
    monkeypatch.setattr(_parallel, "SHARD_LOCK_WAIT", 0)
    lock = _parallel.parts_dir(out) / "part-00001.jsonl.lock"
    with _parallel._lock(lock, 0) as locked:  # a worker of an earlier run, still stopping
        assert locked
        assert _run(str(src), "-o", str(out), "--workers", "2", "--resume") == 1
        assert "being processed by another process" in capsys.readouterr().err
        assert _run(str(src), "-o", str(out), "--workers", "2", "--overwrite") == 2
        assert "still holds" in capsys.readouterr().err
    assert _run(str(src), "-o", str(out), "--workers", "2", "--resume") == 0


# --------------------------------------------------------------------------- progress, messages


def test_progress_and_prefixed_messages(
    tmp_path: Path, fake: Callable[..., list[str]], capsys: pytest.CaptureFixture[str]
) -> None:
    fake()
    src = _numbered(tmp_path, 200)
    out = tmp_path / "out.jsonl"
    old = _parallel.WORKER_PROGRESS_INTERVAL
    try:
        _parallel.WORKER_PROGRESS_INTERVAL = 1e-9
        assert _run(str(src), "-o", str(out), "--workers", "3", "--progress", "1e-9") == 0
    finally:
        _parallel.WORKER_PROGRESS_INTERVAL = old
    err = capsys.readouterr().err
    assert "of the input" in err
    assert "shards done" in err
    assert "pymecari: shard 2/3: done: " in err
    assert "done: 200 records" in err


def test_worker_context_stop_requests() -> None:
    ctx = _parallel.WorkerContext(_parallel.Shard(0, 0, 0), 0, lambda m: None)
    ctx.request_stop(signal.SIGTERM)  # before the record loop: kept until attach()
    stop = cli._StopRequest()
    ctx.attach(stop)
    assert stop.signum == signal.SIGTERM

    ctx = _parallel.WorkerContext(_parallel.Shard(0, 0, 0), 0, lambda m: None)
    stop = cli._StopRequest()
    stop.signum = signal.SIGINT  # the worker got Ctrl+C itself (Windows console)
    ctx.attach(stop)
    ctx.request_stop(signal.SIGINT)  # the parent's request changes nothing
    assert stop.signum == signal.SIGINT


def test_shard_stderr_prefixes_and_reports() -> None:
    target = io.StringIO()
    reports: list[tuple[Any, ...]] = []
    err = _parallel._ShardStderr(target, "shard 1/4", reports.append)
    err.write("pymecari: error: boom\npymecari: done\ntrace")
    err.flush()
    assert target.getvalue() == (
        "pymecari: shard 1/4: error: boom\npymecari: shard 1/4: done\n[shard 1/4] trace\n"
    )
    assert reports == [("error", "boom")]


# --------------------------------------------------------------------------- CPU budget


def test_oversubscription_warning(
    tmp_path: Path,
    fake: Callable[..., list[str]],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    fake()
    monkeypatch.setenv("PYMECARI_NUM_THREADS", "2")
    src = _numbered(tmp_path, 5)
    out = tmp_path / "out.jsonl"
    assert _run(str(src), "-o", str(out), "--workers", "2", "-t", "4") == 0
    assert "oversubscribed" in capsys.readouterr().err
    out.unlink()
    assert _run(str(src), "-o", str(out), "--workers", "auto") == 0
    assert "oversubscribed" not in capsys.readouterr().err


# --------------------------------------------------------------------------- real processes


@pytest.fixture
def spawned(monkeypatch: pytest.MonkeyPatch) -> None:
    """Workers are real processes (spawn) using the stand-in analyzer of _parallel_fake."""
    monkeypatch.setattr(_parallel, "_ANALYZER_FACTORY", "_parallel_fake:make")
    monkeypatch.setattr(_parallel, "_prepare_model", lambda args: None)
    monkeypatch.delenv("PYMECARI_FAKE_DELAY", raising=False)
    monkeypatch.delenv("PYMECARI_FAKE_CRASH_AT", raising=False)


def test_processes_same_output(
    tmp_path: Path, fake: Callable[..., list[str]], spawned: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake()
    src = _write_inputs(tmp_path)["csv"]
    expected = _single(src, tmp_path, "--fields", "pron,moras")
    monkeypatch.setattr(_parallel, "_launcher", _parallel._ProcessHandle)
    out = tmp_path / "out.csv"
    cache = str(tmp_path / "cache.sqlite")  # shared by the workers
    for _ in range(2):
        rc = _run(
            str(src),
            "-o",
            str(out),
            "--workers",
            "3",
            "-t",
            "1",
            "--fields",
            "pron,moras",
            "--cache",
            cache,
            "--overwrite",
        )
        assert rc == 0
        assert out.read_bytes() == expected


def test_processes_text_to_arrow_same_output(
    tmp_path: Path,
    fake: Callable[..., list[str]],
    spawned: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The frozen schema is transported to real spawn workers, not just inline workers."""
    pytest.importorskip("pyarrow")
    fake()
    src = _numbered(tmp_path, 24)
    expected = _single(src, tmp_path, "--output-format", "parquet", "--fields", "pron")
    monkeypatch.setattr(_parallel, "_launcher", _parallel._ProcessHandle)
    out = tmp_path / "out.parquet"
    assert (
        _run(
            str(src),
            "-o",
            str(out),
            "--output-format",
            "parquet",
            "--fields",
            "pron",
            "--workers",
            "2",
            "-t",
            "1",
        )
        == 0
    )
    assert out.read_bytes() == expected


def test_processes_stop_on_signal_then_resume(
    tmp_path: Path, fake: Callable[..., list[str]], spawned: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake()
    src = _numbered(tmp_path, 600)
    expected = _single(src, tmp_path)
    monkeypatch.setattr(_parallel, "_launcher", _parallel._ProcessHandle)
    monkeypatch.setenv("PYMECARI_FAKE_DELAY", "0.005")
    out = tmp_path / "out.jsonl"
    parts = _parallel.parts_dir(out)

    def interrupt_when_started() -> None:
        deadline = time.monotonic() + 120
        while time.monotonic() < deadline:
            if any(parts.glob("part-*.ckpt.json")):
                break
            time.sleep(0.02)
        _thread.interrupt_main(signal.SIGINT)  # as Ctrl+C on the parent

    timer = threading.Thread(target=interrupt_when_started, daemon=True)
    timer.start()
    rc = _run(str(src), "-o", str(out), "--workers", "3", "-t", "1")
    timer.join()
    assert rc == 130
    manifest = json.loads((parts / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["state"] == "stopped"
    assert {s["status"] for s in manifest["shards"]} <= {"stopped", "done"}
    monkeypatch.delenv("PYMECARI_FAKE_DELAY")
    assert _run(str(src), "-o", str(out), "--workers", "2", "-t", "1", "--resume") == 0
    assert out.read_bytes() == expected


def test_processes_worker_crash_is_reported_and_resumable(
    tmp_path: Path,
    fake: Callable[..., list[str]],
    spawned: None,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    fake()
    src = _numbered(tmp_path, 60)
    expected = _single(src, tmp_path)
    monkeypatch.setattr(_parallel, "_launcher", _parallel._ProcessHandle)
    monkeypatch.setenv("PYMECARI_FAKE_CRASH_AT", "文45")
    out = tmp_path / "out.jsonl"
    capsys.readouterr()
    assert _run(str(src), "-o", str(out), "--workers", "3", "-t", "1") == 1
    err = capsys.readouterr().err
    assert "shard 2" in err
    assert "status 9" in err
    monkeypatch.delenv("PYMECARI_FAKE_CRASH_AT")
    assert _run(str(src), "-o", str(out), "--workers", "3", "-t", "1", "--resume") == 0
    assert out.read_bytes() == expected


def test_worker_os_environ_is_untouched() -> None:
    # The stand-in analyzer is selected per job, not through the environment.
    assert "PYMECARI_ANALYZER_FACTORY" not in os.environ


_PARENT_SCRIPT = """
import sys
from pymecari import _parallel, cli
_parallel._ANALYZER_FACTORY = "_parallel_fake:make"
_parallel._prepare_model = lambda args: None
sys.exit(cli.main(sys.argv[1:]))
"""


def test_processes_stop_when_the_parent_is_killed(
    tmp_path: Path, fake: Callable[..., list[str]], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Workers notice that their parent died, write a checkpoint and exit."""
    import subprocess
    import sys

    import pymecari

    fake()
    src = _numbered(tmp_path, 900)
    expected = _single(src, tmp_path)
    out = tmp_path / "out.jsonl"
    parts = _parallel.parts_dir(out)
    env = dict(os.environ)
    paths = [str(Path(pymecari.__file__).parent.parent), str(Path(__file__).parent)]
    env["PYTHONPATH"] = os.pathsep.join([*paths, env.get("PYTHONPATH", "")])
    env["PYMECARI_FAKE_DELAY"] = "0.005"
    cmd = [sys.executable, "-c", _PARENT_SCRIPT, "preprocess", str(src), "-o", str(out)]
    cmd += ["--workers", "3", "-t", "1", "--checkpoint-every", "5", "--batch-size", "3"]
    proc = subprocess.Popen(cmd, env=env, stderr=subprocess.DEVNULL)
    deadline = time.monotonic() + 120
    while time.monotonic() < deadline and not any(parts.glob("part-*.ckpt.json")):
        time.sleep(0.02)
    assert proc.poll() is None
    proc.kill()  # SIGKILL / TerminateProcess: no chance to stop the workers itself
    proc.wait(30)
    # The workers release their shard locks when they exit.
    deadline = time.monotonic() + 60
    while time.monotonic() < deadline and _parallel._busy_shard_locks(parts):
        time.sleep(0.1)
    assert not _parallel._busy_shard_locks(parts)
    stopped = [json.loads(p.read_text(encoding="utf-8")) for p in parts.glob("part-*.ckpt.json")]
    assert any(not c["complete"] for c in stopped)
    assert _run(str(src), "-o", str(out), "--workers", "3", "--resume") == 0
    assert out.read_bytes() == expected


# --------------------------------------------------------------------------- refused formats


@pytest.mark.parametrize("explicit", [False, True])
def test_compressed_input_is_staged_for_parallel_workers(
    tmp_path: Path,
    fake: Callable[..., list[str]],
    capsys: pytest.CaptureFixture[str],
    explicit: bool,
) -> None:
    import gzip

    fake()
    src = tmp_path / "in.txt.gz"
    src.write_bytes(gzip.compress("あ\nい\n".encode()))
    out = tmp_path / "out.jsonl"
    extra = ["--compression", "gzip"] if explicit else []  # auto: detected from the bytes
    expected = tmp_path / "expected.jsonl"
    assert _run(str(src), "-o", str(expected), *extra) == 0
    assert _run(str(src), "-o", str(out), "--workers", "2", *extra) == 0
    capsys.readouterr()
    assert out.read_bytes() == expected.read_bytes()
    assert not _parallel.parts_dir(out).exists()


def test_compressed_staging_disk_error_cleans_temporary_input(
    tmp_path: Path,
    fake: Callable[..., list[str]],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    import errno
    import gzip

    fake()
    src = tmp_path / "in.txt.gz"
    src.write_bytes(gzip.compress("文0\n文1\n".encode()))
    out = tmp_path / "out.jsonl"

    def no_space(*_: Any) -> Path:
        raise OSError(errno.ENOSPC, "No space left on device")

    monkeypatch.setattr(_parallel, "_stage_compressed_input", no_space)
    assert _run(str(src), "-o", str(out), "--workers", "2") == 1
    assert "No space left on device" in capsys.readouterr().err
    assert not out.exists()
    assert not list(tmp_path.glob("pymecari-workers-*"))


def test_compressed_resume_rejects_changed_source(
    tmp_path: Path,
    fake: Callable[..., list[str]],
    capsys: pytest.CaptureFixture[str],
) -> None:
    import gzip

    fake(interrupt_at="文1")
    src = tmp_path / "in.txt.gz"
    src.write_bytes(gzip.compress("文0\n文1\n文2\n文3\n".encode()))
    out = tmp_path / "out.jsonl"
    assert _run(str(src), "-o", str(out), "--workers", "2") == 130
    src.write_bytes(src.read_bytes() + gzip.compress("追加\n".encode()))
    fake()
    capsys.readouterr()
    assert _run(str(src), "-o", str(out), "--workers", "2", "--resume") == 2
    assert "input.size" in capsys.readouterr().err
    assert not list(tmp_path.glob("pymecari-workers-*"))


def test_compressed_resume_matches_uninterrupted_output(
    tmp_path: Path, fake: Callable[..., list[str]], capsys: pytest.CaptureFixture[str]
) -> None:
    import gzip

    src = tmp_path / "in.txt.gz"
    src.write_bytes(gzip.compress("".join(f"文{i}\n" for i in range(40)).encode()))
    fake()
    expected = tmp_path / "expected.jsonl"
    assert _run(str(src), "-o", str(expected)) == 0
    out = tmp_path / "resumed.jsonl"
    fake(interrupt_at="文25")
    assert _run(str(src), "-o", str(out), "--workers", "2") == 130
    fake()
    capsys.readouterr()
    assert _run(str(src), "-o", str(out), "--workers", "2", "--resume") == 0
    assert out.read_bytes() == expected.read_bytes()
    assert not list(tmp_path.glob("pymecari-workers-*"))


def test_ordered_multiple_inputs_and_glob_are_byte_stable(
    tmp_path: Path, fake: Callable[..., list[str]]
) -> None:
    fake()
    first = tmp_path / "first.txt"
    first.write_text("文0\n", encoding="utf-8")
    (tmp_path / "part-b.txt").write_text("文1\n", encoding="utf-8")
    (tmp_path / "part-a.txt").write_text("文2\n", encoding="utf-8")
    out = tmp_path / "out.jsonl"
    assert (
        _run(
            str(first),
            "--input-file",
            str(tmp_path / "part-*.txt"),
            "-o",
            str(out),
            "--workers",
            "2",
        )
        == 0
    )
    rows = [json.loads(line)["text"] for line in out.read_text(encoding="utf-8").splitlines()]
    assert rows == ["文0", "文2", "文1"]


def test_multiple_csv_inputs_require_matching_headers_and_keep_multiline_header(
    tmp_path: Path, fake: Callable[..., list[str]], capsys: pytest.CaptureFixture[str]
) -> None:
    fake()
    first = tmp_path / "first.csv"
    second = tmp_path / "second.csv"
    first.write_text('"id","note\nlabel","text"\n1,"注","文0"\n', encoding="utf-8")
    second.write_text('"id","note\nlabel","text"\n2,"注","文1"\n', encoding="utf-8")
    out = tmp_path / "out.jsonl"
    assert (
        _run(
            str(first),
            "--input-file",
            str(second),
            "-o",
            str(out),
            "--workers",
            "2",
        )
        == 0
    )
    assert [json.loads(line)["text"] for line in out.read_text("utf-8").splitlines()] == [
        "文0",
        "文1",
    ]
    bad = tmp_path / "bad.csv"
    bad.write_text("other,text\n3,文2\n", encoding="utf-8")
    assert (
        _run(
            str(first),
            "--input-file",
            str(bad),
            "-o",
            str(tmp_path / "bad.jsonl"),
            "--workers",
            "2",
        )
        == 2
    )
    assert "different headers" in capsys.readouterr().err


def test_multiple_inputs_reject_mixed_compression(
    tmp_path: Path, fake: Callable[..., list[str]], capsys: pytest.CaptureFixture[str]
) -> None:
    import gzip

    fake()
    first = tmp_path / "first.txt.gz"
    second = tmp_path / "second.txt"
    first.write_bytes(gzip.compress("文0\n".encode()))
    second.write_text("文1\n", encoding="utf-8")
    assert (
        _run(
            str(first),
            "--input-file",
            str(second),
            "-o",
            str(tmp_path / "out.jsonl"),
            "--workers",
            "2",
        )
        == 2
    )
    assert "same compression" in capsys.readouterr().err


def test_text_to_arrow_is_not_rejected_by_parallel_preflight(tmp_path: Path) -> None:
    import argparse

    args = argparse.Namespace(limit=None)
    settings = {"input": {"compression": "none"}}
    assert (
        _parallel._unsupported(args, tmp_path / "in", tmp_path / "out", "txt", "parquet", settings)
        is None
    )


@pytest.mark.parametrize("kind", ["txt", "jsonl", "csv", "tsv"])
@pytest.mark.parametrize("out_fmt", ["parquet", "arrow"])
def test_text_to_arrow_parallel_matches_single_process(
    tmp_path: Path, fake: Callable[..., list[str]], kind: str, out_fmt: str
) -> None:
    pytest.importorskip("pyarrow")
    fake()
    if kind == "txt":
        src = tmp_path / "input.txt"
        src.write_text("文0\n文1\n文2\n文3\n", encoding="utf-8")
    elif kind == "jsonl":
        src = tmp_path / "input.jsonl"
        src.write_text(
            "\n".join(
                [
                    json.dumps({"id": 0, "text": "文0"}, ensure_ascii=False),
                    json.dumps({"id": 1, "text": "文1", "extra": None}, ensure_ascii=False),
                    json.dumps({"id": 2, "text": "文2"}, ensure_ascii=False),
                    json.dumps({"id": 3, "text": "文3"}, ensure_ascii=False),
                ]
            )
            + "\n",
            encoding="utf-8",
        )
    else:
        src = tmp_path / f"input.{kind}"
        delimiter = "," if kind == "csv" else "\t"
        src.write_text(
            delimiter.join(("id", "text"))
            + "\n"
            + "\n".join(delimiter.join((str(i), f"文{i}")) for i in range(4))
            + "\n",
            encoding="utf-8",
        )
    expected = tmp_path / f"single.{out_fmt}"
    parallel = tmp_path / f"parallel.{out_fmt}"
    common = ("--output-format", out_fmt, "--fields", "pron")
    assert _run(str(src), "-o", str(expected), *common) == 0
    assert _run(str(src), "-o", str(parallel), *common, "--workers", "2") == 0
    assert parallel.read_bytes() == expected.read_bytes()


def test_text_to_arrow_parallel_resume_matches_uninterrupted(
    tmp_path: Path, fake: Callable[..., list[str]], capsys: pytest.CaptureFixture[str]
) -> None:
    pytest.importorskip("pyarrow")
    src = _numbered(tmp_path, 40)
    expected = tmp_path / "expected.parquet"
    fake()
    assert _run(str(src), "-o", str(expected), "--output-format", "parquet") == 0
    out = tmp_path / "resumed.parquet"
    fake(interrupt_at="文31")
    assert (
        _run(
            str(src),
            "-o",
            str(out),
            "--output-format",
            "parquet",
            "--workers",
            "2",
        )
        == 130
    )
    capsys.readouterr()
    fake()
    assert (
        _run(
            str(src),
            "-o",
            str(out),
            "--output-format",
            "parquet",
            "--workers",
            "2",
            "--resume",
        )
        == 0
    )
    assert out.read_bytes() == expected.read_bytes()


def test_text_to_arrow_schema_fingerprint_is_part_of_resume_settings(
    tmp_path: Path, fake: Callable[..., list[str]], capsys: pytest.CaptureFixture[str]
) -> None:
    pytest.importorskip("pyarrow")
    fake()
    src = _numbered(tmp_path, 8)
    out = tmp_path / "out.parquet"
    assert (
        _run(
            str(src),
            "-o",
            str(out),
            "--output-format",
            "parquet",
            "--workers",
            "2",
            "--keep-checkpoint",
        )
        == 0
    )
    manifest_path = _parallel.parts_dir(out) / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["settings"]["output"]["arrow_schema_sha256"] = "0" * 64
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    assert (
        _run(
            str(src),
            "-o",
            str(out),
            "--output-format",
            "parquet",
            "--workers",
            "2",
            "--resume",
        )
        == 2
    )
    assert "output.arrow_schema_sha256" in capsys.readouterr().err


def test_jsonl_late_key_uses_parent_schema_in_all_workers(
    tmp_path: Path, fake: Callable[..., list[str]]
) -> None:
    pytest.importorskip("pyarrow")
    fake()
    src = tmp_path / "input.jsonl"
    rows = [{"id": i, "text": f"文{i}"} for i in range(1002)]
    rows[1001]["late"] = True
    src.write_text("".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows), "utf-8")
    expected = tmp_path / "single.parquet"
    parallel = tmp_path / "parallel.parquet"
    common = (
        "--output-format",
        "parquet",
        "--fields",
        "pron",
        "--on-input-error",
        "skip",
    )
    assert _run(str(src), "-o", str(expected), *common) == 0
    assert _run(str(src), "-o", str(parallel), *common, "--workers", "2") == 0
    assert parallel.read_bytes() == expected.read_bytes()


def test_parquet_output_is_supported_by_the_cli(
    tmp_path: Path, fake: Callable[..., list[str]]
) -> None:
    fake()
    src = _numbered(tmp_path, 5)
    out = tmp_path / "out.parquet"
    assert _run(str(src), "-o", str(out), "--workers", "2") == 0
    assert out.exists()


@pytest.mark.parametrize("compressed", [False, True])
def test_resume_checks_extra_input_bytes(
    tmp_path: Path, fake: Callable[..., list[str]], compressed: bool
) -> None:
    import gzip

    paths = [tmp_path / (name + (".txt.gz" if compressed else ".txt")) for name in ("a", "b")]

    def write(path: Path, value: bytes) -> None:
        path.write_bytes(gzip.compress(value, compresslevel=0, mtime=0) if compressed else value)

    write(paths[0], b"ok\n" * 15)
    write(paths[1], b"old\n" * 10 + b"stop\n")
    out = tmp_path / "result.jsonl"
    args = [str(paths[0]), "--input-file", str(paths[1]), "-o", str(out), "--workers", "2"]
    fake(interrupt_at="stop")
    assert _run(*args) == 130
    before = paths[1].stat()
    write(paths[1], b"new\n" * 10 + b"stop\n")
    os.utime(paths[1], ns=(before.st_atime_ns, before.st_mtime_ns))
    assert paths[1].stat().st_size == before.st_size
    seen = fake()
    assert _run(*args, "--resume") == 2
    assert not seen
    assert not out.exists()


def test_stale_stage_reclaimed_only_under_run_lock(
    tmp_path: Path, fake: Callable[..., list[str]]
) -> None:
    import gzip

    src = tmp_path / "source.txt.gz"
    src.write_bytes(gzip.compress(b"hello\n" * 12))
    out = tmp_path / "out.jsonl"
    args = [str(src), "-o", str(out), "--workers", "2"]
    fake()
    parts = _parallel.parts_dir(out)
    parts.mkdir()
    stale = _parallel._new_stage(parts)
    marker = parts / ".pymecari-stage-other.tmp"
    marker.write_bytes(b"keep")
    with _parallel._lock(parts / _parallel.RUN_LOCK, 0) as locked:
        assert locked
        assert _run(*args) == 2
        assert stale.exists()
    assert _run(*args) == 2
    assert marker.read_bytes() == b"keep"
    assert not stale.exists()
    marker.unlink()
    assert _run(*args) == 0
    assert not parts.exists()


def test_source_replaced_before_merge(
    tmp_path: Path, fake: Callable[..., list[str]], monkeypatch: pytest.MonkeyPatch
) -> None:
    fake()
    src = _numbered(tmp_path)
    out = tmp_path / "out.jsonl"
    original = _parallel._Run._merge

    def replace(run: _parallel._Run) -> tuple[int, int, int]:
        before = src.stat()
        src.write_bytes(src.read_bytes().replace(b"1", b"2"))
        os.utime(src, ns=(before.st_atime_ns, before.st_mtime_ns))
        return original(run)

    monkeypatch.setattr(_parallel._Run, "_merge", replace)
    assert _run(str(src), "-o", str(out), "--workers", "2") == 1
    assert not out.exists()
