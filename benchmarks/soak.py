"""Long-running (soak) test: stream a corpus repeatedly through ``analyze_iter``.

Every round re-creates the Analyzer, analyzes the next 200,000 lines (wrapping around
at the end of the file), and checks that the output digest of a fixed sample (the
first 2,000 lines) is unchanged. RSS and counters are appended to LOG as JSON lines
about every minute; the final line is printed. Linux only (reads /proc).

    python benchmarks/soak.py SECONDS CORPUS.txt LOG.jsonl     # SOAK_THREADS (default 8)
"""

from __future__ import annotations

import hashlib
import json
import os
import resource
import sys
import threading
import time

import pymecari

CHUNK = 200_000
SAMPLE = 2_000


def rss_kb() -> int:
    with open("/proc/self/status", encoding="ascii") as f:
        for line in f:
            if line.startswith("VmRSS:"):
                return int(line.split()[1])
    return -1


def fd_count() -> int:
    """Return the process' open descriptor count where the OS exposes it."""
    try:
        return len(os.listdir("/proc/self/fd"))
    except OSError:
        # Windows and restricted containers do not expose /proc.  Keep the
        # field present so log consumers can distinguish unavailable from 0.
        return -1


def digest(analyzer: pymecari.Analyzer, texts: list[str], threads: int) -> str:
    h = hashlib.sha256()
    for r in analyzer.analyze_iter(texts, num_threads=threads):
        h.update(json.dumps(r.to_dict(), ensure_ascii=False, sort_keys=True).encode())
    return h.hexdigest()


def main() -> int:
    duration, corpus, log = float(sys.argv[1]), sys.argv[2], sys.argv[3]
    threads = int(os.environ.get("SOAK_THREADS", "8"))
    with open(corpus, encoding="utf-8") as f:
        sample = [line.rstrip("\n") for _, line in zip(range(SAMPLE), f, strict=False)]
    state = {"records": 0, "errors": 0, "rounds": 0, "digest_ok": 0, "digest_bad": 0}
    t0 = time.time()
    stop = threading.Event()

    def logger() -> None:
        with open(log, "a", encoding="utf-8") as out:
            while not stop.is_set():
                row = {
                    "t": round(time.time() - t0),
                    "rss_kb": rss_kb(),
                    "fd_count": fd_count(),
                    **state,
                }
                out.write(json.dumps(row) + "\n")
                out.flush()
                stop.wait(60)

    threading.Thread(target=logger, daemon=True).start()
    with pymecari.Analyzer("prons_pitch") as a:
        ref = digest(a, sample, threads)
    with open(corpus, encoding="utf-8") as f:
        while time.time() - t0 < duration:
            batch = [line.rstrip("\n") for _, line in zip(range(CHUNK), f, strict=False)]
            if not batch:
                f.seek(0)
                continue
            with pymecari.Analyzer("prons_pitch") as a:
                for r in a.analyze_iter(batch, num_threads=threads, on_error="return"):
                    if isinstance(r, Exception):
                        state["errors"] += 1
                    state["records"] += 1
                ok = digest(a, sample, threads) == ref
            state["digest_ok" if ok else "digest_bad"] += 1
            state["rounds"] += 1
    stop.set()
    final = {
        "final": True,
        "t": round(time.time() - t0),
        "rss_kb": rss_kb(),
        "fd_count": fd_count(),
        "maxrss_kb": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
        **state,
    }
    print(json.dumps(final))
    return 0 if state["errors"] == 0 and state["digest_bad"] == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
