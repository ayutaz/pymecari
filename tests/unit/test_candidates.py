"""Candidate and ambiguity JSON normalization."""

from __future__ import annotations

import pytest

from pymecari.candidates import normalize_candidates


def test_native_candidate_completeness_is_preserved() -> None:
    candidates = normalize_candidates(
        {
            "candidate_completeness": "unknown",
            "candidates": [
                {
                    "rank": 1,
                    "pron": "とうきょう",
                    "tokens": [],
                    "analysis": {"normalized_text": "東京"},
                }
            ],
        }
    )
    assert len(candidates) == 1
    assert candidates[0].complete is None
    assert candidates[0].metadata["candidate_completeness"] == "unknown"
    assert candidates[0].analysis == {"normalized_text": "東京"}


def test_malformed_candidate_payload_is_rejected() -> None:
    with pytest.raises(ValueError, match="candidates array"):
        normalize_candidates({"candidate_completeness": "unknown"})
    with pytest.raises(ValueError, match="candidate array"):
        normalize_candidates({"candidates": [None]})
    with pytest.raises(ValueError, match="candidate pron"):
        normalize_candidates({"candidates": [{"rank": 1, "tokens": []}]})
    with pytest.raises(ValueError, match="candidate score"):
        normalize_candidates({"candidates": [{"rank": 1, "pron": "x", "score": "bad"}]})
    with pytest.raises(ValueError, match="candidate complete"):
        normalize_candidates({"candidates": [{"rank": 1, "pron": "x", "complete": 1}]})
    with pytest.raises(ValueError, match="candidate_completeness"):
        normalize_candidates({"candidate_completeness": "bogus", "candidates": []})
    with pytest.raises(ValueError, match="unique"):
        normalize_candidates(
            {
                "candidates": [
                    {"rank": 1, "pron": "x"},
                    {"rank": 1, "pron": "y"},
                ]
            }
        )
    with pytest.raises(ValueError, match="ascending"):
        normalize_candidates(
            {
                "candidates": [
                    {"rank": 2, "pron": "x"},
                    {"rank": 1, "pron": "y"},
                ]
            }
        )


def test_rank_gaps_are_rejected():
    with pytest.raises(ValueError, match="consecutive"):
        normalize_candidates({"candidates": [{"rank": 2, "pron": "a"}]})
