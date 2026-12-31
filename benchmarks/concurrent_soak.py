"""Repeated shared-reader and independent lifecycle checks on a free-threaded wheel."""

import hashlib
import json
import resource
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pymecari


def digest(reader, texts):
    result = hashlib.sha256()
    for item in reader.analyze_iter(texts, num_threads=1):
        result.update(json.dumps(item.to_dict(), sort_keys=True).encode())
    return result.hexdigest()


def main():
    corpus, seconds = sys.argv[1:]
    texts = Path(corpus).read_text(encoding="utf-8").splitlines()[:128]
    if not texts or sys._is_gil_enabled():
        raise RuntimeError("expected free-threaded Python and nonempty input")
    started = time.monotonic()
    with pymecari.Analyzer("prons_pitch", offline=True) as base:
        expected = digest(base, texts)

    def compare(shared):
        with pymecari.Analyzer("prons_pitch", offline=True) as local:
            return digest(shared, texts) == expected and digest(local, texts) == expected

    rounds = 0
    with ThreadPoolExecutor(max_workers=4) as pool:
        while time.monotonic() - started < float(seconds) or not rounds:
            with pymecari.Analyzer("prons_pitch", offline=True) as reader:
                if not all(pool.map(compare, [reader] * 4)):
                    raise ValueError("concurrent outputs diverged")
            if not reader.closed or sys._is_gil_enabled():
                raise RuntimeError("unexpected reader lifecycle or GIL state")
            rounds += 1
    print(
        json.dumps(
            dict(
                python=sys.version,
                seconds=time.monotonic() - started,
                rounds=rounds,
                rows=rounds * 8 * len(texts),
                maxrss_kb=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
                digest=expected,
            )
        )
    )


if __name__ == "__main__":
    main()
