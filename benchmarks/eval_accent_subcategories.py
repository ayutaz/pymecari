"""Break down the JSUT accent evaluation into auditable error subcategories.

This is a thin, standard-library-only wrapper around :mod:`eval_accuracy`.
Labels and predictions are inputs so the script never silently changes the
model, dataset revision, or wheel being measured.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

if __package__:
    from . import _common as C
    from . import datasets as D
    from . import eval_accuracy as E
else:
    import _common as C
    import datasets as D
    import eval_accuracy as E

_SMALL_KANA = set("ァィゥェォャュョヮ")
_SHORT_MORA_MAX = 10
_MEDIUM_MORA_MAX = 20


def _ref_moras(item: dict[str, Any]) -> list[str]:
    return C.split_moras(C.normalize_pron(item["pron"], "strict"))


def categories(item: dict[str, Any]) -> set[str]:
    """Return mutually useful, independently interpretable JSUT categories."""
    phrases = item.get("phrases") or []
    moras = _ref_moras(item)
    accents = [phrase.get("accent") for phrase in phrases]
    if not accents or None in accents:
        out = {"missing_reference"}
    else:
        out = {"nucleus_reference" if any(a > 0 for a in accents) else "flat_reference"}
    n = len(moras)
    if n <= _SHORT_MORA_MAX:
        out.add("mora_short")
    elif n <= _MEDIUM_MORA_MAX:
        out.add("mora_medium")
    else:
        out.add("mora_long")
    if any("ー" in m or "ッ" in m or "ン" in m for m in moras):
        out.add("special_mora")
    if any(any(ch in _SMALL_KANA for ch in m) for m in moras):
        out.add("small_kana")
    return out


def _summary(refs: list[dict[str, Any]], preds: dict[str, dict[str, Any]]) -> dict[str, Any]:
    scored = E.score(refs, preds, with_accent=True)
    acc = scored.get("accent_all", {})
    pron = scored.get("pron_strict", {})
    return {
        "sentences": len(refs),
        "pron_strict_exact": pron.get("exact_count"),
        "pron_strict_sentence_exact": pron.get("sentence_exact"),
        "mora_error_rate": pron.get("mora_error_rate"),
        "mora_edits": pron.get("mora_edits"),
        "ref_moras": pron.get("ref_moras"),
        "accent_boundary_f1": (acc.get("boundary") or {}).get("f1"),
        "accent_nucleus_f1": (acc.get("nucleus_distinguish") or {}).get("f1"),
        "accent_nucleus_f1_odaka_as_heiban": (acc.get("nucleus_odaka_as_heiban") or {}).get("f1"),
        "accent_phrases": acc.get("phrases"),
    }


def run(
    predictions: Path, *, quick: bool = False, labels_dir: Path | None = None
) -> dict[str, Any]:
    refs, meta = D.load("jsut", quick=quick, jsut_dir=labels_dir)
    preds: dict[str, dict[str, Any]] = {}
    with predictions.open(encoding="utf-8") as f:
        for line in f:
            row = json.loads(line)
            preds[row["id"]] = row
    groups: dict[str, list[dict[str, Any]]] = {}
    missing = 0
    for ref in refs:
        if ref["id"] not in preds:
            missing += 1
            continue
        for name in categories(ref):
            groups.setdefault(name, []).append(ref)
    return {
        "benchmark": "eval_accent_subcategories",
        "dataset": meta,
        "predictions": str(predictions),
        "missing_predictions": missing,
        "categories": {name: _summary(items, preds) for name, items in sorted(groups.items())},
    }


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--predictions", type=Path, required=True)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--labels-dir", type=Path)
    ap.add_argument("--quick", action="store_true")
    args = ap.parse_args()
    result = run(args.predictions, quick=args.quick, labels_dir=args.labels_dir)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    for name, row in result["categories"].items():
        print(
            f"{name}: n={row['sentences']} exact={row['pron_strict_sentence_exact']:.4f} "
            f"boundary_f1={row['accent_boundary_f1']!s} nucleus_f1={row['accent_nucleus_f1']!s}"
        )


if __name__ == "__main__":
    main()
