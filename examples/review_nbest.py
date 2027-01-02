"""Suggest an existing prons candidate for one context rule, without changing inference.

    python examples/review_nbest.py "目下の人にも礼を尽くそう。"

Use a cached prons model. Always review a suggestion in context. This example
does not select pitch accents or change the default pronunciation.
"""

from __future__ import annotations

import argparse
from collections.abc import Mapping, Sequence
from typing import Any

from pymecari import Analyzer, ContextDictionary
from pymecari.candidates import AnalysisCandidate
from pymecari.profiles import profile


def partition(
    text: str, candidate: AnalysisCandidate, start: int, end: int
) -> tuple[list[Mapping[str, Any]], str, list[Mapping[str, Any]]] | None:
    """Require a lossless partition of the original text at both rule edges."""
    if candidate.complete is False or not 0 <= start < end <= len(text):
        return None
    before, inside, after = [], [], []
    cursor = 0
    for item in candidate.tokens:
        left, right = item.get("start"), item.get("end")
        pron = item.get("pron")
        if (
            type(left) is not int
            or type(right) is not int
            or left != cursor
            or not left < right <= len(text)
            or text[left:right] != item.get("surface")
            or not isinstance(pron, str)
        ):
            return None
        cursor = right
        if right <= start:
            before.append(item)
        elif left >= end:
            after.append(item)
        elif start <= left and right <= end and pron:
            inside.append(pron)
        else:
            return None
    if cursor != len(text) or candidate.pron != "".join(item["pron"] for item in candidate.tokens):
        return None
    return before, "".join(inside), after


def suggest(
    text: str, paths: Sequence[AnalysisCandidate], dictionary: ContextDictionary
) -> AnalysisCandidate | None:
    """Return the first matching alternative with identical surrounding tokens."""
    matches = dictionary.explain(text)
    if not paths or len(matches) != 1 or (rule := matches[0].override) is None:
        return None
    if rule.accent_type is not None:
        return None
    original = partition(text, paths[0], rule.start, rule.end)
    if original is None or original[1] == rule.pron:
        return None
    wanted = (original[0], rule.pron, original[2])
    for candidate in paths[1:]:
        if partition(text, candidate, rule.start, rule.end) == wanted:
            return candidate
    return None


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("text")
    args = parser.parse_args()
    with Analyzer("prons", offline=True) as analyzer:
        paths = analyzer.analyze_nbest(args.text, k=5)
        current = analyzer.pronunciation(args.text)
    print("Original:", current)
    alternative = (
        suggest(args.text, paths, profile(groups=["context"]))
        if paths and paths[0].pron == current
        else None
    )
    if alternative is None:
        print("No alternative suggested.")
    else:
        print(f"Review rank {alternative.rank}: {alternative.pron}")


if __name__ == "__main__":
    main()
