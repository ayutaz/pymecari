"""Measure opt-in N-best candidates and calibrate their error signal.

This benchmark deliberately treats model scores as *raw ranking evidence*.
It never calls a score a probability unless a disjoint calibration set is
provided and a logistic mapping is fitted on that set.  The input JSONL has
one object per sentence with ``id``, ``text`` and ``target``.  ``target`` may
be a string or a list of acceptable strings.  The script accepts the
``analyze_nbest(text, k=...)`` API proposed for 0.7, and also the temporary
``analyze_candidates`` spelling used by development builds.

Examples::

    python benchmarks/eval_nbest.py --input calibration.jsonl \
        --test holdout.jsonl --model readings --k 5 --out nbest.json

The input files and their hashes are recorded in the output.  No dataset is
bundled or downloaded by this script.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import re
import statistics
import time
import unicodedata
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

SCHEMA = "pymecari-nbest-benchmark-v1"
MIN_SCORE_CANDIDATES = 2
MIN_CALIBRATION_ROWS = 4
MIN_LABEL_CLASSES = 2
RIDGE = 1e-3
DETERMINANT_EPSILON = 1e-12
CONVERGENCE_EPSILON = 1e-8
_TEXT_PUNCTUATION = re.compile(r"[\s、。,.!?！？・：:；;（）()「」『』【】\[\]{}<>…—–-]")


def normalize(value: str) -> str:
    """Normalize kana for exact comparison, dropping punctuation and spaces."""
    value = unicodedata.normalize("NFKC", str(value))
    value = "".join(chr(ord(char) - 0x60) if "ァ" <= char <= "ヶ" else char for char in value)
    return "".join(char for char in value if "ぁ" <= char <= "ゖ" or char == "ー")


def normalize_text(value: str) -> str:
    """Canonicalize source text for cross-split overlap checks."""
    return _TEXT_PUNCTUATION.sub("", unicodedata.normalize("NFKC", str(value)))


@dataclass(frozen=True)
class Candidate:
    value: str
    score: float | None
    rank: int
    source: str | None = None


def _value(item: Any) -> str | None:
    if isinstance(item, str):
        return item
    if isinstance(item, Mapping):
        for key in ("reading", "pron", "pronunciation", "text", "value", "surface"):
            value = item.get(key)
            if isinstance(value, str):
                return value
    for key in ("reading", "pron", "pronunciation", "text", "value", "surface"):
        value = getattr(item, key, None)
        if isinstance(value, str):
            return value
    return None


def _score(item: Any) -> float | None:
    raw: Any = item.get("score") if isinstance(item, Mapping) else getattr(item, "score", None)
    if raw is None and isinstance(item, Mapping):
        raw = item.get("log_score", item.get("cost"))
    if raw is None:
        raw = getattr(item, "log_score", getattr(item, "cost", None))
    try:
        value = float(raw)
    except (TypeError, ValueError):
        return None
    return value if math.isfinite(value) else None


def extract_candidates(result: Any, *, k: int) -> tuple[Candidate, ...]:
    """Convert a development API result into the stable benchmark shape."""
    if isinstance(result, Mapping):
        items = result.get("candidates", result.get("results", result.get("nbest")))
    else:
        items = getattr(
            result, "candidates", getattr(result, "results", getattr(result, "nbest", None))
        )
    if items is None and isinstance(result, Sequence) and not isinstance(result, (str, bytes)):
        items = result
    if items is None:
        items = [result]
    if isinstance(items, (str, bytes)):
        items = [items]
    output: list[Candidate] = []
    for rank, item in enumerate(items):
        value = _value(item)
        if value is None:
            continue
        source = item.get("source") if isinstance(item, Mapping) else getattr(item, "source", None)
        output.append(
            Candidate(value, _score(item), rank, source if isinstance(source, str) else None)
        )
        if len(output) >= k:
            break
    return tuple(output)


def _call(analyzer: Any, text: str, k: int) -> Any:
    method = getattr(analyzer, "analyze_nbest", None)
    if method is None:
        method = getattr(analyzer, "analyze_candidates", None)
    if method is None:
        raise RuntimeError("the installed Analyzer has no analyze_nbest/analyze_candidates API")
    try:
        return method(text, k=k)
    except TypeError:
        return method(text, k)


def load_rows(path: Path) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    with path.open(encoding="utf-8-sig") as stream:
        for line_number, line in enumerate(stream, 1):
            if not line.strip():
                continue
            try:
                row = json.loads(line)
            except json.JSONDecodeError as exc:
                raise ValueError(f"{path}:{line_number}: invalid JSON") from exc
            if not isinstance(row, dict) or not isinstance(row.get("text"), str):
                raise ValueError(f"{path}:{line_number}: expected an object with string text")
            if "target" not in row:
                raise ValueError(f"{path}:{line_number}: missing target")
            target = row["target"]
            if not isinstance(target, str) and not (
                isinstance(target, list) and all(isinstance(value, str) for value in target)
            ):
                raise ValueError(f"{path}:{line_number}: target must be a string or string list")
            rows.append(row)
    if not rows:
        raise ValueError(f"{path}: no rows")
    ids = [row.get("id", str(index)) for index, row in enumerate(rows)]
    if len(set(ids)) != len(ids):
        raise ValueError(f"{path}: duplicate ids")
    return rows


def targets(row: Mapping[str, Any]) -> set[str]:
    values = row["target"] if isinstance(row["target"], list) else [row["target"]]
    return {normalize(value) for value in values}


def check_disjoint(
    calibration: Sequence[Mapping[str, Any]], test: Sequence[Mapping[str, Any]]
) -> None:
    """Reject calibration/test rows whose normalized source text is identical."""
    calibration_texts = {normalize_text(row["text"]) for row in calibration}
    overlap = calibration_texts & {normalize_text(row["text"]) for row in test}
    if overlap:
        raise ValueError(f"calibration/test overlap: {len(overlap)} normalized texts")


def _quantile(values: Sequence[float], q: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    index = (len(ordered) - 1) * q
    lower, upper = math.floor(index), math.ceil(index)
    if lower == upper:
        return ordered[lower]
    return ordered[lower] + (ordered[upper] - ordered[lower]) * (index - lower)


def _metrics(
    rows: Sequence[Mapping[str, Any]], candidates: Sequence[Sequence[Candidate]], k: int
) -> dict[str, Any]:
    top1_hits: list[bool] = []
    hits: list[bool] = []
    reciprocal: list[float] = []
    score_rows = 0
    margins: list[float] = []
    for row, values in zip(rows, candidates, strict=True):
        wanted = targets(row)
        normalized = [normalize(candidate.value) for candidate in values]
        positions = [index for index, value in enumerate(normalized) if value in wanted]
        top1_hits.append(bool(normalized and normalized[0] in wanted))
        hits.append(bool(positions))
        reciprocal.append(1 / (positions[0] + 1) if positions else 0.0)
        if (
            len(values) >= MIN_SCORE_CANDIDATES
            and values[0].score is not None
            and values[1].score is not None
        ):
            score_rows += 1
            margins.append(values[0].score - values[1].score)
    return {
        "rows": len(rows),
        "k": k,
        "top1_accuracy": sum(top1_hits) / len(top1_hits),
        "topk_accuracy": sum(hits) / len(hits),
        "mrr": sum(reciprocal) / len(reciprocal),
        "score_rows": score_rows,
        "raw_margin": {
            "available": bool(margins),
            "median": statistics.median(margins) if margins else None,
            "p95": _quantile(margins, 0.95),
        },
    }


def fit_logistic(margins: Sequence[float], labels: Sequence[bool]) -> tuple[float, float] | None:
    """Fit ``sigmoid(intercept + slope * margin)`` with deterministic Newton steps."""
    if (
        len(margins) != len(labels)
        or len(margins) < MIN_CALIBRATION_ROWS
        or len(set(labels)) < MIN_LABEL_CLASSES
    ):
        return None
    mean = statistics.mean(margins)
    scale = statistics.pstdev(margins) or 1.0
    x = [(value - mean) / scale for value in margins]
    intercept = slope = 0.0
    for _ in range(80):
        g0 = g1 = h00 = h01 = h11 = 0.0
        for value, label in zip(x, labels, strict=True):
            z = max(-35.0, min(35.0, intercept + slope * value))
            probability = 1 / (1 + math.exp(-z))
            error = probability - int(label)
            weight = max(probability * (1 - probability), 1e-9)
            g0 += error
            g1 += error * value
            h00 += weight
            h01 += weight * value
            h11 += weight * value * value
        # A small deterministic ridge keeps perfectly separable calibration
        # sets finite and makes the mapping useful for a small review set.
        h00 += RIDGE
        h11 += RIDGE
        g0 += RIDGE * intercept
        g1 += RIDGE * slope
        determinant = h00 * h11 - h01 * h01
        if determinant <= DETERMINANT_EPSILON:
            return None
        di = (h11 * g0 - h01 * g1) / determinant
        ds = (-h01 * g0 + h00 * g1) / determinant
        intercept -= di
        slope -= ds
        if max(abs(di), abs(ds)) < CONVERGENCE_EPSILON:
            break
    # Store the normalization so callers can apply it without guessing.
    return intercept - slope * mean / scale, slope / scale


def calibration_metrics(
    margins: Sequence[float], labels: Sequence[bool], fit: tuple[float, float] | None
) -> dict[str, Any]:
    if fit is None or not margins:
        return {
            "available": False,
            "reason": "at least four scored rows and both labels are required",
        }
    intercept, slope = fit
    probabilities = [
        1 / (1 + math.exp(-max(-35.0, min(35.0, intercept + slope * value)))) for value in margins
    ]
    positives = sum(labels)

    def grouped_curve(
        scores: Sequence[float], values: Sequence[bool]
    ) -> tuple[list[dict[str, float]], float | None, dict[str, float | int | bool | None]]:
        positive_count = sum(values)
        order = sorted(range(len(scores)), key=scores.__getitem__, reverse=True)
        curve: list[dict[str, float]] = []
        seen = tp = 0
        average_precision = 0.0
        groups: list[tuple[int, int]] = []
        start = 0
        while start < len(order):
            end = start + 1
            score = scores[order[start]]
            while end < len(order) and scores[order[end]] == score:
                end += 1
            groups.append((start, end))
            start = end
        for start, end in groups:
            group = order[start:end]
            group_positive = sum(bool(values[index]) for index in group)
            seen += len(group)
            tp += group_positive
            precision = tp / seen
            recall = tp / positive_count if positive_count else 0.0
            curve.append(
                {
                    "coverage": seen / len(values),
                    "precision": precision,
                    "recall": recall,
                }
            )
            if positive_count:
                average_precision += group_positive / positive_count * precision
        requested = max(1, math.ceil(len(values) * 0.10))
        included = 0
        reviewed_positive = 0
        for start, end in groups:
            group = order[start:end]
            included += len(group)
            reviewed_positive += sum(bool(values[index]) for index in group)
            if included >= requested:
                break
        review = {
            "requested_coverage": 0.10,
            "coverage": included / len(values),
            "included_rows": included,
            "precision": reviewed_positive / included if included else 0.0,
            "recall": reviewed_positive / positive_count if positive_count else None,
            "tie_included": included > requested,
        }
        return curve, average_precision if positive_count else None, review

    precision_recall, average_precision, correct_review = grouped_curve(probabilities, labels)
    error_labels = [not label for label in labels]
    error_probabilities = [1.0 - probability for probability in probabilities]
    _, error_average_precision, error_review = grouped_curve(error_probabilities, error_labels)
    bins: list[list[int]] = [[] for _ in range(10)]
    for index, probability in enumerate(probabilities):
        bins[min(9, int(probability * 10))].append(index)
    ece = 0.0
    for bucket in bins:
        if bucket:
            ece += (
                len(bucket)
                / len(labels)
                * abs(
                    statistics.mean(probabilities[i] for i in bucket)
                    - statistics.mean(int(labels[i]) for i in bucket)
                )
            )
    return {
        "available": True,
        "mapping": {"intercept": intercept, "slope": slope, "direction": "learned"},
        "brier": statistics.mean(
            (probability - int(label)) ** 2
            for probability, label in zip(probabilities, labels, strict=True)
        ),
        "ece_10": ece,
        "positive_rate": positives / len(labels),
        "risk_coverage": [
            {"coverage": row["coverage"], "error_rate": 1 - row["precision"]}
            for row in precision_recall
        ],
        "average_precision": average_precision,
        "error_average_precision": error_average_precision,
        "top_10_percent_review": {
            "correctness": correct_review,
            "errors_as_positive": error_review,
            "tie_policy": (
                "score ties are included as a whole boundary group; "
                "no within-tie order is used"
            ),
        },
    }


def evaluate(
    analyzer: Any, rows: Sequence[Mapping[str, Any]], *, k: int, repeats: int = 1
) -> tuple[dict[str, Any], list[tuple[Candidate, ...]]]:
    for _ in range(1):
        for row in rows[: min(2, len(rows))]:
            _call(analyzer, row["text"], k)
    timings: list[float] = []
    candidates: list[tuple[Candidate, ...]] = []
    for row in rows:
        start = time.perf_counter()
        result = None
        for _ in range(repeats):
            result = _call(analyzer, row["text"], k)
        timings.append((time.perf_counter() - start) / repeats)
        candidates.append(extract_candidates(result, k=k))
    return {
        "latency_s": {
            "p50": _quantile(timings, 0.5),
            "p95": _quantile(timings, 0.95),
            "p99": _quantile(timings, 0.99),
            "mean": statistics.mean(timings),
        },
        "candidate_count": {
            "min": min(map(len, candidates)),
            "max": max(map(len, candidates)),
            "mean": statistics.mean(map(len, candidates)),
        },
    }, candidates


def run(args: argparse.Namespace) -> dict[str, Any]:
    import pymecari  # noqa: PLC0415 - keep benchmark dependencies isolated

    calibration = load_rows(args.calibration) if args.calibration else None
    test = load_rows(args.test or args.input)
    if calibration:
        check_disjoint(calibration, test)
    model = args.model
    with pymecari.Analyzer(model, offline=args.offline) as analyzer:
        perf, test_candidates = evaluate(analyzer, test, k=args.k, repeats=args.repeat)
        output: dict[str, Any] = {
            "schema": SCHEMA,
            "model": model,
            "k": args.k,
            "test": {
                "path": str((args.test or args.input).resolve()),
                "sha256": hashlib.sha256((args.test or args.input).read_bytes()).hexdigest(),
                "metrics": _metrics(test, test_candidates, args.k),
                "performance": perf,
            },
        }
        if calibration:
            cal_perf, cal_candidates = evaluate(
                analyzer, calibration, k=args.k, repeats=args.repeat
            )
            cal_margins = [
                values[0].score - values[1].score
                for values in cal_candidates
                if (
                    len(values) >= MIN_SCORE_CANDIDATES
                    and values[0].score is not None
                    and values[1].score is not None
                )
            ]
            cal_labels = [
                normalize(values[0].value) in targets(row)
                for row, values in zip(calibration, cal_candidates, strict=True)
                if (
                    len(values) >= MIN_SCORE_CANDIDATES
                    and values[0].score is not None
                    and values[1].score is not None
                )
            ]
            fit = fit_logistic(cal_margins, cal_labels)
            output["calibration"] = {
                "path": str(args.calibration.resolve()),
                "sha256": hashlib.sha256(args.calibration.read_bytes()).hexdigest(),
                "metrics": _metrics(calibration, cal_candidates, args.k),
                "performance": cal_perf,
                "mapping": ({"intercept": fit[0], "slope": fit[1]} if fit is not None else None),
            }
            test_margins = [
                values[0].score - values[1].score
                for values in test_candidates
                if (
                    len(values) >= MIN_SCORE_CANDIDATES
                    and values[0].score is not None
                    and values[1].score is not None
                )
            ]
            test_labels = [
                normalize(values[0].value) in targets(row)
                for row, values in zip(test, test_candidates, strict=True)
                if (
                    len(values) >= MIN_SCORE_CANDIDATES
                    and values[0].score is not None
                    and values[1].score is not None
                )
            ]
            output["calibration"]["test_metrics"] = calibration_metrics(
                test_margins, test_labels, fit
            )
        else:
            output["calibration"] = {
                "available": False,
                "reason": "no disjoint calibration file supplied",
            }
    return output


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, help="test JSONL (alias for --test)")
    parser.add_argument("--test", type=Path)
    parser.add_argument("--calibration", type=Path)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--model", default="readings")
    parser.add_argument("--k", type=int, default=5)
    parser.add_argument("--repeat", type=int, default=1)
    parser.add_argument("--offline", action="store_true")
    args = parser.parse_args()
    if args.k < 1 or args.repeat < 1 or not (args.input or args.test):
        parser.error("provide --input or --test, with positive --k and --repeat")
    result = run(args)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
