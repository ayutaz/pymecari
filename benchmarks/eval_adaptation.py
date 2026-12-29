"""Compare target readings and unrelated controls against a frozen model.

Run with --base and --candidate pointing to local prons_pitch files. This
diagnostic keeps the original input offsets, including when a token spans
the target boundary. Use the release set only after freezing the candidate.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
from pathlib import Path

from pymecari import AnalysisResult, Analyzer, ContextDictionary, UserDictionary

CASES = Path(__file__).with_name("data") / "adaptation.tsv"


RELEASE_CASES = CASES.with_name("adaptation_release.tsv")
FIXED = {"目下": "もっか", "人気": "にんき"}


def load_cases(path: Path) -> list[dict[str, str]]:
    with path.open(encoding="utf-8", newline="") as stream:
        rows = list(csv.DictReader(stream, delimiter="\t"))
    if rows and set(rows[0]) != {"id", "group", "text", "target", "pron"}:
        raise ValueError(f"{path}: invalid column names")
    ids: set[str] = set()
    texts: set[str] = set()
    for line, row in enumerate(rows, 2):
        if None in row or not all(row.values()):
            raise ValueError(f"{path}:{line}: incomplete row")
        text, target = row["text"], row["target"]
        if row["id"] in ids or text in texts:
            raise ValueError(f"{path}:{line}: duplicate ID or sentence")
        ids.add(row["id"])
        texts.add(text)
        if row["group"] == "target":
            if target not in FIXED or text.count(target) != 1 or row["pron"] == "-":
                raise ValueError(f"{path}:{line}: expected one target and its pronunciation")
        elif any(word in text for word in FIXED):
            raise ValueError(f"{path}:{line}: control contains a target")
        elif row["group"] != "control" or target != "-" or row["pron"] != "-":
            raise ValueError(f"{path}:{line}: invalid control")
    if {row["group"] for row in rows} != {"target", "control"}:
        raise ValueError("both target and control rows are required")
    return rows


def target_pron(result: AnalysisResult, target: str) -> str | None:
    """Return None for a partial token or unaligned span. Never guess a split."""
    start = result.text.index(target)
    end = start + len(target)
    cursor = start
    pron = []
    for token in result.tokens:
        if token.end <= start or token.start >= end:
            continue
        if token.start != cursor or token.end > end:
            return None
        pron.append(token.pron)
        cursor = token.end
    return "".join(pron) if cursor == end else None


def snapshot(result: AnalysisResult) -> dict:
    return {
        "pron": result.pron,
        "phrases": [[p.start, p.end, p.pron, p.accent_type] for p in result.accent_phrases],
    }


def evaluate(
    rows: list[dict[str, str]],
    base: Analyzer,
    candidate: Analyzer,
    context: ContextDictionary | None = None,
) -> dict:
    dictionary = UserDictionary(FIXED)
    matches = dict.fromkeys(("base", "fixed", "candidate"), 0)
    if context is not None:
        matches["context"] = 0
    unaligned = matches.copy()
    targets, controls, changed_by_context = [], [], []
    for row in rows:
        text = row["text"]
        before, after = base.analyze(text), candidate.analyze(text)
        contextual = base.analyze_with(text, dictionary=context) if context is not None else None
        if row["group"] == "control":
            if contextual is not None and snapshot(before) != snapshot(contextual):
                changed_by_context.append(row["id"])
            controls.append(
                {"id": row["id"], "base": snapshot(before), "candidate": snapshot(after)}
            )
            continue
        fixed = base.analyze_with(text, dictionary=dictionary)
        outputs = {"base": before, "fixed": fixed, "candidate": after}
        if contextual is not None:
            outputs["context"] = contextual
        readings = {key: target_pron(r, row["target"]) for key, r in outputs.items()}
        for key, reading in readings.items():
            matches[key] += reading == row["pron"]
            unaligned[key] += reading is None
        targets.append({"id": row["id"], "expected": row["pron"], "readings": readings})
    return {
        "changed_context_controls": changed_by_context if context is not None else None,
        "matches": matches,
        "unaligned": unaligned,
        "changed_controls": [r["id"] for r in controls if r["base"] != r["candidate"]],
        "targets": targets,
        "controls": controls,
    }


def regression(path: Path, base: Analyzer, candidate: Analyzer, targets: set[str]) -> dict:
    """Count changes on the existing regression corpus without treating them as errors."""
    changes = []
    count = 0
    with path.open(encoding="utf-8") as stream:
        for line in stream:
            item = json.loads(line)
            text = item["text"]
            count += 1
            before, after = snapshot(base.analyze(text)), snapshot(candidate.analyze(text))
            if before != after:
                changes.append(
                    {
                        "id": item["id"],
                        "contains_target": any(t in text for t in targets),
                        "pron_changed": before["pron"] != after["pron"],
                        "phrases_changed": before["phrases"] != after["phrases"],
                    }
                )
    return {
        "total": count,
        "pron_changed": sum(c["pron_changed"] for c in changes),
        "other_pron_changed": sum(c["pron_changed"] and not c["contains_target"] for c in changes),
        "changes": changes,
    }


def sha256(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def validate_release_inputs(base: Path, path: Path) -> None:
    meta = path.parents[2] / "tests/data/golden/meta.json"
    expected = json.loads(meta.read_text(encoding="utf-8"))["models"]["prons_pitch"]["sha256"]
    if sha256(base) != expected:
        raise ValueError("release baseline must match the pinned prons_pitch model")
    if sha256(path) != "564df4d894889494f6e0c06beb162702e41459d81ecaa3dbf08297ef4683ce0c":
        raise ValueError("reserved evaluation set has changed")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base", type=Path, required=True)
    parser.add_argument("--candidate", type=Path, required=True)
    parser.add_argument("--check-controls", action="store_true", help="fail if any control changed")
    parser.add_argument("--regression", type=Path, help="optional JSONL corpus with id and text")
    parser.add_argument(
        "--release-check",
        action="store_true",
        help="evaluate the reserved set and require all targets and controls to pass",
    )
    parser.add_argument("--context-dict", type=Path, help="compare explicit context rules")
    args = parser.parse_args()
    context = ContextDictionary.load(args.context_dict) if args.context_dict else None
    path = RELEASE_CASES if args.release_check else CASES
    if args.release_check:
        try:
            validate_release_inputs(args.base, path)
        except ValueError as exc:
            parser.error(str(exc))
    rows = load_cases(path)
    with (
        Analyzer(model_path=args.base, offline=True) as base,
        Analyzer(model_path=args.candidate, offline=True) as candidate,
    ):
        if not (base.model_info.has_pitch_accent and candidate.model_info.has_pitch_accent):
            parser.error("both models must include pitch accents")
        report = evaluate(rows, base, candidate, context)
        if args.regression:
            targets = {r["target"] for r in rows if r["group"] == "target"}
            report["regression"] = regression(args.regression, base, candidate, targets)
    report["sha256"] = {
        "cases": sha256(path),
        "base": sha256(args.base),
        "candidate": sha256(args.candidate),
    }
    if args.regression:
        report["sha256"]["regression"] = sha256(args.regression)
    if args.context_dict:
        report["sha256"]["context"] = sha256(args.context_dict)
    report["cases"] = path.name
    print(json.dumps(report, ensure_ascii=False, indent=2))
    if args.release_check and report["matches"]["candidate"] != len(report["targets"]):
        raise SystemExit(1)
    if (args.release_check or args.check_controls) and (
        report["changed_controls"] or report["changed_context_controls"]
    ):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
