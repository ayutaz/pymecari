"""Dataset loaders for eval_accuracy.py (standard library only).

Each item: {"id", "text", "pron" (katakana pronunciation), "phrases": [{"moras": [...], "accent": int}] | None}
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

if __package__:
    from . import _common as C
else:
    import _common as C


def _parse_accent_column(acc: str) -> list[dict[str, Any]] | None:
    """'キョーワ:1/イー:1' -> phrases. Empty -> None."""
    acc = acc.strip()
    if not acc:
        return None
    phrases = []
    for part in acc.split("/"):
        kana, _, a = part.rpartition(":")
        phrases.append({"moras": C.split_moras(kana), "accent": int(a)})
    return phrases


def load_hard(quick: bool = False) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    rows = C.load_hard_readings()
    items = []
    for r in rows:
        items.append({
            "id": r["id"],
            "text": r["text"],
            "pron": r["pron"],
            "phrases": _parse_accent_column(r.get("accent", "")),
            "category": r.get("category"),
        })
    meta = {
        "title": "hard_readings（自作の難読・読み分け文）",
        "source": "benchmarks/data/hard_readings.tsv（本リポジトリで作成）",
        "n": len(items),
        "n_accent": sum(1 for it in items if it["phrases"]),
    }
    return items, meta


def load(name: str, *, quick: bool = False, jsut_dir: Path | None = None) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    if name == "hard":
        return load_hard(quick)
    if name == "jsut":
        if __package__:
            from . import jsut_label
        else:
            import jsut_label

        return jsut_label.load(quick=quick, local_dir=jsut_dir)
    if name == "ita":
        if __package__:
            from . import ita_corpus
        else:
            import ita_corpus

        return ita_corpus.load(quick=quick)
    raise ValueError(f"unknown dataset {name!r}")
