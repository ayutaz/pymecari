"""Compare the 0.6 exhaustive duplicate search with the indexed implementation."""

from __future__ import annotations

import argparse
import difflib
import json
import statistics
import time
from pathlib import Path

import eval_external

from pymecari.training import TrainingExample, _normal_form, find_near_duplicates


def exhaustive(rows: list[TrainingExample]) -> list[tuple[str, str, float]]:
    texts = [_normal_form(row.text) for row in rows]
    result = []
    for i, text in enumerate(texts):
        for j in range(i + 1, len(rows)):
            if rows[i].text == rows[j].text:
                continue
            ratio = difflib.SequenceMatcher(None, text, texts[j], autojunk=False).ratio()
            if ratio >= 0.9:
                result.append((rows[i].id, rows[j].id, round(ratio, 6)))
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("jvs", type=Path)
    args = parser.parse_args()
    data = eval_external.load("jvs", args.jvs)
    rows = [
        TrainingExample(str(i), t, 0, len(t), t, y, "timing") for i, (t, y) in enumerate(data[:320])
    ]
    for n in (80, 160, 320):
        samples: dict[str, list[float]] = {"old": [], "new": []}
        for repeat in range(5):
            for version in ("old", "new") if repeat % 2 == 0 else ("new", "old"):
                start = time.perf_counter()
                if version == "old":
                    before = exhaustive(rows[:n])
                else:
                    after = [
                        (m.left_id, m.right_id, m.ratio) for m in find_near_duplicates(rows[:n])
                    ]
                samples[version].append(time.perf_counter() - start)
            if before != after:
                raise RuntimeError("duplicate pair order or ratio changed")
        print(
            json.dumps(
                {
                    "rows": n,
                    "pairs": len(before),
                    "samples": samples,
                    "median": {k: statistics.median(v) for k, v in samples.items()},
                }
            )
        )


if __name__ == "__main__":
    main()
