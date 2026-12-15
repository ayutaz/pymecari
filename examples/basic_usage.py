"""Basic usage of pymecari.

The first call downloads the Mecari model (tens of MB) into the cache directory
(``PYMECARI_CACHE_DIR`` or ``~/.cache/pymecari``). Run ``pymecari.download_model()``
beforehand, or set ``PYMECARI_OFFLINE=1`` to forbid network access.

    python examples/basic_usage.py
"""

from __future__ import annotations

import pymecari

TEXT = "今日は良い天気ですね。"


def main() -> None:
    print("pymecari", pymecari.__version__)

    # Whole-sentence strings.
    print("reading:      ", pymecari.reading(TEXT))  # model "readings"
    print("pronunciation:", pymecari.pronunciation(TEXT))  # model "prons"

    # Accent phrases: accent_type is the 1-based nucleus mora, 0 = heiban (flat).
    for phrase in pymecari.accent(TEXT):
        print(f"  {phrase.text}\t{phrase.pron}\taccent={phrase.accent_type}")

    # Phonemes for TTS front ends, or katakana moras with kana=True.
    print("g2p:  ", " ".join(pymecari.g2p(TEXT)))
    print("moras:", " ".join(pymecari.g2p(TEXT, kana=True)))

    # Structured result with tokens and character / byte offsets.
    result = pymecari.analyze(TEXT)
    print("normalized:", result.normalized_text)
    for token in result.tokens:
        print(f"  [{token.start}:{token.end}] {token.surface}\t{token.pron}")
    print(result.to_json())


if __name__ == "__main__":
    main()
