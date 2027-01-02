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
from collections import Counter, defaultdict
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from . import _accent_eval, _quality, _training

__all__ = [
    "AdoptionDecision",
    "NearDuplicate",
    "TrainingExample",
    "TrainingValidation",
    "adoption_decision",
    "audit_examples",
    "compare_settings",
    "find_near_duplicates",
    "load_examples",
    "render_report",
    "split_examples",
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


def _possible_pairs(texts: list[str], threshold: float) -> Iterable[tuple[int, int]]:
    """Filter by shared characters without changing pair order or similarity."""
    positions: dict[str, set[int]] = defaultdict(set)
    for i, text in enumerate(texts):
        for char in set(text):
            positions[char].add(i)
    for i, text in enumerate(texts):
        counts = Counter(text)
        for char in counts:
            positions[char].remove(i)
        if not threshold or not text:
            for j in range(i + 1, len(texts)):
                if not threshold or not texts[j]:
                    yield i, j
            continue
        candidates: set[int] = set()
        remaining = len(text)
        for char in sorted(counts, key=lambda c: len(positions[c])):
            candidates.update(positions[char])
            remaining -= counts[char]
            # A string missing all characters chosen so far can match at
            # most "remaining" positions. Its best possible ratio occurs
            # when it consists of precisely those remaining characters.
            if 2 * remaining / (len(text) + remaining) < threshold:
                break
        for j in sorted(candidates):
            n, m = len(text), len(texts[j])
            if 2 * min(n, m) / (n + m) >= threshold:
                yield i, j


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
    for i, j in _possible_pairs(normalized, threshold):
        if rows[i].text == rows[j].text:
            continue
        matcher = difflib.SequenceMatcher(None, normalized[i], normalized[j], autojunk=False)
        if matcher.quick_ratio() < threshold:
            continue
        ratio = matcher.ratio()
        if ratio >= threshold:
            found.append(NearDuplicate(rows[i].id, rows[j].id, round(ratio, 6)))
    return tuple(found)


def load_examples(
    source: str | Path,
    *,
    allow_accent: bool = False,
) -> tuple[TrainingExample, ...]:
    """Load one JSONL, CSV, TSV or Parquet file with the same checks as the CLI."""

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
    train_best_path: bool = True,
    accent_only_train: str | Path | None = None,
    accent_only_dev: str | Path | None = None,
    initial_model: str | Path | None = None,
    user_dictionary: str | Path | None = None,
    allow_uptraining_alignment_failures: bool = False,
    best_tolerant_epochs: int = 5,
    lattice_builder_threads: int = 2,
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
        train_best_path=train_best_path,
        accent_only_train=(Path(accent_only_train) if accent_only_train is not None else None),
        accent_only_dev=(Path(accent_only_dev) if accent_only_dev is not None else None),
        initial_model=(Path(initial_model) if initial_model is not None else None),
        user_dictionary=(Path(user_dictionary) if user_dictionary is not None else None),
        allow_uptraining_alignment_failures=allow_uptraining_alignment_failures,
        best_tolerant_epochs=best_tolerant_epochs,
        lattice_builder_threads=lattice_builder_threads,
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
            changes = Counter(
                _accent_eval.labelled_transition(name, row["base"], row["candidate"])
                for row in scores.values()
                if name in row["base"]
            )
            counts = [
                len(rows),
                *(sum(r[i] is True for r in rows) for i in range(3)),
                changes["improved"],
                changes["regressed"],
                sum(c is None for _, _, c in rows),
            ]
            lines.append("| " + name + " | " + " | ".join(map(str, counts)) + " |")
    for label, prefix in (("Overall", ""), ("Quantization", "quantization_")):
        lines.append(
            f"\n{label} changes (pronunciation / phrases) "
            f"{len(report[prefix + 'changed_ids'])} / {len(report[prefix + 'phrase_changed_ids'])}"
        )
    if "accent_changes" in report:
        lines.extend(_accent_eval.render(report["accent_changes"]))
    return "\n".join(lines)


def audit_examples(examples: Iterable[TrainingExample]) -> dict[str, Any]:
    """Summarize annotation conflicts, spelling variants, imbalance and near duplicates."""
    rows = list(examples)
    labels: dict[tuple[str, str, str], set[tuple[str, int | None]]] = defaultdict(set)
    spelling: dict[str, set[str]] = defaultdict(set)
    counts: Counter[str] = Counter()
    for row in rows:
        word = _normal_form(row.surface)
        spelling[word].add(row.surface)
        counts[word] += 1
        labels[_normal_form(row.text[: row.start]), word, _normal_form(row.text[row.end :])].add(
            (row.pron, row.accent_type)
        )
    return dict(
        counts=dict(counts.most_common()),
        variants={k: sorted(v) for k, v in spelling.items() if len(v) > 1},
        conflicts=sorted({k[1] for k, v in labels.items() if len(v) > 1}),
        near_duplicates=find_near_duplicates(rows),
    )


def split_examples(
    examples: Iterable[TrainingExample], *, threshold: float = 0.9
) -> TrainingValidation:
    """Keep shared targets, identical masked contexts and similar sentences together."""
    rows = sorted(examples, key=lambda r: r.id)
    if len({r.id for r in rows}) != len(rows) or len({_normal_form(r.text) for r in rows}) != len(
        {r.text for r in rows}
    ):
        raise ValueError("duplicate ID or normalized sentence")
    last: dict[str, int] = {}
    for row in sorted(rows, key=lambda r: r.start):
        if row.start < last.get(row.text, 0):
            raise ValueError("duplicate or overlapping correction spans")
        last[row.text] = row.end
    parent = {row.id: row.id for row in rows}

    def root(k: str) -> str:
        while k != parent[k]:
            parent[k] = parent[parent[k]]
            k = parent[k]
        return k

    owners: dict[tuple[str, ...], str] = {}
    for row in rows:
        keys: list[tuple[str, ...]] = [(_normal_form(row.surface),), ("sentence", row.text, "")]
        if row.start or row.end < len(row.text):
            keys.append((_normal_form(row.text[: row.start]), _normal_form(row.text[row.end :])))
        for key in keys:
            parent[root(row.id)] = root(owners.setdefault(key, row.id))
    pairs = find_near_duplicates(rows, threshold=threshold)
    for pair in pairs:
        parent[root(pair.left_id)] = root(pair.right_id)
    clusters: dict[str, list[TrainingExample]] = defaultdict(list)
    for row in rows:
        clusters[root(row.id)].append(row)
    weights = (8, 1, 1)
    if len(clusters) < len(weights):
        raise ValueError("need at least three independent groups for train, dev and holdout")
    buckets: list[list[TrainingExample]] = [[], [], []]
    for cluster in sorted(clusters.values(), key=len, reverse=True):
        index = min(range(len(weights)), key=lambda i: len(buckets[i]) / weights[i])
        buckets[index].extend(cluster)
    return TrainingValidation(tuple(buckets[0]), tuple(buckets[1]), tuple(buckets[2]), pairs)


def compare_settings(  # noqa: PLR0913
    train_file: str | Path,
    dev_file: str | Path,
    output: str | Path,
    settings: Iterable[Mapping[str, Any]],
    *,
    tools: str | Path,
    protected_ids: Iterable[str] = (),
    train_accent: bool = False,
) -> list[dict[str, Any]]:
    """Run offline trials in fresh directories. Preserve each report and never activate a model."""
    data = validate_training_data(train_file, dev_file, allow_accent=train_accent)
    protected = set(protected_ids)
    targets = {r.id for r in data.dev} - protected
    if not targets or not protected <= {r.id for r in data.dev}:
        raise ValueError("expected known controls and at least one target")
    configs = list(settings)
    if not configs or any(set(c) - {"epochs", "arow_c", "arow_r", "margin_bonus"} for c in configs):
        raise ValueError("supply trainer parameter settings")
    dest = Path(output)
    dest.mkdir(parents=True, exist_ok=False)
    history = []
    for index, config in enumerate(configs, 1):
        report = train(
            train=train_file,
            dev=dev_file,
            output=dest / str(index),
            tools=tools,
            offline=True,
            train_accent=train_accent,
            **config,
        )
        decision = adoption_decision(report, expected_ids=targets, protected_ids=protected)
        terms: dict[str, Counter[str]] = defaultdict(Counter)
        for row in data.dev:
            item = report["scores"][row.id]
            for key, initial in item["base"].items():
                final = item["candidate"][key]
                label = (
                    "unchanged"
                    if initial is final
                    else (
                        "improved"
                        if final is True
                        else ("degraded" if initial is True else "unresolved")
                    )
                )
                terms[row.surface][key + "." + label] += 1
        history.append(
            dict(
                index=index,
                settings=dict(config),
                sha256=report["sha256"],
                accepted=decision.accepted,
                reasons=decision.reasons,
                terms=dict(terms),
            )
        )
    return history
