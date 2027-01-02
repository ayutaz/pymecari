"""Guard rails for the optional manual N-best review example."""

from dataclasses import replace
from pathlib import Path
from runpy import run_path

import pytest

from pymecari import ContextDictionary, ContextRule
from pymecari.candidates import AnalysisCandidate

_example = run_path(str(Path(__file__).resolve().parents[2] / "examples" / "review_nbest.py"))
suggest = _example["suggest"]

TEXT = "目下の人"
READING = ContextRule("目下", "めした", right="の人")
RULES = ContextDictionary([READING])


def path(rank: int, pron: str, after: str = "のひと") -> AnalysisCandidate:
    return AnalysisCandidate(
        rank,
        pron + after,
        complete=None,
        tokens=(
            {"start": 0, "end": 2, "surface": "目下", "pron": pron},
            {"start": 2, "end": 4, "surface": "の人", "pron": after},
        ),
    )


FIRST = path(1, "もくか")
MATCH = path(2, "めした")


def test_first_matching_candidate_only():
    options = [FIRST, path(2, "めした", "のじん"), path(3, "めした"), path(4, "めした")]
    assert suggest(TEXT, options, RULES) is options[2]
    assert options[0].pron == "もくかのひと"
    assert suggest(TEXT, options[2:], RULES) is None
    assert suggest(TEXT, [], RULES) is None


@pytest.mark.parametrize(
    "candidate",
    [
        path(2, "めした", "のじん"),
        replace(MATCH, complete=False),
        replace(MATCH, pron="めした"),
        replace(MATCH, tokens=()),
        replace(MATCH, tokens=(dict(MATCH.tokens[0], end=1, surface="目"), MATCH.tokens[1])),
        replace(MATCH, tokens=(dict(MATCH.tokens[0], surface="別語"), MATCH.tokens[1])),
        replace(MATCH, tokens=({"start": 0, "end": 4, "surface": TEXT, "pron": MATCH.pron},)),
    ],
)
def test_skip_unverifiable_changes(candidate):
    assert suggest(TEXT, [FIRST, candidate], RULES) is None
    assert suggest(TEXT, [replace(FIRST, tokens=()), MATCH], RULES) is None


@pytest.mark.parametrize(
    "rules",
    [
        [replace(READING, accent_type=0)],
        [READING, replace(READING, pron="もっか")],
        [READING, ContextRule("人", "ひと")],
        [replace(READING, right="の仕事")],
    ],
)
def test_skip_accent_conflict_multiple_or_missing(rules):
    assert suggest(TEXT, [FIRST, MATCH], ContextDictionary(rules)) is None
