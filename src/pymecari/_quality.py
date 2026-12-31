"""Score original character spans without estimating unaligned readings."""

from __future__ import annotations

from typing import Any

from .types import AnalysisResult


def span_pron(result: AnalysisResult, start: int, end: int) -> str | None:
    cursor = start
    parts = []
    for token in result.tokens:
        if token.end <= start:
            continue
        if token.start >= end:
            break
        if token.start != cursor or token.end > end or not token.pron:
            return None
        parts.append(token.pron)
        cursor = token.end
    return "".join(parts) if cursor == end else None


def score(
    result: AnalysisResult, start: int, end: int, pron: str, accent_type: int | None
) -> dict[str, bool | None]:
    actual = span_pron(result, start, end)
    metrics: dict[str, bool | None] = {"pron": None if actual is None else actual == pron}
    if accent_type is not None:
        phrases = [p for p in result.accent_phrases if (p.start, p.end) == (start, end)]
        metrics["boundary"] = len(phrases) == 1
        accent = phrases[0].accent_type if len(phrases) == 1 else None
        metrics["accent"] = None if accent is None else accent == accent_type
    return metrics


def passed(metrics: Any) -> bool:
    return (
        isinstance(metrics, dict)
        and set(metrics) in ({"pron"}, {"pron", "boundary", "accent"})
        and all(v is True for v in metrics.values())
    )


def complete(row: Any) -> bool:
    """All model stages must report the same metrics, including missing alignments."""
    if not isinstance(row, dict) or set(row) != {"base", "unquantized", "candidate"}:
        return False
    reference = row["base"]
    if not isinstance(reference, dict) or set(reference) not in (
        {"pron"},
        {"pron", "boundary", "accent"},
    ):
        return False
    return all(
        isinstance(values, dict)
        and values.keys() == reference.keys()
        and all(value is None or type(value) is bool for value in values.values())
        for values in row.values()
    )
