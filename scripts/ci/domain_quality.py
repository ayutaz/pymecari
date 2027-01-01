"""Compare the model and opt-in profile on a fixed, paired synthetic set."""

import csv
import hashlib
import json
from collections import Counter
from pathlib import Path

from pymecari import Analyzer, models
from pymecari._quality import score, span_pron
from pymecari.profiles import profile

DATA = Path(__file__).resolve().parents[2] / "benchmarks/data"
DIGEST = "ba29e76f2d5c7dfc04c52918b2deac8a778c03895617fed64093aa67e5c176e4"


def fixtures():
    raw = (DATA / "domain_holdout.tsv").read_text(encoding="utf-8")
    if hashlib.sha256(raw.encode()).hexdigest() != DIGEST:
        raise ValueError("domain evaluation set changed")
    cases = list(csv.DictReader(raw.splitlines(), delimiter="\t"))
    fit = [
        json.loads(line)
        for name in ("adaptation_train", "quality_train", "adaptation_dev", "quality_dev")
        for line in (DATA / (name + ".jsonl")).read_text(encoding="utf-8").splitlines()
    ]
    seen = {row["text"] for row in fit}
    for row in cases:
        if row["text"] in seen or row["text"].count(row["surface"]) != 1:
            raise ValueError("duplicate or ambiguous domain example")
        seen.add(row["text"])
        row["unseen"] = not any(row["surface"] in item["text"] for item in fit)
    return cases


def measure(row, result, kind):
    start = row["text"].index(row["surface"])
    end = start + len(row["surface"])
    accent = None if row["accent"] == "-" else int(row["accent"])
    actual = span_pron(result, start, end)
    expected = row[kind].split(",")
    values = score(result, start, end, expected[0], accent)
    return dict(
        actual=actual,
        strict_reading=actual == row["reading"].split(",")[0],
        strict_model=values.pop("pron"),
        accepted=actual in expected,
        **values,
    )


def evaluate(model):
    rows = fixtures()
    texts = [r["text"] for r in rows]
    rules = profile(texts)
    kind = "reading" if model.startswith("readings") else "pron"
    results = {}
    counters = {}
    with Analyzer(model, offline=True) as analyzer:
        before = analyzer.analyze_batch(texts, num_threads=1)
        after = analyzer.analyze_batch_with(texts, dictionary=rules, num_threads=2)
    for number, (row, x, y) in enumerate(zip(rows, before, after, strict=True), 2):
        base, current = (measure(row, z, kind) for z in (x, y))
        delta = int(current["accepted"]) - int(base["accepted"])
        status = {1: "gain", 0: "same", -1: "loss"}[delta]
        reason = (
            "correct"
            if current["accepted"]
            else ("unaligned" if current["actual"] is None else "different")
        )
        results[number] = dict(
            domain=row["domain"],
            unseen=row["unseen"],
            base=base,
            profile=current,
            status=status,
            reason=reason,
        )
        for group in ("total", row["domain"], "unseen" if row["unseen"] else "seen"):
            count = counters.setdefault(group, Counter())
            count.update(["rows", status, reason])
            for label, values in (("base", base), ("profile", current)):
                for metric, val in values.items():
                    if metric != "actual":
                        count[f"{label}.{metric}.{val}"] += 1
    print(model, dict(counters["total"]))
    return dict(counts=counters, rows=results)


BASELINE = DATA / "domain_baseline.json"
METRICS = ("strict_model", "accepted", "boundary", "accent")


def snapshot(domains):
    """Encode each scored TSV line in order, retaining inapplicable metrics."""
    matrix = {}
    expected = list(range(2, len(fixtures()) + 2))
    for name in ("readings_pitch", "prons_pitch"):
        rows = {int(i): r for i, r in domains[name]["rows"].items()}
        if sorted(rows) != expected:
            raise ValueError(f"incomplete domain results for {name}")
        for label in ("base", "profile"):
            for metric in METRICS:
                cells = []
                for i in expected:
                    value = rows[i][label].get(metric)
                    if value is None and metric not in {"boundary", "accent"}:
                        raise ValueError(f"missing {metric} on line {i}")
                    cells.append("1" if value is True else "0" if value is False else "-")
                matrix[f"{name}.{label}.{metric}"] = "".join(cells)
    return dict(fixture_sha256=DIGEST, release=models.MODEL_RELEASE, matrix=matrix)


def compare(domains, reference):
    current = snapshot(domains)
    if any(reference[key] != current[key] for key in ("fixture_sha256", "release")):
        raise ValueError("incompatible quality baseline")
    if current["matrix"].keys() != reference["matrix"].keys():
        raise ValueError("incomplete quality baseline")
    gains = {}
    losses = {}
    for key, actual in current["matrix"].items():
        previous = reference["matrix"][key]
        for line, (a, b) in enumerate(zip(previous, actual, strict=True), 2):
            if a not in "10-" or (a == "-") != (b == "-"):
                raise ValueError(f"invalid scoring coverage for {key} at line {line}")
            if a != b:
                (losses if a == "1" else gains).setdefault(key, []).append(line)
    return dict(reference=reference["sha"], gains=gains, losses=losses)


def main():
    return {model: evaluate(model) for model in ("readings_pitch", "prons_pitch")}


if __name__ == "__main__":
    print(json.dumps(main(), ensure_ascii=False))
