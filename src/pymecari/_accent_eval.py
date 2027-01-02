"""Paired comparisons for pronunciation training. No assumption of gold labels."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from ._training import Sample

Phrase = tuple[int, int, str, int | None]
Snapshot = tuple[str, tuple[Phrase, ...], dict[str, bool | None]]
CHANGE_KEYS = ("pronunciation", "phrases", "boundary", "nucleus", "nucleus_only", "availability")


def changes(before: Snapshot, after: Snapshot) -> dict[str, bool]:
    """A nucleus comparison requires the same source span and phrase pronunciation."""
    left, right = before[1], after[1]
    old = {p[:3]: p[3] for p in left}
    new = {p[:3]: p[3] for p in right}
    shared = old.keys() & new.keys()
    nucleus = any(old[k] is not None and new[k] is not None and old[k] != new[k] for k in shared)
    availability = any((old[k] is None) != (new[k] is None) for k in shared)
    return {
        "pronunciation": before[0] != after[0],
        "phrases": left != right,
        "boundary": [p[:2] for p in left] != [p[:2] for p in right],
        "nucleus": nucleus,
        "nucleus_only": nucleus
        and not availability
        and before[0] == after[0]
        and [p[:3] for p in left] == [p[:3] for p in right],
        "availability": availability,
    }


def transition(before: bool | None, after: bool | None) -> str:
    if before is None or after is None:
        return "unscored"
    if before == after:
        return "both_correct" if before else "both_wrong"
    return "improved" if after else "regressed"


def outcomes() -> dict[str, int]:
    return dict.fromkeys(("improved", "regressed", "both_correct", "both_wrong", "unscored"), 0)


def _group() -> dict[str, Any]:
    return {
        "sentences": 0,
        "changed_ids": {key: [] for key in CHANGE_KEYS},
        "annotated_spans": {key: outcomes() for key in ("pron", "boundary", "accent")},
    }


def labelled_transition(
    name: str, before: dict[str, bool | None], after: dict[str, bool | None]
) -> str:
    if name == "accent" and not all(
        x["pron"] is True and x["boundary"] is True for x in (before, after)
    ):
        return "unscored"
    return transition(before[name], after[name])


def _record_labels(group: dict[str, Any], before: Snapshot, after: Snapshot) -> None:
    for name in before[2]:
        outcome = labelled_transition(name, before[2], after[2])
        group["annotated_spans"][name][outcome] += 1


def summarize(
    samples: list[Sample],
    base: list[Snapshot],
    raw: list[Snapshot],
    final: list[Snapshot],
    targets: set[str],
) -> dict[str, Any]:
    """One change ID per original sentence, but score each annotated span."""
    texts = {row.text for row in samples}
    outside = {text for text in texts if not any(t in text for t in targets)}
    result = {}
    for name, start, end in (
        ("training", base, raw),
        ("overall", base, final),
        ("quantization", raw, final),
    ):
        groups = {"all": _group(), "outside": _group()}
        seen: set[str] = set()
        for row, before, after in zip(samples, start, end, strict=True):
            first = row.text not in seen
            seen.add(row.text)
            delta = changes(before, after) if first else {}
            for key, group in groups.items():
                if key == "outside" and row.text not in outside:
                    continue
                _record_labels(group, before, after)
                if first:
                    group["sentences"] += 1
                    for metric, changed in delta.items():
                        if changed:
                            group["changed_ids"][metric].append(row.key)
        for group in groups.values():
            group["changed"] = {k: len(ids) for k, ids in group["changed_ids"].items()}
        result[name] = groups
    return result


def render(sections: dict[str, Any]) -> list[str]:
    lines = [
        "",
        "Sentence changes (overlapping counts). Outside excludes training surfaces.",
        "",
        "| Split | Step | Scope | Sentences | Pron | Phrases | Boundary | "
        "Nucleus | Nucleus only | Availability |",
        "|---|---|---|---:|---:|---:|---:|---:|---:|---:|",
    ]
    labels = [
        "",
        "Nucleus comparisons require matching pronunciation and boundaries in both runs.",
        "",
        "| Split | Step | Scope | Metric | Improved | Regressed | Both correct | "
        "Both wrong | Unscored |",
        "|---|---|---|---|---:|---:|---:|---:|---:|",
    ]
    header_size = len(labels)
    for split, steps in sections.items():
        for step, groups in steps.items():
            for scope, group in groups.items():
                prefix = f"| {split} | {step} | {scope} | "
                counts = [len(group["changed_ids"][k]) for k in CHANGE_KEYS]
                lines.append(prefix + " | ".join(map(str, [group["sentences"], *counts])) + " |")
                for metric in ("pron", "boundary", "accent"):
                    scores = group["annotated_spans"][metric]
                    if sum(scores.values()):
                        values = " | ".join(str(scores[k]) for k in outcomes())
                        labels.append(f"{prefix}{metric} | {values} |")
    return lines + (labels if len(labels) > header_size else [])
