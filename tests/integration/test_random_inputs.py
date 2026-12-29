"""Seeded random texts on all models: no crash, structural invariants, and the
batch / streaming paths agree with single calls.

The texts mix Japanese scripts with control characters (including NUL),
noncharacters, private-use and astral code points, emoji with ZWJ and variation
selectors, combining marks and other scripts. The seed is fixed, so a failure
is reproducible; ``PYMECARI_RANDOM_SEED`` / ``PYMECARI_RANDOM_COUNT`` override
the seed and the number of texts.
"""

from __future__ import annotations

import os
import random
from collections.abc import Callable
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from pymecari import Analyzer
    from pymecari.types import AnalysisResult

Invariants = Callable[["AnalysisResult", str], None]

_RANGES = (
    (0x20, 0x7E),  # ASCII
    (0x00, 0x1F),  # C0 controls, NUL included
    (0xA0, 0xFF),  # Latin-1
    (0x3041, 0x3096),  # hiragana
    (0x30A1, 0x30FA),  # katakana
    (0xFF61, 0xFF9F),  # half-width katakana
    (0x4E00, 0x9FFF),  # CJK
    (0x20000, 0x2A6DF),  # CJK extension B (astral)
    (0xFF01, 0xFF5E),  # full-width ASCII
    (0x2000, 0x206F),  # general punctuation
    (0x2460, 0x24FF),  # enclosed alphanumerics
    (0x3200, 0x33FF),  # enclosed CJK, CJK compatibility
    (0x0300, 0x036F),  # combining marks
    (0xFE00, 0xFE0F),  # variation selectors
    (0x1F300, 0x1FAFF),  # emoji
    (0xAC00, 0xD7A3),  # Hangul
    (0x0600, 0x06FF),  # Arabic
    (0x0400, 0x04FF),  # Cyrillic
    (0xE000, 0xE0FF),  # private use
)
_SPECIAL = (
    "‍",  # ZWJ
    "﻿",  # BOM
    " ",  # line separator
    "￿",  # noncharacter
    "￾",  # noncharacter
    "゙",  # combining dakuten
    "゚",
    "\U000e0001",  # language tag
    "\x7f",
    "\x85",
    "ー",
    "っ",
    "ゃ",
    "。",
    "、",
    "\t",
    "\n",
    "\r\n",
    " ",
    "　",
)
_LENGTHS = (0, 1, 2, 5, 20, 80, 300)


def _random_texts(seed: int, count: int) -> list[str]:
    rng = random.Random(seed)
    texts = []
    for _ in range(count):
        chars = []
        for _ in range(rng.choice(_LENGTHS)):
            if rng.random() < 0.2:
                chars.append(rng.choice(_SPECIAL))
            else:
                lo, hi = rng.choice(_RANGES)
                chars.append(chr(rng.randint(lo, hi)))
        texts.append("".join(chars))
    return texts


_TEXTS = _random_texts(
    int(os.environ.get("PYMECARI_RANDOM_SEED", "20261217")),
    int(os.environ.get("PYMECARI_RANDOM_COUNT", "300")),
)


def test_joiner_next_to_whitespace(analyzer: Analyzer, invariants: Invariants) -> None:
    # MakeTraversable must retain a connected boundary when a ZWJ prevents
    # splitting before or after the whitespace.
    texts = ["\u200d\u3000裹", "裹 \u200d裹", "裹\u200d  裹", "👩\u200d💻 裹"]
    singles = [analyzer.analyze(text) for text in texts]
    for result, text in zip(singles, texts, strict=True):
        invariants(result, text)
    assert analyzer.analyze_batch(texts, num_threads=2) == singles


def test_random_texts(analyzer: Analyzer, invariants: Invariants) -> None:
    singles = []
    for text in _TEXTS:
        result = analyzer.analyze(text)
        invariants(result, text)
        singles.append(result.to_dict())

    batch = analyzer.analyze_batch(_TEXTS, num_threads=4)
    assert [r.to_dict() for r in batch] == singles

    prons = list(analyzer.analyze_iter(_TEXTS, num_threads=4, batch_size=7, output="pron"))
    assert prons == [r.pron for r in batch]

    returned = list(analyzer.analyze_iter(_TEXTS, num_threads=4, on_error="return"))
    assert [r.to_dict() for r in returned] == singles
