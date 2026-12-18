"""``pymecari preprocess``: compressed text input, output format detection, no pyarrow.

Fake engine; no native library and no pyarrow needed (zstd tests are marked ``zstd``).
"""

from __future__ import annotations

import gzip
import json
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from pymecari import cli


@pytest.fixture
def fake(monkeypatch: pytest.MonkeyPatch, make_analyzer: Callable[..., Any]) -> Callable[..., None]:
    def install(interrupt_at: str | None = None) -> None:
        def delay(text: str) -> None:
            if interrupt_at is not None and text == interrupt_at:
                raise KeyboardInterrupt

        def factory(model: str = "prons_pitch", **_: Any) -> Any:
            return make_analyzer(model, delay=delay)

        monkeypatch.setattr(cli, "Analyzer", factory)

    return install


def _run(*args: str | Path) -> int:
    return cli.main(["preprocess", *map(str, args)])


def _jsonl_bytes(n: int = 40) -> bytes:
    lines = [json.dumps({"id": i, "text": f"文{i}"}, ensure_ascii=False) for i in range(n)]
    return ("\n".join(lines) + "\n").encode()


@pytest.mark.parametrize("name", ["in.jsonl.gz", "in.jsonl"])  # detected from the bytes
def test_gzip_jsonl_input_and_resume(tmp_path: Path, fake: Callable[..., None], name: str) -> None:
    plain = tmp_path / "plain.jsonl"
    plain.write_bytes(_jsonl_bytes())
    src = tmp_path / "gz" / name
    src.parent.mkdir()
    src.write_bytes(gzip.compress(_jsonl_bytes()))
    fake()
    clean = tmp_path / "clean.jsonl"
    assert _run(plain, "-o", clean, "--fields", "pron,moras") == 0
    out = tmp_path / "out.jsonl"
    args = [
        src,
        "-o",
        out,
        "--fields",
        "pron,moras",
        "--batch-size",
        "2",
        "--checkpoint-every",
        "3",
    ]
    fake(interrupt_at="文23")
    assert _run(*args) == 130
    ckpt = json.loads((tmp_path / "out.jsonl.ckpt.json").read_text(encoding="utf-8"))
    assert ckpt["settings"]["input"]["compression"] == "gzip"
    fake()
    assert _run(*args, "--resume") == 0  # re-reads the compressed input up to the checkpoint
    assert out.read_bytes() == clean.read_bytes()


def test_gzip_csv_and_txt(tmp_path: Path, fake: Callable[..., None]) -> None:
    fake()
    src = tmp_path / "in.csv.gz"
    src.write_bytes(gzip.compress("id,text\n1,あ\n2,い\n".encode()))
    out = tmp_path / "out.csv"
    assert _run(src, "-o", out) == 0
    assert out.read_text(encoding="utf-8") == "id,text,pron\n1,あ,あ\n2,い,い\n"
    txt = tmp_path / "in.txt.gz"
    txt.write_bytes(gzip.compress("う\nえ\n".encode()))
    assert _run(txt, "-o", tmp_path / "t.jsonl") == 0
    assert (tmp_path / "t.jsonl").read_text(encoding="utf-8").splitlines() == [
        '{"text":"う","pron":"う"}',
        '{"text":"え","pron":"え"}',
    ]
    # --compression none reads the bytes as they are.
    assert _run(txt, "-o", tmp_path / "raw.jsonl", "--compression", "none", "--format", "csv") == 2


