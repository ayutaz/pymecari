"""Opt-in candidate and ambiguity result types.

The native candidate API is intentionally represented by small immutable Python
objects.  Candidate scores are raw model path scores, when the native engine
provides one.  They are never presented as calibrated probabilities.
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

__all__ = ["AmbiguityReport", "AmbiguitySpan", "AnalysisCandidate"]


@dataclass(frozen=True, slots=True)
class AnalysisCandidate:
    """One native N-best candidate.

    ``score`` is an uncalibrated native path score.  It must not be interpreted
    as a probability.  ``tokens`` is retained as dictionaries because token
    candidate schemas may grow with the upstream engine.
    """

    rank: int
    pron: str
    score: float | None = None
    normalized_text: str | None = None
    tokens: tuple[Mapping[str, Any], ...] = ()
    complete: bool | None = True
    source: str | None = None
    analysis: Mapping[str, Any] | None = None
    metadata: Mapping[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        result: dict[str, Any] = {
            "rank": self.rank,
            "pron": self.pron,
            "score": self.score,
            "normalized_text": self.normalized_text,
            "tokens": [dict(token) for token in self.tokens],
            "complete": self.complete,
        }
        if self.source is not None:
            result["source"] = self.source
        if self.analysis is not None:
            result["analysis"] = dict(self.analysis)
        if self.metadata:
            result["metadata"] = dict(self.metadata)
        return result


@dataclass(frozen=True, slots=True)
class AmbiguitySpan:
    """A source-text span where candidate analyses disagree."""

    start: int
    end: int
    surface: str
    readings: tuple[str, ...]
    reason: str = "candidate_disagreement"
    byte_start: int | None = None
    byte_end: int | None = None

    def to_dict(self) -> dict[str, Any]:
        result: dict[str, Any] = {
            "start": self.start,
            "end": self.end,
            "surface": self.surface,
            "readings": list(self.readings),
            "reason": self.reason,
        }
        if self.byte_start is not None and self.byte_end is not None:
            result["byte_start"] = self.byte_start
            result["byte_end"] = self.byte_end
        return result


@dataclass(frozen=True, slots=True)
class AmbiguityReport:
    """Candidate disagreement information for one input sentence."""

    text: str
    normalized_text: str
    spans: tuple[AmbiguitySpan, ...]
    candidate_count: int
    truncated: bool = False
    calibrated: bool = False
    reason: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "text": self.text,
            "normalized_text": self.normalized_text,
            "spans": [span.to_dict() for span in self.spans],
            "candidate_count": self.candidate_count,
            "truncated": self.truncated,
            "calibrated": self.calibrated,
            "reason": self.reason,
        }


def candidate_from_mapping(value: Mapping[str, Any], rank: int) -> AnalysisCandidate:
    """Decode a tolerant native mapping without inventing missing information."""

    if "pron" not in value or not isinstance(value["pron"], str):
        raise ValueError("candidate pron must be a string")
    pron = value["pron"]
    raw_rank = value.get("rank", rank)
    if isinstance(raw_rank, bool) or not isinstance(raw_rank, int) or raw_rank < 1:
        raise ValueError("candidate rank must be a positive integer")
    score = value.get("score")
    if score is not None and (isinstance(score, bool) or not isinstance(score, (int, float))):
        raise ValueError("candidate score must be a number or null")
    if score is not None and not math.isfinite(float(score)):
        raise ValueError("candidate score must be finite")
    raw_tokens = value.get("tokens", ())
    if not isinstance(raw_tokens, (list, tuple)) or any(
        not isinstance(token, Mapping) for token in raw_tokens
    ):
        raise ValueError("candidate tokens must be an array of objects")
    tokens = tuple(dict(token) for token in raw_tokens)
    metadata = value.get("metadata", {})
    if not isinstance(metadata, Mapping):
        raise ValueError("candidate metadata must be an object")
    analysis = value.get("analysis")
    if analysis is not None and not isinstance(analysis, Mapping):
        raise ValueError("candidate analysis must be an object")
    normalized_text = value.get("normalized_text")
    if normalized_text is not None and not isinstance(normalized_text, str):
        raise ValueError("candidate normalized_text must be a string or null")
    complete = value.get("complete", True)
    if not isinstance(complete, bool):
        raise ValueError("candidate complete must be a boolean")
    source = value.get("source")
    if source is not None and not isinstance(source, str):
        raise ValueError("candidate source must be a string or null")
    return AnalysisCandidate(
        rank=raw_rank,
        pron=pron,
        score=float(score) if score is not None else None,
        normalized_text=normalized_text,
        tokens=tokens,
        complete=complete,
        source=source,
        analysis=dict(analysis) if analysis is not None else None,
        metadata=dict(metadata),
    )


def normalize_candidates(payload: Any) -> tuple[AnalysisCandidate, ...]:
    """Normalize native JSON candidate payloads and reject malformed results."""

    if not isinstance(payload, Mapping):
        raise ValueError("native candidate output must be an object")
    values = payload.get("candidates")
    if not isinstance(values, list):
        raise ValueError("native candidate output must contain a candidates array")
    if any(not isinstance(value, Mapping) for value in values):
        raise ValueError("native candidate array must contain objects")
    completeness = payload.get("candidate_completeness")
    if completeness is not None and completeness not in {"complete", "partial", "unknown"}:
        raise ValueError("candidate_completeness must be complete, partial, or unknown")
    candidates = tuple(
        candidate_from_mapping(value, index + 1) for index, value in enumerate(values)
    )
    ranks = tuple(candidate.rank for candidate in candidates)
    if len(set(ranks)) != len(ranks):
        raise ValueError("candidate ranks must be unique")
    if ranks != tuple(sorted(ranks)):
        raise ValueError("candidate ranks must be in ascending order")
    if ranks != tuple(range(1, len(ranks) + 1)):
        raise ValueError("candidate ranks must be consecutive from one")
    if completeness == "unknown":
        return tuple(
            AnalysisCandidate(
                rank=candidate.rank,
                pron=candidate.pron,
                score=candidate.score,
                normalized_text=candidate.normalized_text,
                tokens=candidate.tokens,
                complete=None,
                source=candidate.source,
                analysis=candidate.analysis,
                metadata={**candidate.metadata, "candidate_completeness": completeness},
            )
            for candidate in candidates
        )
    return candidates
