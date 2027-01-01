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
import platform
from pathlib import Path

from pymecari import AnalysisResult, Analyzer, ContextDictionary, UserDictionary

CASES = Path(__file__).with_name("data") / "adaptation.tsv"


RELEASE_CASES = CASES.with_name("adaptation_release.tsv")
SECOND_CASES = CASES.with_name("adaptation_holdout_v2.tsv")
VALIDATION_CASES = CASES.with_name("adaptation_validation.tsv")
FROZEN = CASES.parents[2] / "docs/benchmarks/v0.6.0"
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
    review = {"true_positive": [], "false_positive": [], "false_negative": [], "true_negative": []}
    unaligned = matches.copy()
    targets, controls, changed_by_context, changed_by_fixed = [], [], [], []
    for row in rows:
        text = row["text"]
        before, after = base.analyze(text), candidate.analyze(text)
        contextual = base.analyze_with(text, dictionary=context) if context is not None else None
        if row["group"] == "control":
            if snapshot(before) != snapshot(base.analyze_with(text, dictionary=dictionary)):
                changed_by_fixed.append(row["id"])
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
        if contextual is not None:
            # At a labeled span, flag a change to the baseline for human review.
            # A flag can catch a mistake even if the proposed reading is also wrong.
            flagged = readings["context"] != readings["base"]
            error = readings["base"] != row["pron"]
            label = "true" if flagged == error else "false"
            review[label + ("_positive" if flagged else "_negative")].append(row["id"])
        for key, reading in readings.items():
            matches[key] += reading == row["pron"]
            unaligned[key] += reading is None
        targets.append({"id": row["id"], "expected": row["pron"], "readings": readings})
    return {
        "context_review": review if context is not None else None,
        "changed_fixed_controls": changed_by_fixed,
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
    count = other = 0
    with path.open(encoding="utf-8") as stream:
        for line in stream:
            item = json.loads(line)
            text = item["text"]
            count += 1
            contains_target = any(t in text for t in targets)
            other += not contains_target
            before, after = snapshot(base.analyze(text)), snapshot(candidate.analyze(text))
            if before != after:
                changes.append(
                    {
                        "id": item["id"],
                        "contains_target": contains_target,
                        "pron_changed": before["pron"] != after["pron"],
                        "phrases_changed": before["phrases"] != after["phrases"],
                    }
                )
    return {
        "total": count,
        "other_total": other,
        "phrases_changed": sum(c["phrases_changed"] for c in changes),
        "other_phrases_changed": sum(
            c["phrases_changed"] and not c["contains_target"] for c in changes
        ),
        "pron_changed": sum(c["pron_changed"] for c in changes),
        "other_pron_changed": sum(c["pron_changed"] and not c["contains_target"] for c in changes),
        "changes": changes,
    }


def quantization_changes(before: dict, after: dict) -> dict:
    """Compare each item individually even when the aggregate scores agree."""
    changes = {"targets": [], "pron": [], "phrases": []}
    for group in ("targets", "controls"):
        for a, b in zip(before[group], after[group], strict=True):
            if a["id"] != b["id"]:
                raise ValueError("mismatched evaluation IDs")
            if group == "targets":
                if a["readings"]["candidate"] != b["readings"]["candidate"]:
                    changes["targets"].append(a["id"])
            else:
                for field in ("pron", "phrases"):
                    if a["candidate"][field] != b["candidate"][field]:
                        changes[field].append(a["id"])
    return changes


def sha256(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def validate_release_inputs(base: Path, path: Path) -> None:
    meta = path.parents[2] / "tests/data/golden/meta.json"
    expected = json.loads(meta.read_text(encoding="utf-8"))["models"]["prons_pitch"]["sha256"]
    if sha256(base) != expected:
        raise ValueError("release baseline must match the pinned prons_pitch model")
    reserved = {
        RELEASE_CASES: "564df4d894889494f6e0c06beb162702e41459d81ecaa3dbf08297ef4683ce0c",
        SECOND_CASES: "e31c1ff2c64918a66016bd005df6cf31100d253faecc377da21a7914f3d23228",
    }
    if sha256(path) != reserved.get(path):
        raise ValueError("reserved evaluation set has changed")


def validate_frozen_candidate(args: argparse.Namespace) -> None:
    """Only replay the second holdout with the selected inputs, never tune on it."""
    selection = json.loads((FROZEN / "adapt-selection-v2.json").read_bytes())
    # Reuse the locked inputs, output digests and settings. The replay must
    # identify the exact engine built by this checkout, not a previous kit.
    upstream = (CASES.parents[2] / "native/UPSTREAM_COMMIT").read_text(encoding="ascii").strip()
    chosen = {**selection["candidate"], "upstream": upstream}
    if platform.system() == "Linux" and platform.machine().lower() in {"aarch64", "arm64"}:
        # Replay only. The inputs, optimizer and fixed8 output remain frozen across CPUs.
        replay = json.loads(CASES.with_name("adaptation_linux_aarch64.json").read_bytes())
        chosen["unquantized_sha256"] = replay["unquantized_sha256"]
    # This corpus digest was recorded during the reproducible regression rerun.
    regression = "201a73db745fee60d4d194ee17def0550cb69d8717a0e75b7922275435f7edba"
    files = {
        "base": (args.base, chosen["base_sha256"]),
        "candidate": (args.candidate, chosen["sha256"]),
        "unquantized": (args.unquantized, chosen["unquantized_sha256"]),
        "context-dict": (args.context_dict, selection["context_sha256"]),
        "regression": (args.regression, regression),
        "train": (CASES.with_name("adaptation_train.jsonl"), chosen["inputs"]["train"]),
        "dev": (CASES.with_name("adaptation_dev.jsonl"), chosen["inputs"]["dev"]),
    }
    for name, (path, expected) in files.items():
        if path is None or sha256(path) != expected:
            raise ValueError(f"second holdout requires the frozen {name} file")
    report = json.loads(args.candidate.with_name("report.json").read_bytes())
    # Tool builds can differ across hosts. Check the exact bytes for the current target.
    for key in (
        "format",
        "upstream",
        "model",
        "train",
        "dev",
        "epochs",
        "optimizer",
        "inputs",
        "train_sha256",
        "dev_sha256",
        "base_sha256",
        "unquantized_sha256",
        "sha256",
    ):
        if not isinstance(report, dict) or report.get(key) != chosen[key]:
            raise ValueError(f"training report differs from the frozen {key}")


def validate_splits() -> None:
    """Check IDs and original sentences across training, selection and evaluation."""
    seen_ids = set()
    seen_texts = set()
    for name in ("adaptation_train.jsonl", "adaptation_dev.jsonl"):
        for line in CASES.with_name(name).read_text(encoding="utf-8").splitlines():
            sample = json.loads(line)
            if sample["id"] in seen_ids or sample["text"] in seen_texts:
                raise ValueError(f"{name}: duplicate ID or sentence across splits")
            seen_ids.add(sample["id"])
            seen_texts.add(sample["text"])
    for path in (CASES, VALIDATION_CASES, RELEASE_CASES, SECOND_CASES):
        for row in load_cases(path):
            if row["id"] in seen_ids or row["text"] in seen_texts:
                raise ValueError(f"{path.name}: duplicate ID or sentence across splits")
            seen_ids.add(row["id"])
            seen_texts.add(row["text"])


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base", type=Path, required=True)
    parser.add_argument("--candidate", type=Path, required=True)
    parser.add_argument("--unquantized", type=Path, help="matching model before fixed8 export")
    parser.add_argument("--check-controls", action="store_true", help="fail if any control changed")
    parser.add_argument("--regression", type=Path, help="optional JSONL corpus with id and text")
    parser.add_argument(
        "--release-check",
        action="store_true",
        help="evaluate the reserved set and require all targets and controls to pass",
    )
    parser.add_argument(
        "--second-holdout",
        action="store_true",
        help="with --release-check, evaluate the second frozen set instead of the first",
    )
    parser.add_argument("--context-dict", type=Path, help="compare explicit context rules")
    args = parser.parse_args()
    if args.second_holdout and not args.release_check:
        parser.error("--second-holdout requires --release-check")
    reserved = SECOND_CASES if args.second_holdout else RELEASE_CASES
    path = reserved if args.release_check else CASES
    if args.release_check:
        try:
            validate_release_inputs(args.base, path)
            if args.second_holdout:
                validate_frozen_candidate(args)
            validate_splits()
        except (OSError, ValueError) as exc:
            parser.error(str(exc))
    context = ContextDictionary.load(args.context_dict) if args.context_dict else None
    rows = load_cases(path)
    with (
        Analyzer(model_path=args.base, offline=True) as base,
        Analyzer(model_path=args.candidate, offline=True) as candidate,
    ):
        if not (base.model_info.has_pitch_accent and candidate.model_info.has_pitch_accent):
            parser.error("both models must include pitch accents")
        report = evaluate(rows, base, candidate, context)
        targets = {r["target"] for r in rows if r["group"] == "target"}
        if args.regression:
            report["regression"] = regression(args.regression, base, candidate, targets)
        if args.unquantized:
            with Analyzer(model_path=args.unquantized, offline=True) as raw:
                if not raw.model_info.has_pitch_accent:
                    parser.error("the unquantized model must include pitch accents")
                before = evaluate(rows, base, raw)
                report["before_quantization"] = before
                report["quantization"] = quantization_changes(before, report)
                if args.regression:
                    report["quantization_regression"] = regression(
                        args.regression, raw, candidate, targets
                    )
    report["sha256"] = {
        "cases": sha256(path),
        "base": sha256(args.base),
        "candidate": sha256(args.candidate),
    }
    if args.regression:
        report["sha256"]["regression"] = sha256(args.regression)
    if args.context_dict:
        report["sha256"]["context"] = sha256(args.context_dict)
    if args.unquantized:
        report["sha256"]["unquantized"] = sha256(args.unquantized)
    report["cases"] = path.name
    print(json.dumps(report, ensure_ascii=False, indent=2))
    if args.release_check and report["matches"]["candidate"] != len(report["targets"]):
        raise SystemExit(1)
    if (args.release_check or args.check_controls) and (
        report["changed_controls"]
        or report["changed_context_controls"]
        or report["changed_fixed_controls"]
    ):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
