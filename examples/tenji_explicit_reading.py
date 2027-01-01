"""Convert a reviewed full-text reading to Japanese braille.

The edit spans in the result refer to the explicit kana reading.  They are
not offsets in the original Japanese text, because no kanji-to-kana alignment
is inferred by this example.
"""

from pymecari.tenji import japanese_to_tenji_with_reading


def main() -> None:
    result = japanese_to_tenji_with_reading("各務原", "かかみがはら")
    print(result.output)
    print(f"reading={result.reading!r} edits={len(result.edits)}")


if __name__ == "__main__":
    main()
