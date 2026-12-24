"""Sample aggregate process-tree PSS and USS on Linux with cached Tenji models."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import platform
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import psutil

from pymecari import cli, models

BRAILLE = "⠞⠒⠈⠪⠒⠎⠀⠼⠃⠉⠩"
CASES = {
    "forward": ("東京の23区", "tenji,tenji_edits", BRAILLE),
    "aligned": ("東京の23区", "tenji,tenji_edits", BRAILLE),
    "reverse": (BRAILLE, "tenji_hiragana,tenji_hiragana_edits", "とーきょーの　23く"),
}
ROWS = 4000
WORKERS = 2


def measure(folder: Path, case: str) -> dict:
    text, fields, expected = CASES[case]
    src, dest = folder / "input.jsonl", folder / "output.jsonl"
    with src.open("w", encoding="utf8") as stream:
        for idx in range(ROWS):
            print(json.dumps({"id": idx, "text": text}, ensure_ascii=False), file=stream)
    args = argparse.Namespace(
        model="tenji", model_path=None, fields=fields, use_pron_aligner=case == "aligned"
    )
    model_bytes, shared = cli._model_budget(args, True)
    env = {**os.environ, "PYMECARI_OFFLINE": "1", "PYMECARI_MMAP": "1"}
    if case == "reverse":
        env["PYMECARI_CACHE_DIR"] = str(folder / "empty")
    command = [
        sys.executable,
        "-m",
        "pymecari",
        "preprocess",
        str(src),
        "-o",
        str(dest),
        "--offline",
        "--model",
        "tenji",
        "--fields",
        fields,
        "--workers",
        str(WORKERS),
        "--shards",
        "2",
        "-t",
        "1",
        "--batch-size",
        "128",
        "--memory-limit",
        "1GiB",
    ]
    if case == "aligned":
        command.append("--use-pron-aligner")
    peaks = {"pss": 0, "uss": 0, "rss": 0}
    samples = concurrent = 0
    started = time.monotonic()
    with subprocess.Popen(command, env=env) as process:
        parent = psutil.Process(process.pid)
        while process.poll() is None:
            total = dict.fromkeys(peaks, 0)
            count = 0
            try:
                for child in [parent, *parent.children(recursive=True)]:
                    mem = child.memory_full_info()
                    for key in peaks:
                        total[key] += getattr(mem, key)
                    if child != parent and "spawn_main" in " ".join(child.cmdline()):
                        count += 1
            except psutil.NoSuchProcess:
                continue
            samples += 1
            concurrent += int(count >= WORKERS)
            for key, value in peaks.items():
                peaks[key] = max(value, total[key])
            time.sleep(0.05)
        if process.returncode:
            raise subprocess.CalledProcessError(process.returncode, command)
    seconds = time.monotonic() - started
    digest = verify(dest, fields, expected, case)
    return {
        "case": case,
        "fields": fields,
        "rows": ROWS,
        "samples": samples,
        "samples_with_both_workers": concurrent,
        "peak_bytes": peaks,
        "wall_seconds": round(seconds, 3),
        "shared_model_budget": shared,
        "estimated_model_bytes": model_bytes,
        "output_sha256": digest,
    }


def verify(dest: Path, fields: str, expected: str, case: str) -> str:
    digest = hashlib.sha256()
    field, edits = fields.split(",")
    with dest.open("rb") as output:
        for i in range(ROWS):
            line = next(output)
            digest.update(line)
            row = json.loads(line)
            if row["id"] != i or row[field] != expected or not row[edits]:
                raise ValueError(f"unexpected {case} row {i}")
        if output.read(1):
            raise ValueError("extra rows")
    return digest.hexdigest()


def main() -> None:
    results = []
    for case in CASES:
        with tempfile.TemporaryDirectory() as scratch:
            results.append(measure(Path(scratch), case))
    print(
        json.dumps(
            {
                "platform": platform.system() + " " + platform.machine(),
                "python": platform.python_version(),
                "source": os.environ.get("BENCH_SOURCE"),
                "cpu": next(
                    (
                        line.split(":", 1)[1].strip()
                        for line in Path("/proc/cpuinfo").read_text().splitlines()
                        if line.startswith("model name")
                    ),
                    None,
                ),
                "psutil": psutil.__version__,
                "sample_interval_s": 0.05,
                "workers": WORKERS,
                "threads": 1,
                "batch": 128,
                "memory_target": "1GiB",
                "model_tag": models.resolve_model("tenji").release,
                "whitespace_tag": models.resolve_model("tenji_whitespace").release,
                "input": "one repeated sentence per direction, no result cache",
                "native_sha256": hashlib.sha256(
                    Path(os.environ["PYMECARI_NATIVE_LIB"]).read_bytes()
                ).hexdigest(),
                "results": results,
            },
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
