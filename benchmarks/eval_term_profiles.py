"""Measure fixed dictionary coverage. These are editorial preferences, not model training data."""

import csv
import hashlib
import json
import sys
from collections import Counter
from pathlib import Path

from pymecari import Analyzer, ContextDictionary

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from benchmarks.eval_adaptation import snapshot, target_pron
from examples.term_profiles import profile


def main():
    source = ROOT / "benchmarks/data/readings_holdout_v3.tsv"
    rows = list(csv.DictReader(source.read_text(encoding="utf-8").splitlines(), delimiter="\t"))
    sentences = [r["text"] for r in rows]
    if len(set(sentences)) != len(rows) or len(rows) != 32:
        raise ValueError("unexpected or duplicate test rows")
    existing = ContextDictionary.load(ROOT / "benchmarks/data/adaptation.context.json")
    rules = ContextDictionary([*profile(currency=False), *existing], normalize=True)
    with Analyzer("prons_pitch", offline=True) as a:
        original = a.analyze_batch(sentences, num_threads=1)
        after = a.analyze_batch_with(sentences, dictionary=rules, num_threads=2)
        if after != [a.analyze_with(text, dictionary=rules) for text in sentences]:
            raise ValueError("batch mismatch")
    counts = Counter()
    changes = []
    for idx, (row, x, y) in enumerate(zip(rows, original, after, strict=True), 1):
        if row["group"] == "control":
            counts["controls"] += 1
            if rules.find(x.text) or snapshot(x) != snapshot(y):
                changes.append(idx)
            continue
        if x.text.count(row["target"]) != 1:
            raise ValueError(f"ambiguous annotation on row {idx}")
        counts["targets"] += 1
        old = target_pron(x, row["target"])
        new = target_pron(y, row["target"])
        for label, value in (("standard", old), ("profile", new)):
            counts[label + "_unaligned"] += int(value is None)
            counts[label + "_correct"] += int(value == row["pron"])
        if old is not None and new is not None:
            counts[
                ("true_" if (old != new) == (old != row["pron"]) else "false_")
                + ("positive" if old != new else "negative")
            ] += 1
    digest = hashlib.sha256(source.read_bytes().replace(b"\r\n", b"\n")).hexdigest()
    print(json.dumps(dict(sha256=digest, counts=counts, changed_controls=changes), indent=2))
    if changes:
        raise SystemExit("a control was changed")


if __name__ == "__main__":
    main()
