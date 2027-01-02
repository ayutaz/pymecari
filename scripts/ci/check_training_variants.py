"""Offline integration of the optional Python trainer with the CI archive."""

from __future__ import annotations

import json
import tempfile
from pathlib import Path

from pymecari import Analyzer
from pymecari.training import train
from pymecari.training_kit import ensure_training_kit

DATA = Path(__file__).resolve().parents[2] / "benchmarks/data"


def annotated(root: Path, name: str, texts: list[str]) -> Path:
    path = root / (name + ".jsonl")
    with path.open("w", encoding="utf-8") as f:
        for i, sentence in enumerate(texts):
            text = "日本の" + sentence
            f.write(
                json.dumps(
                    dict(
                        id=f"{name}-{i}",
                        text=text,
                        surface="日本",
                        start=0,
                        end=2,
                        approved=True,
                        reason="second span",
                        pron="にほん",
                        accent_type=2,
                    )
                )
                + "\n"
            )
            pos = text.index("コード")
            f.write(
                json.dumps(
                    dict(
                        id=f"{name}-{i}",
                        text=text,
                        surface="コード",
                        start=pos,
                        end=pos + 3,
                        approved=True,
                        reason="test preference",
                        pron="こーど",
                        accent_type=0,
                    ),
                    ensure_ascii=False,
                )
                + "\n"
            )
    return path


def main() -> None:
    tools = ensure_training_kit(destination="build/training", offline=True)
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        fit = annotated(
            root, "accent-fit", ["コードを調べる。", "コードを記録した。", "コードを覚える。"]
        )
        dev = annotated(root, "accent-dev", ["コードを修正した。"])
        for model in ("readings", "readings_pitch", "prons", "tenji", "prons_pitch"):
            for accent in [False, True] if model.endswith("_pitch") else [False]:
                target = root / f"{model}-{accent}"
                report = train(
                    model=model,
                    train_accent=accent,
                    tools=tools,
                    offline=True,
                    train=fit if accent else DATA / "adaptation_train.jsonl",
                    dev=dev if accent else DATA / "adaptation_dev.jsonl",
                    epochs=2,
                    output=target,
                )
                if accent and (
                    set(report["scores"]) != {"accent-dev-0@0-2", "accent-dev-0@3-6"}
                    or report["sentences"]["dev"] != 1
                    or report["accent_changes"]["dev"]["overall"]["all"]["sentences"] != 1
                ):
                    raise ValueError("missing multi-span dev score")
                with Analyzer(model, model_path=target / "candidate.bin", offline=True) as analyzer:
                    if not analyzer.analyze("コードを確認する。").pron:
                        raise ValueError("empty training result")
                print("Reloaded", model, "accent", accent, report["sha256"], flush=True)


if __name__ == "__main__":
    main()
