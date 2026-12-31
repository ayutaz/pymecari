"""Compare all five model families on frozen synthetic examples in offline CI."""

import json
import platform
import tempfile
from pathlib import Path

from domain_quality import BASELINE, compare
from domain_quality import main as domains

from pymecari import Analyzer
from pymecari._quality import score
from pymecari.profiles import profile
from pymecari.training import compare_settings, render_report, train
from pymecari.training_kit import ensure_training_kit

DATA = Path(__file__).resolve().parents[2] / "benchmarks/data"


def rows(name):
    return [
        json.loads(line)
        for line in (DATA / (name + ".jsonl")).read_text(encoding="utf-8").splitlines()
    ]


def evaluate(model, target, accent):
    cases = rows("quality_pitch" if accent else "quality_holdout")
    rules = profile(row["text"] for row in cases)
    outputs = {}
    for label, file in (
        ("base", None),
        ("unquantized", "unquantized.bin"),
        ("fixed8", "candidate.bin"),
    ):
        with Analyzer(model, model_path=target / file if file else None, offline=True) as a:
            for row in cases:
                text = row["text"]
                start = text.index(row["surface"])
                end = start + len(row["surface"])
                record = outputs.setdefault(
                    row["id"],
                    {
                        "group": row.get(
                            "category", "flat" if row.get("accent_type") == 0 else "nucleus"
                        )
                    },
                )
                for suffix, dictionary in (("", None), ("+profile", rules)):
                    result = (
                        a.analyze_with(text, dictionary=dictionary)
                        if dictionary
                        else a.analyze(text)
                    )
                    metrics = score(result, start, end, row["pron"], row.get("accent_type"))
                    record[label + suffix] = {
                        "score": metrics,
                        "pron": result.pron,
                        "phrases": [
                            (p.start, p.end, p.pron, p.accent_type) for p in result.accent_phrases
                        ],
                    }
    for label in ("base", "base+profile", "unquantized", "fixed8", "fixed8+profile"):
        print(
            model,
            accent,
            label,
            {
                key: sum(row[label]["score"][key] is True for row in outputs.values())
                for key in next(iter(outputs.values()))[label]["score"]
            },
        )
    return outputs


def main():
    tools = ensure_training_kit(destination="build/training", offline=True)
    result = {
        "domains": domains(),
        "system": platform.platform(),
        "cpu": platform.processor(),
        "python": platform.python_version(),
    }
    with tempfile.TemporaryDirectory() as tmp:
        result["trials"] = compare_settings(
            DATA / "adaptation_train.jsonl",
            DATA / "adaptation_dev.jsonl",
            Path(tmp) / "grid",
            [{"epochs": 1}, {"epochs": 2}],
            tools=tools,
        )
        for model in ("readings", "prons", "readings_pitch", "prons_pitch", "tenji"):
            for accent in [False, True] if model.endswith("_pitch") else [False]:
                key = model + ("-accent" if accent else "")
                target = Path(tmp) / key
                prefix = "quality_" if accent else "adaptation_"
                fit = prefix + "train"
                dev = prefix + "dev"
                evaluation = "quality_pitch" if accent else "quality_holdout"
                texts = [r["text"] for split in (fit, dev, evaluation) for r in rows(split)]
                if len(set(texts)) != len(texts):
                    raise ValueError("overlapping data")
                report = train(
                    model=model,
                    tools=tools,
                    offline=True,
                    train_accent=accent,
                    train=DATA / (fit + ".jsonl"),
                    dev=DATA / (dev + ".jsonl"),
                    epochs=2,
                    output=target,
                    keep_unquantized=True,
                )
                print(render_report(report))
                result[key] = {"sha256": report["sha256"], "rows": evaluate(model, target, accent)}
    result["regression"] = compare(
        result["domains"], json.loads(BASELINE.read_text(encoding="utf-8"))
    )
    print("Domain changes", result["regression"])
    Path("quality.json").write_text(
        json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    if result["regression"]["losses"]:
        raise ValueError("domain regression (see quality.json for TSV line numbers)")


if __name__ == "__main__":
    main()
