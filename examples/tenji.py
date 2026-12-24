"""Japanese text to Unicode Japanese braille.

This example shows the four explicit stages in the Tenji API:

* Japanese text -> Tenji-compatible kana (requires the Mecari ``tenji`` and
  Google Tenji whitespace models),
* Japanese text -> Unicode Japanese braille,
* kana -> braille, and
* braille -> hiragana (the last two do not load a model).

The model-backed path downloads into the normal pymecari cache on first use.
Use ``--offline`` to prove that a prepared cache is sufficient, or pass local
model paths with ``--model-path`` and ``--whitespace-model-path``.  Importing
this file never downloads a model.

Examples::

    python examples/tenji.py "東京の23区"
    python examples/tenji.py --kana "とーきょーの 23く"
    PYMECARI_OFFLINE=1 python examples/tenji.py "東京の23区" --offline
"""

from __future__ import annotations

import argparse
import contextlib
import json
import sys
from dataclasses import asdict
from pathlib import Path
from typing import Any

import pymecari


def _result_dict(result: Any) -> dict[str, Any]:
    """Serialize a TenjiResult while retaining both byte and Python offsets."""

    return asdict(result)


def convert(
    text: str,
    *,
    kana_input: bool = False,
    offline: bool | None = None,
    model_path: str | Path | None = None,
    whitespace_model_path: str | Path | None = None,
) -> dict[str, dict[str, Any]]:
    """Run the example pipeline and return JSON-serializable stage results.

    ``kana_input=True`` intentionally uses only model-free conversion.  For
    Japanese input, the converter is scoped to a context manager so its native
    handles and model mappings are released even when serialization fails.
    """

    if kana_input:
        braille = pymecari.kana_to_tenji(text)
        reverse = pymecari.tenji_to_hiragana(braille.output)
        return {"kana_to_tenji": _result_dict(braille), "tenji_to_hiragana": _result_dict(reverse)}

    with pymecari.TenjiConverter(
        mecari_model_path=model_path,
        whitespace_model_path=whitespace_model_path,
        offline=offline,
    ) as converter:
        kana = converter.japanese_to_kana_for_tenji(text)
        braille = converter.japanese_to_tenji(text)
    reverse = pymecari.tenji_to_hiragana(braille.output)
    return {
        "japanese_to_kana": _result_dict(kana),
        "japanese_to_tenji": _result_dict(braille),
        "tenji_to_hiragana": _result_dict(reverse),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("text", help="Japanese text or kana when --kana is used")
    parser.add_argument(
        "--kana", action="store_true", help="treat text as kana and skip model loading"
    )
    parser.add_argument(
        "--offline", action="store_true", help="forbid model downloads in the Japanese path"
    )
    parser.add_argument("--model-path", type=Path, help="local mecari_tenji.bin or .bin.xz")
    parser.add_argument("--whitespace-model-path", type=Path, help="local ja_tenji_whitespace.bin")
    args = parser.parse_args(argv)
    result = convert(
        args.text,
        kana_input=args.kana,
        offline=True if args.offline else None,
        model_path=args.model_path,
        whitespace_model_path=args.whitespace_model_path,
    )
    # Windows consoles commonly default to cp932, which cannot represent all
    # Unicode braille cells.  Keep the JSON human-readable when the stream can
    # be reconfigured, while still working with redirected/non-reconfigurable
    # streams.
    with contextlib.suppress(AttributeError, ValueError):
        sys.stdout.reconfigure(encoding="utf-8")
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
