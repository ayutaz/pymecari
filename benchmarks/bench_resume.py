"""Linux JSONL recovery benchmark. Keep the temporary corpus out of CI artifacts."""

import argparse
import hashlib
import json
import os
import platform
import signal
import subprocess
import sys
import tempfile
import time
from pathlib import Path

WORDS = ("東京", "千葉", "大阪", "京都", "奈良", "埼玉", "神戸", "横浜")
EVERY = 10000


def digest(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def monitor(cmd, checkpoint, target, interrupt):
    start = time.monotonic()
    first = None
    with subprocess.Popen(cmd) as proc:
        try:
            while proc.poll() is None:
                if checkpoint.is_file():
                    state = json.loads(checkpoint.read_bytes())
                    if state["records"] >= target:
                        first = time.monotonic() - start
                        if interrupt:
                            proc.send_signal(signal.SIGTERM)
                        break
                time.sleep(0.02)
        except BaseException:
            proc.kill()
            raise
        status = proc.wait()
    if status != (143 if interrupt else 0) or first is None:
        raise RuntimeError(f"Missing checkpoint or unexpected exit {status} at {target}")
    return first, time.monotonic() - start


def run(root, rows):
    src = root / "input.jsonl"
    base = root / "base.jsonl"
    dest = root / "resumed.jsonl"
    ckpt = Path(f"{dest}.ckpt.json")
    with src.open("w", encoding="utf-8") as f:
        for i in range(rows):
            f.write(f'{{"id":{i},"text":"{WORDS[i % len(WORDS)]}"}}\n')
    cmd = [
        sys.executable,
        "-m",
        "pymecari",
        "preprocess",
        str(src),
        "--offline",
        "-m",
        "prons_pitch",
        "--fields",
        "pron",
        "--batch-size",
        "512",
        "-t",
        "4",
        "--checkpoint-every",
        str(EVERY),
        "--keep-checkpoint",
        "-o",
    ]
    start = time.monotonic()
    subprocess.run([*cmd, str(base)], check=True)
    baseline = time.monotonic() - start
    _, elapsed = monitor([*cmd, str(dest)], ckpt, rows * 9 // 10, True)
    state = json.loads(ckpt.read_bytes())
    saved = state["records"]
    if (
        state["complete"]
        or not rows * 9 // 10 <= saved < rows - EVERY
        or not 0 < state["input_offset"] < src.stat().st_size
        or state["output_bytes"] > dest.stat().st_size
    ):
        raise RuntimeError("Invalid interruption state")
    first, total = monitor([*cmd, str(dest), "--resume"], ckpt, saved + EVERY, False)
    for path in (base, dest):
        meta = json.loads(Path(f"{path}.meta.json").read_bytes())
        if (meta["records"], meta["errors"], meta["input_errors"], meta["input_exhausted"]) != (
            rows,
            0,
            0,
            True,
        ):
            raise RuntimeError("Incomplete processing")
    output = digest(dest)
    if output != digest(base):
        raise RuntimeError("Resumed output differs from uninterrupted output")
    with dest.open("rb") as f:
        count = 0
        for count, line in enumerate(f, 1):
            row = json.loads(line)
            if row["id"] != count - 1 or not row["pron"]:
                raise RuntimeError(f"Invalid record {count}")
        if count != rows:
            raise RuntimeError("Incorrect output length")
    return dict(
        sha=os.getenv("GITHUB_SHA"),
        platform=platform.platform(),
        python=platform.python_version(),
        cpu=next(
            (
                line.split(":", 1)[1].strip()
                for line in Path("/proc/cpuinfo").read_text().splitlines()
                if line.startswith("model name")
            ),
            platform.machine(),
        ),
        arguments=cmd[4:-1],
        rows=rows,
        distinct_texts=len(WORDS),
        saved=saved,
        input_offset=state["input_offset"],
        baseline_s=baseline,
        interrupted_s=elapsed,
        resume_first_checkpoint_s=first,
        resume_total_s=total,
        input_sha256=digest(src),
        output_sha256=output,
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rows", type=int, default=10_000_000)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    if args.rows < 10**6 or sys.platform != "linux":
        parser.error("use Linux and at least one million rows")
    with tempfile.TemporaryDirectory() as tmp:
        report = run(Path(tmp), args.rows)
    args.out.mkdir(parents=True, exist_ok=True)
    data = json.dumps(report, indent=2)
    print(data)
    (args.out / "resume.json").write_text(data + "\n", encoding="utf-8")
