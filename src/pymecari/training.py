"""Public, lightweight helpers for preparing and reviewing Mecari training data.

The actual trainer remains an optional external kit.  These helpers deliberately
perform no model download and do not import the native library until ``train``
is called.  They provide a typed API around the JSONL contract used by
``pymecari train`` and a conservative adoption gate for review reports.
"""

from __future__ import annotations

import argparse
import difflib
import re
import unicodedata
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from . import _quality, _training

__all__ = [
    "AdoptionDecision",
    "NearDuplicate",
    "TrainingExample",
    "TrainingValidation",
    "adoption_decision",
    "find_near_duplicates",
    "load_examples",
    "render_report",
    "train",
    "validate_training_data",
]


@dataclass(frozen=True, slots=True)
class TrainingExample:
    """One approved correction accepted by the training CLI."""

    id: str
    text: str
    start: int
    end: int
    surface: str
    pron: str
    reason: str
    accent_type: int | None = None

    @classmethod
    def from_mapping(
        cls, value: Mapping[str, Any], *, allow_accent: bool = False
    ) -> TrainingExample:
        sample = _training._sample(dict(value), allow_accent=allow_accent)
        return cls(
            sample.key,
            sample.text,
            sample.start,
            sample.end,
            sample.surface,
            sample.pron,
            str(value["reason"]),
            sample.accent_type,
        )

    def to_dict(self) -> dict[str, Any]:
        value = {
            "id": self.id,
            "text": self.text,
            "start": self.start,
            "end": self.end,
            "surface": self.surface,
            "pron": self.pron,
            "approved": True,
            "reason": self.reason,
        }
        if self.accent_type is not None:
            value["accent_type"] = self.accent_type
        return value


@dataclass(frozen=True, slots=True)
class NearDuplicate:
    """A pair of distinct sentences that is similar enough to review."""

    left_id: str
    right_id: str
    ratio: float


@dataclass(frozen=True, slots=True)
class TrainingValidation:
    """Validated split counts and approximate-duplicate warnings."""

    train: tuple[TrainingExample, ...]
    dev: tuple[TrainingExample, ...]
    holdout: tuple[TrainingExample, ...]
    near_duplicates: tuple[NearDuplicate, ...]


@dataclass(frozen=True, slots=True)
class AdoptionDecision:
    """A conservative, explainable decision for a candidate review report."""

    accepted: bool
    reasons: tuple[str, ...]


def _normal_form(text: str) -> str:
    return re.sub(r"\s+", " ", unicodedata.normalize("NFKC", text)).strip().casefold()


def find_near_duplicates(
    examples: Iterable[TrainingExample], *, threshold: float = 0.9
) -> tuple[NearDuplicate, ...]:
    """Return pairs whose normalized text has a similarity at least ``threshold``.

    Exact duplicates are rejected by the regular loader.  This intentionally
    reports near duplicates as review warnings because similarity alone cannot
    determine whether two contexts are valid training examples.
    """

    if not 0.0 <= threshold <= 1.0:
        raise ValueError("threshold must be between 0 and 1")
    rows = list(examples)
    normalized = [_normal_form(row.text) for row in rows]
    found: list[NearDuplicate] = []
    for i, left in enumerate(normalized):
        for j in range(i + 1, len(rows)):
            ratio = difflib.SequenceMatcher(None, left, normalized[j], autojunk=False).ratio()
            if ratio >= threshold:
                found.append(NearDuplicate(rows[i].id, rows[j].id, round(ratio, 6)))
    return tuple(found)


def load_examples(
    source: str | Path,
    *,
    allow_accent: bool = False,
) -> tuple[TrainingExample, ...]:
    """Load one UTF-8 JSONL file with the same checks as the CLI."""

    path = Path(source)
    rows = _training._load(path, set(), set(), allow_accent=allow_accent)
    return _examples(rows)


def _examples(rows: list[_training.Sample]) -> tuple[TrainingExample, ...]:
    return tuple(
        TrainingExample(s.key, s.text, s.start, s.end, s.surface, s.pron, s.reason, s.accent_type)
        for s in rows
    )


def validate_training_data(
    train: str | Path,
    dev: str | Path,
    holdout: str | Path | None = None,
    *,
    allow_accent: bool = False,
    near_duplicate_threshold: float | None = None,
) -> TrainingValidation:
    """Validate disjoint splits. Supply a threshold to opt into quadratic pair review."""

    keys: set[str] = set()
    texts: set[str] = set()
    result: list[tuple[TrainingExample, ...]] = []
    for source in (train, dev, holdout):
        if source is None:
            result.append(())
            continue
        samples = _training._load(Path(source), keys, texts, allow_accent=allow_accent)
        result.append(_examples(samples))
    all_rows = result[0] + result[1] + result[2]
    near = (
        find_near_duplicates(all_rows, threshold=near_duplicate_threshold)
        if near_duplicate_threshold is not None
        else ()
    )
    return TrainingValidation(result[0], result[1], result[2], near)


