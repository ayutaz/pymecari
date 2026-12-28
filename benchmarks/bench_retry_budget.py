"""Check ordered failure recovery under a planning budget using installed wheels on Linux."""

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
import pymecari


def measure(source, output, workers, retry):
    cmd = [
        sys.executable,
        "-I",
        "-m",
        "pymecari",
        "preprocess",
        str(source),
        "-o",
        str(output),
        "--workers",
        str(workers),
        "-t",
        "1",
        "--shards",
        "16",
        "--fields",
        "pron",
        "--on-error",
        "record",
        "--memory-limit",
        "2GiB",
        "--batch-size",
        "64",
    ]
    if retry:
        cmd += ["--retry-errors", "--replace-fields"]
    before = time.monotonic()
    peak = samples = peak_pss = incomplete = 0
    with tempfile.TemporaryFile() as log, subprocess.Popen(cmd, stderr=log, stdout=log) as proc:
        root = psutil.Process(proc.pid)
        while proc.poll() is None:
            try:
                processes = [root, *root.children(recursive=True)]
                rss = pss = 0
                for p in processes:
                    for line in Path(f"/proc/{p.pid}/smaps_rollup").read_text().splitlines():
                        if line.startswith("Rss:"):
                            rss += int(line.split()[1])
                        elif line.startswith("Pss:"):
                            pss += int(line.split()[1])
                peak = max(peak, rss)
                peak_pss = max(peak_pss, pss)
                samples += 1
            except (OSError, psutil.NoSuchProcess):
                incomplete += 1
            time.sleep(0.05)
        if proc.returncode:
            log.seek(0)
            raise RuntimeError(log.read()[-500:])
    if not samples or not peak_pss:
        raise RuntimeError("no usable memory samples")
    return {
        "workers": workers,
        "retry": retry,
        "seconds": time.monotonic() - before,
        "samples": samples,
        "missed_samples": incomplete,
        "peak_sum_rss_kib": peak,
        "peak_sum_pss_kib": peak_pss,
        "sha256": hashlib.sha256(output.read_bytes()).hexdigest(),
    }


def main():
    count = 10000
    failed = list(range(0, count, 250))
    report = {
        "version": pymecari.__version__,
        "python": platform.python_version(),
        "platform": platform.platform(),
        "cpu_count": os.cpu_count(),
        "rows": count,
        "long_rows_with_injected_retry_marker": len(failed),
        "budget_mib": 2048,
        "runs": [],
    }
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        source = root / "records.jsonl"
        with source.open("w", encoding="utf-8") as stream:
            for i in range(count):
                sentence = "東京の23区。" * (128 if i in failed else 1)
                print(json.dumps({"id": i, "text": sentence}, ensure_ascii=False), file=stream)
        for workers in (1, 2, 4, 8):
            recorded = root / f"record-{workers}.jsonl"
            retried = root / f"retry-{workers}.jsonl"
            marked = root / f"marked-{workers}.jsonl"
            for previous, output, retry in ((source, recorded, False), (marked, retried, True)):
                run = measure(previous, output, workers, retry)
                rows = [json.loads(line) for line in output.read_bytes().splitlines()]
                if [r["id"] for r in rows] != (failed if retry else list(range(count))):
                    raise ValueError("ID order or coverage")
                if any(r.get("error") for r in rows):
                    raise ValueError("unexpected recorded errors")
                if any(not r.get("pron") for r in rows if not r.get("error")):
                    raise ValueError("missing output")
                if retry:
                    if [r["pron"] for r in rows] != expected:
                        raise ValueError("retry output differs from successful inference")
                else:
                    expected = [rows[i]["pron"] for i in failed]
                    for i in failed:
                        rows[i].update(error="injected", pron="stale")
                    with marked.open("w",encoding="utf8") as stream:
                        for row in rows:
                            print(json.dumps(row,ensure_ascii=False),file=stream)
                run["output_rows"] = len(rows)
                report["runs"].append(run)
    Path(sys.argv[1]).write_text(json.dumps(report, indent=2) + "\n", encoding="utf8")


if __name__ == "__main__":
    main()
