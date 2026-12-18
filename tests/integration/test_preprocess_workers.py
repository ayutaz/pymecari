"""``pymecari preprocess --workers``: real worker processes, real native library and model.

The output of a parallel run must be byte-identical to a single-process run, also
after the run was stopped (SIGTERM on POSIX; the parent killed on Windows) and resumed.
"""

from __future__ import annotations

import json
import os
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest

pytestmark = pytest.mark.model("prons_pitch")

SENTENCES = Path(__file__).resolve().parent.parent / "data" / "test_sentences.tsv"


def _texts() -> list[str]:
    out = []
    for line in SENTENCES.read_text(encoding="utf-8").splitlines()[1:]:
        if line and not line.startswith("#"):
            out.append(line.split("\t")[2])
    return out


def _corpus(n: int) -> list[str]:
    texts = _texts()
    lines = []
    for i in range(n):
        a, b = texts[i % len(texts)], texts[(i * 7 + 3) % len(texts)]
        lines.append(a if i % 3 else a + b)
        if i % 97 == 0:
            lines.append("")
    return lines


def _preprocess(*args: str, timeout: float = 600) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-m", "pymecari", "preprocess", *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=timeout,
        check=False,
    )


@pytest.mark.parametrize("fmt", ["txt", "jsonl", "csv"])
def test_workers_output_is_identical(tmp_path: Path, fmt: str) -> None:
    lines = _corpus(900)
    src = tmp_path / f"in.{fmt}"
    if fmt == "txt":
        src.write_text("\n".join(lines), encoding="utf-8")  # no trailing newline
    elif fmt == "jsonl":
        src.write_text(
            "".join(
                json.dumps({"id": i, "text": t}, ensure_ascii=False) + "\n"
                for i, t in enumerate(lines)
            ),
            encoding="utf-8",
        )
    else:
        quoted = [t.replace('"', '""') for t in lines]
        rows = ["id,text"] + [
            f'{i},"{t}\n{t}"' if i % 11 == 0 else f'{i},"{t}"' for i, t in enumerate(quoted)
        ]
        src.write_text("\r\n".join(rows) + "\r\n", encoding="utf-8")
    fields = ["--fields", "pron,accent,phonemes"]
    single = tmp_path / f"single.{fmt}.out"
    r = _preprocess(str(src), "-o", str(single), "-t", "1", *fields)
    assert r.returncode == 0, r.stderr
    out = tmp_path / f"parallel.{fmt}.out"
    r = _preprocess(str(src), "-o", str(out), "--workers", "3", "-t", "1", *fields)
    assert r.returncode == 0, r.stderr
    assert out.read_bytes() == single.read_bytes()
    meta = json.loads((tmp_path / f"parallel.{fmt}.out.meta.json").read_text(encoding="utf-8"))
    single_meta = json.loads((tmp_path / f"single.{fmt}.out.meta.json").read_text("utf-8"))
    assert meta["settings"] == single_meta["settings"]
    assert meta["records"] == single_meta["records"]
    assert len(meta["parallel"]["shards"]) == 3
    assert not (tmp_path / f"parallel.{fmt}.out.parts").exists()


def test_workers_stop_and_resume(tmp_path: Path) -> None:
    src = tmp_path / "in.txt"
    # Large enough that no shard can finish between the first checkpoint and the stop
    # (3,000 lines did on a fast runner: every shard was done before SIGTERM arrived).
    src.write_text("\n".join(_corpus(12000)) + "\n", encoding="utf-8")
    single = tmp_path / "single.jsonl"
    # The reference: the output does not depend on the thread count.
    r = _preprocess(str(src), "-o", str(single), "-t", "4")
    assert r.returncode == 0, r.stderr

    out = tmp_path / "out.jsonl"
    parts = tmp_path / "out.jsonl.parts"
    cmd = [sys.executable, "-m", "pymecari", "preprocess", str(src), "-o", str(out)]
    cmd += ["--workers", "3", "-t", "1", "--checkpoint-every", "100"]
    proc = subprocess.Popen(cmd, stderr=subprocess.PIPE, text=True, encoding="utf-8")
    deadline = time.monotonic() + 300
    while time.monotonic() < deadline and proc.poll() is None:
        if any(parts.glob("part-*.ckpt.json")):
            break
        time.sleep(0.05)
    assert proc.poll() is None, "finished before it could be stopped"
    if os.name == "posix":
        proc.send_signal(signal.SIGTERM)  # e.g. a batch scheduler's time limit
        expected_status = 143
    else:
        proc.terminate()  # TerminateProcess: the workers notice that their parent is gone
        expected_status = 1
    _, err = proc.communicate(timeout=300)
    assert proc.returncode == expected_status, err
    assert not out.exists()
    manifest = json.loads((parts / "manifest.json").read_text(encoding="utf-8"))
    assert any(s["status"] != "done" for s in manifest["shards"])
    # Workers of a killed parent stop by themselves; their shard locks show when they are gone.
    from pymecari import _parallel

    deadline = time.monotonic() + 120
    while _parallel._busy_shard_locks(parts) and time.monotonic() < deadline:
        time.sleep(0.1)

    r = _preprocess(str(src), "-o", str(out), "--workers", "2", "-t", "1", "--resume")
    assert r.returncode == 0, r.stderr
    assert out.read_bytes() == single.read_bytes()
    assert not parts.exists()


def test_workers_with_user_dict_and_shared_cache(tmp_path: Path) -> None:
    src = tmp_path / "in.txt"
    lines = _corpus(300)
    lines[::7] = ["猫と東京タワー"] * len(lines[::7])
    src.write_text("\n".join(lines) + "\n", encoding="utf-8")
    udict = tmp_path / "dict.tsv"
    udict.write_text("東京タワー\tとうきょうたわー\t5\n", encoding="utf-8")
    common = ["--fields", "pron,accent", "--user-dict", str(udict), "-t", "1"]
    single = tmp_path / "single.jsonl"
    r = _preprocess(str(src), "-o", str(single), *common)
    assert r.returncode == 0, r.stderr
    assert "とうきょうたわー" in single.read_text(encoding="utf-8")
    cache = tmp_path / "cache.sqlite"
    for i in range(2):  # the second run reads every text from the shared cache
        out = tmp_path / f"out{i}.jsonl"
        r = _preprocess(str(src), "-o", str(out), "--workers", "3", "--cache", str(cache), *common)
        assert r.returncode == 0, r.stderr
        assert out.read_bytes() == single.read_bytes()