def test_damaged_gzip_is_an_input_error(
    tmp_path: Path, fake: Callable[..., None], capsys: pytest.CaptureFixture[str]
) -> None:
    fake()
    data = gzip.compress(_jsonl_bytes(2000))
    truncated = tmp_path / "cut.jsonl.gz"
    truncated.write_bytes(data[: len(data) // 2])
    assert _run(truncated, "-o", tmp_path / "o.jsonl") == 2
    assert "damaged compressed input" in capsys.readouterr().err
    corrupt = tmp_path / "bad.jsonl.gz"
    corrupt.write_bytes(data[:20] + b"\x00" * 64 + data[84:])
    assert _run(corrupt, "-o", tmp_path / "p.jsonl") == 2
    assert "damaged compressed input" in capsys.readouterr().err


@pytest.mark.zstd
def test_zstd_input(tmp_path: Path, fake: Callable[..., None]) -> None:
    try:
        from compression import zstd  # type: ignore[import-not-found,unused-ignore]

        compress = zstd.compress
    except ImportError:
        import zstandard  # type: ignore[import-not-found,unused-ignore]

        compress = zstandard.ZstdCompressor().compress
    fake()
    plain = tmp_path / "plain.jsonl"
    plain.write_bytes(_jsonl_bytes())
    src = tmp_path / "in.jsonl.zst"
    src.write_bytes(compress(_jsonl_bytes()))
    clean = tmp_path / "clean.jsonl"
    assert _run(plain, "-o", clean) == 0
    out = tmp_path / "out.jsonl"
    args = [src, "-o", out, "--batch-size", "2", "--checkpoint-every", "3"]
    fake(interrupt_at="文17")
    assert _run(*args) == 130
    fake()
    assert _run(*args, "--resume") == 0
    assert out.read_bytes() == clean.read_bytes()


def test_zstd_without_support_is_a_usage_error(
    tmp_path: Path,
    fake: Callable[..., None],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    fake()
    monkeypatch.setitem(sys.modules, "compression.zstd", None)
    monkeypatch.setitem(sys.modules, "zstandard", None)
    src = tmp_path / "in.jsonl.zst"
    src.write_bytes(b"\x28\xb5\x2f\xfd" + b"\x00" * 16)
    assert _run(src, "-o", tmp_path / "o.jsonl") == 2
    assert 'pip install "pymecari[zstd]"' in capsys.readouterr().err


def test_output_format_from_the_output_name(tmp_path: Path, fake: Callable[..., None]) -> None:
    fake()
    src = tmp_path / "in.txt"
    src.write_text("あ\n", encoding="utf-8")
    assert _run(src, "-o", tmp_path / "o.tsv") == 0
    assert (tmp_path / "o.tsv").read_text(encoding="utf-8") == "text\tpron\nあ\tあ\n"
    assert _run(src, "-o", tmp_path / "o.out") == 0  # unknown suffix: JSONL
    assert (tmp_path / "o.out").read_text(encoding="utf-8") == '{"text":"あ","pron":"あ"}\n'
    csv_src = tmp_path / "in.csv"
    csv_src.write_text("text\nい\n", encoding="utf-8")
    assert _run(csv_src, "-o", tmp_path / "c.jsonl") == 0
    assert (tmp_path / "c.jsonl").read_text(encoding="utf-8") == '{"text":"い","pron":"い"}\n'


def test_compressed_output_is_refused(
    tmp_path: Path, fake: Callable[..., None], capsys: pytest.CaptureFixture[str]
) -> None:
    fake()
    src = tmp_path / "in.txt"
    src.write_text("あ\n", encoding="utf-8")
    assert _run(src, "-o", tmp_path / "o.jsonl.gz") == 2
    assert "compressed output (.gz) is not supported" in capsys.readouterr().err
    assert not (tmp_path / "o.jsonl.gz").exists()


@pytest.mark.parametrize(
    "args",
    [
        ["in.parquet", "-o", "out.jsonl"],
        ["in.txt", "-o", "out.parquet"],
        ["in.txt", "-o", "out.x", "--output-format", "arrow"],
    ],
)
def test_missing_pyarrow_is_a_usage_error(
    tmp_path: Path,
    fake: Callable[..., None],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    args: list[str],
) -> None:
    fake()
    monkeypatch.setitem(sys.modules, "pyarrow", None)  # import pyarrow raises ImportError
    (tmp_path / "in.txt").write_text("あ\n", encoding="utf-8")
    (tmp_path / "in.parquet").write_bytes(b"PAR1")
    monkeypatch.chdir(tmp_path)
    assert _run(*args) == 2
    err = capsys.readouterr().err
    assert "need pyarrow" in err
    assert 'pip install "pymecari[parquet]"' in err
    assert "Traceback" not in err
    assert sorted(p.name for p in tmp_path.iterdir()) == ["in.parquet", "in.txt"]


def test_importing_pymecari_does_not_import_pyarrow() -> None:
    import subprocess

    code = "import sys, pymecari, pymecari.cli; print('pyarrow' in sys.modules)"
    out = subprocess.run(
        [sys.executable, "-c", code], capture_output=True, text=True, check=True
    ).stdout
    assert out.strip() == "False"