def adoption_decision(  # noqa: PLR0912, PLR0913
    report: Mapping[str, Any],
    *,
    required_ids: Iterable[str] = (),
    protected_ids: Iterable[str] = (),
    expected_ids: Iterable[str] = (),
    max_changed_controls: int = 0,
    max_quantization_changes: int = 0,
) -> AdoptionDecision:
    """Assess a complete report without silently accepting a partial result.

    Both pronunciation and phrase changes are considered.  Quantization-only
    changes and protected controls are rejected by default.
    """

    required_fields = (
        "format",
        "changed_ids",
        "phrase_changed_ids",
        "quantization_changed_ids",
        "quantization_phrase_changed_ids",
        "validation_ids",
        "base_sha256",
        "sha256",
    )
    reasons: list[str] = []
    missing_fields = [name for name in required_fields if name not in report]
    if missing_fields:
        reasons.append("incomplete training report: " + ", ".join(missing_fields))
    if report.get("format") != "pymecari-training-v1":
        reasons.append("unexpected training report format")
    values: dict[str, set[str]] = {}
    for name in ("base_sha256", "sha256"):
        if not re.fullmatch(r"[0-9a-f]{64}", str(report.get(name, ""))):
            reasons.append(f"invalid digest: {name}")
    for name in required_fields[1:6]:
        value = report.get(name, ())
        if not isinstance(value, (list, tuple)) or not all(isinstance(item, str) for item in value):
            reasons.append(f"invalid report field: {name}")
            values[name] = set()
        else:
            values[name] = set(value)
            if len(values[name]) != len(value) or "" in values[name]:
                reasons.append(f"invalid or duplicate IDs: {name}")
    changed = values.get("changed_ids", set()) | values.get("phrase_changed_ids", set())
    quantized = values.get("quantization_changed_ids", set()) | values.get(
        "quantization_phrase_changed_ids", set()
    )
    protected = {str(value) for value in protected_ids}
    required = {str(value) for value in required_ids}
    assessed = values["validation_ids"]
    if not assessed or not (required | protected | changed | quantized) <= assessed:
        reasons.append("missing validation IDs")
    expected = {str(value) for value in expected_ids}
    scores = report.get("scores")
    if "scores" in report or expected:
        if (
            not isinstance(scores, dict)
            or set(scores) != assessed
            or not all(_quality.complete(row) for row in scores.values())
        ):
            reasons.append("incomplete validation scores")
        else:
            for key in sorted(expected | required):
                row = scores.get(key)
                if not isinstance(row, dict) or not _quality.passed(row.get("candidate")):
                    reasons.append(f"wrong or unaligned target: {key}")
    if len(assessed) != report.get("dev", len(assessed)):
        reasons.append("inconsistent validation size")
    if not (required or protected or expected):
        reasons.append("supply explicit targets or controls")
    missing = sorted(required - changed)
    if missing:
        reasons.append("missing required changes: " + ", ".join(missing))
    violated = sorted(changed & protected)
    if len(violated) > max_changed_controls:
        reasons.append("protected controls changed: " + ", ".join(violated))
    if len(quantized) > max_quantization_changes:
        reasons.append(f"quantization changes exceed limit {max_quantization_changes}")
    return AdoptionDecision(not reasons, tuple(reasons))


def train(  # noqa: PLR0913
    *,
    train: str | Path,
    dev: str | Path,
    holdout: str | Path | None = None,
    check: bool = False,
    keep_unquantized: bool = False,
    tools: str | Path | None = None,
    auto_tools: bool = False,
    offline: bool = False,
    output: str | Path | None = None,
    epochs: int = 10,
    arow_r: float = 5.0,
    arow_c: float = 0.0001,
    margin_bonus: float = 0.25,
    model: str = "prons_pitch",
    train_accent: bool = False,
) -> dict[str, Any]:
    """Run the optional trainer and return its JSON report.

    This function accepts the same keyword
    names as the CLI, including ``model`` and ``train_accent``.  The external
    kit and model are still required for a real run.  Use
    :func:`validate_training_data` to check the JSONL inputs without training.
    """

    args = argparse.Namespace(
        train=Path(train),
        dev=Path(dev),
        holdout=Path(holdout) if holdout is not None else None,
        check=check,
        keep_unquantized=keep_unquantized,
        tools=Path(tools) if tools is not None else None,
        auto_tools=auto_tools,
        offline=offline,
        output=Path(output) if output is not None else None,
        epochs=epochs,
        arow_r=arow_r,
        arow_c=arow_c,
        margin_bonus=margin_bonus,
        model=model,
        train_accent=train_accent,
    )
    return _training._train(args, emit=False)


def render_report(report: Mapping[str, Any]) -> str:
    """Markdown summary of annotated dev outcomes. Contains counts, no source text."""
    scores = report["scores"]
    if (
        not scores
        or set(scores) != set(report["validation_ids"])
        or not all(_quality.complete(row) for row in scores.values())
    ):
        raise ValueError("incomplete validation scores")
    lines = [
        "| Metric | Total | Base | Float | Fixed8 | Improved | Regressed | Unaligned (fixed8) |",
        "|---|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for name in ("pron", "boundary", "accent"):
        rows = [
            tuple(row[k][name] for k in ("base", "unquantized", "candidate"))
            for row in scores.values()
            if name in row["base"]
        ]
        if rows:
            counts = [
                len(rows),
                *(sum(r[i] is True for r in rows) for i in range(3)),
                sum(b is not True and c is True for b, _, c in rows),
                sum(b is True and c is not True for b, _, c in rows),
                sum(c is None for _, _, c in rows),
            ]
            lines.append("| " + name + " | " + " | ".join(map(str, counts)) + " |")
    for label, prefix in (("Overall", ""), ("Quantization", "quantization_")):
        lines.append(
            f"\n{label} changes (pronunciation / phrases) "
            f"{len(report[prefix + 'changed_ids'])} / {len(report[prefix + 'phrase_changed_ids'])}"
        )
    return "\n".join(lines)
