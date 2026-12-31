"""Opt-in mecari_vv frontend. Pass that project's MecariToken constructor.

No voice engine, synthesis or subprocess is needed for this adapter.
"""

from collections.abc import Iterable
from pathlib import Path
from typing import Any

from .. import Analyzer


def run_pymecari_batch(
    sentences: Iterable[str], token_type: Any, *, model_path: str | Path | None = None
) -> list[list[Any]]:
    """Retain raw LTSV pitch and pause markers for tokens_to_accent_phrases."""
    results = []
    with Analyzer("prons_pitch", model_path=model_path) as analyzer:
        for sentence in sentences:
            line = sentence.replace("\n", " ").strip()
            if not line:
                raise ValueError("empty input would make CLI sentence boundaries ambiguous")
            data = analyzer.analyze_options(line, output_format="ltsv")
            if not isinstance(data, str):
                raise TypeError("expected LTSV text")
            tokens = []
            for record in data.splitlines():
                if record:
                    fields = dict(field.split(":", 1) for field in record.split("\t"))
                    tokens.append(token_type(surface=fields["surface"], pron=fields["pron"]))
            results.append(tokens)
    return results
