"""Same-host offline latency, ordering and scaling probe. Run once per environment."""

import argparse
import hashlib
import json
import os
import platform
import statistics
import sys
import time
from pathlib import Path


def gil():
    return getattr(sys, "_is_gil_enabled", lambda: True)()


def stamp():
    return time.perf_counter_ns() / 1e6


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path)
    parser.add_argument("--label", required=True)
    args = parser.parse_args()
    texts = [
        line.split("\t")[2]
        for line in (Path(__file__).parent / "data" / "hard_readings.tsv")
        .read_text(encoding="utf8")
        .splitlines()
        if line and not line.startswith(("#", "id\t"))
    ]
    report = dict(
        label=args.label,
        python=sys.version,
        platform=platform.platform(),
        cpu=platform.processor(),
        logical=os.cpu_count(),
        gil_before=gil(),
        model="prons",
        inputs=len(texts),
    )
    start = stamp()
    import pymecari as p  # noqa: PLC0415 - isolated backend or timed import

    imported = stamp()
    with p.Analyzer("prons") as analyzer:
        opened = stamp()
        analyzer.reading_batch(texts[:1], num_threads=1)
        first = stamp()
        report.update(
            version=p.__version__,
            import_ms=imported - start,
            open_ms=opened - imported,
            first_ms=first - opened,
        )
        for label, text in [
            ("short", "東京です。"),
            ("dialogue", "今日はどうでしたか？ 明日は晴れるといいですね。"),
            ("long", "次の駅は東京です。お降りの際はお忘れ物にご注意ください。" * 12),
        ]:
            times = []
            for _ in range(3):
                analyzer.analyze(text)
            for _ in range(200):
                t = stamp()
                analyzer.analyze(text)
                times.append(stamp() - t)
            times.sort()
            report[label] = dict(
                chars=len(text),
                samples=200,
                p50_ms=statistics.median(times),
                p95_ms=times[189],
                p99_ms=times[197],
            )
        expected = analyzer.reading_batch(texts, num_threads=1)
        report["output_sha256"] = hashlib.sha256(
            json.dumps(expected, ensure_ascii=False).encode()
        ).hexdigest()
        report["scale_rows_s"] = {}
        for n in (1, 2, 4, 8, 12, 16, 24):
            speeds = []
            for _ in range(3):
                t = stamp()
                output = analyzer.reading_batch(texts, num_threads=n)
                elapsed = stamp() - t
                if output != expected:
                    raise ValueError("batch mismatch")
                speeds.append(1000 * len(texts) / elapsed)
            report["scale_rows_s"][n] = speeds
    report["gil_after"] = gil()
    if report["gil_before"] != report["gil_after"]:
        raise RuntimeError("GIL state changed")
    with args.out.open("x", encoding="utf8") as f:
        json.dump(report, f, indent=2)
        f.write("\n")


if __name__ == "__main__":
    main()
