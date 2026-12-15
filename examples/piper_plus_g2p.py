"""piper-plus style phonemes and prosody symbols from pymecari.

Prints, for each sentence:

* ``mecari``  -- :func:`pymecari.phonemes.to_prosody_symbols` (Mecari accents)
* ``ojt``     -- piper-plus' own algorithm on pyopenjtalk labels, if
  ``pyopenjtalk`` (or ``pyopenjtalk-plus``) is installed

The output is a list of string tokens.  piper-plus additionally maps
multi-character tokens (``ky``, ``N_m`` ...) to single private-use code points
with its ``token_mapper.map_sequence`` before looking up model ids; do that on
the piper-plus side.

    python examples/piper_plus_g2p.py [sentence ...]
"""

from __future__ import annotations

import re
import sys
from types import ModuleType

import pymecari
from pymecari.phonemes import apply_n_variants, question_marker, to_phonemes, to_prosody_symbols

SENTENCES = [
    "東京へ行きます。",
    "今日はいい天気ですね。散歩しましょうか？",
    "日本の首都は東京です。",
]

_RE_PHONEME = re.compile(r"-([^+]+)\+")
_RE_A1 = re.compile(r"/A:([\d-]+)\+")
_RE_A2 = re.compile(r"\+([0-9]+)\+")
_RE_A3 = re.compile(r"\+([0-9]+)/")


def _load_pyopenjtalk() -> ModuleType | None:
    try:
        import pyopenjtalk  # noqa: PLC0415  (pyopenjtalk-plus installs this name too)
    except ImportError:
        return None
    return pyopenjtalk  # type: ignore[no-any-return]


def openjtalk_prosody(pyopenjtalk: ModuleType, text: str) -> list[str]:
    """piper-plus' Japanese prosody algorithm (phonemize/japanese.py) on OpenJTalk."""
    labels: list[str] = pyopenjtalk.extract_fullcontext(text)
    tokens: list[str] = []
    for idx, label in enumerate(labels):
        m_ph = _RE_PHONEME.search(label)
        if not m_ph or m_ph.group(1) == "sil":
            continue
        if m_ph.group(1) == "pau":
            tokens.append("_")
            continue
        tokens.append(m_ph.group(1))
        m_a1, m_a2, m_a3 = _RE_A1.search(label), _RE_A2.search(label), _RE_A3.search(label)
        if not (m_a1 and m_a2 and m_a3):
            continue
        a1, a2, a3 = int(m_a1.group(1)), int(m_a2.group(1)), int(m_a3.group(1))
        m_next = _RE_A2.search(labels[idx + 1]) if idx + 1 < len(labels) else None
        a2_next = int(m_next.group(1)) if m_next else -1
        if a1 == 0 and a2_next == a2 + 1:
            tokens.append("]")
        if a2 == a3 and a2_next == 1:
            tokens.append("#")
        if a2 == 1 and a2_next == 2:
            tokens.append("[")
    return ["^", *apply_n_variants(tokens), question_marker(text)]


def main(argv: list[str]) -> None:
    sentences = argv or SENTENCES
    pyopenjtalk = _load_pyopenjtalk()
    with pymecari.Analyzer("prons_pitch") as analyzer:
        for text in sentences:
            result = analyzer.analyze(text)
            print(text)
            print("  phonemes:", " ".join(to_phonemes(result)))
            print("  mecari:  ", " ".join(to_prosody_symbols(result)))
            print("  +devoice:", " ".join(to_prosody_symbols(result, devoice=True)))
            if pyopenjtalk is not None:
                print("  ojt:     ", " ".join(openjtalk_prosody(pyopenjtalk, text)))
    if pyopenjtalk is None:
        print("(install pyopenjtalk or pyopenjtalk-plus to compare with OpenJTalk)")


if __name__ == "__main__":
    main(sys.argv[1:])
