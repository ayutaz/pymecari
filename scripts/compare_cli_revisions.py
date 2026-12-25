"""Compare two installed bindings against both official CLI and model revisions.

Run with the new wheel's Python. Use the other interpreter only to load its wheel.
Never split output on Unicode line separators or guess boundaries in LTSV tokens.
"""

import argparse
import hashlib
import json
import subprocess
import sys
import tempfile
from pathlib import Path

import compare_with_cli as parity


def digest(data):
    return hashlib.sha256(data).hexdigest()


def render(model, texts):
    engine = parity.PymecariBackend(model.read_bytes())
    try:
        return {
            fmt: [engine.analyze_corpus(text, fmt) for text in texts] for fmt in ("mcorpus", "ltsv")
        }
    finally:
        engine.close()


def compare(left, right, units):
    return [unit.uid for unit, a, b in zip(units, left, right, strict=True) if a != b]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for option in ("old-python", "old-cli", "new-cli", "old-models", "new-models", "output"):
        parser.add_argument("--" + option, type=Path, required=True)
    args = parser.parse_args()
    corpus = Path(__file__).resolve().parents[1] / "tests/data/test_sentences.tsv"
    units, notes = parity.build_units(parity.load_sentences(corpus))
    texts = [unit.text for unit in units]
    results = {
        "input_sha256": digest(corpus.read_bytes()),
        "units": len(texts),
        "split_or_empty": len(notes),
        "cli_sha256": [digest(p.read_bytes()) for p in (args.old_cli, args.new_cli)],
        "models": {},
    }
    with tempfile.TemporaryDirectory() as tmp:
        for name in ("readings", "readings_pitch", "prons", "prons_pitch"):
            records = results["models"][name] = {}
            for age, folder in (("old", args.old_models), ("new", args.new_models)):
                model = folder / f"mecari_{name}.bin"
                records[age + "_sha256"] = digest(model.read_bytes())
                old = subprocess.run(
                    [str(args.old_python), str(Path(__file__).resolve()), "--render", str(model)],
                    input=json.dumps(texts).encode(),
                    capture_output=True,
                    timeout=120,
                    check=True,
                )
                bindings = {"old": json.loads(old.stdout), "new": render(model, texts)}
                for fmt, split in (("mcorpus", parity.split_mcorpus), ("ltsv", parity.split_ltsv)):
                    outputs = {}
                    for version, cli in (("old", args.old_cli), ("new", args.new_cli)):
                        status, data, _, _ = parity._run_cli_once(
                            str(cli),
                            str(model),
                            fmt,
                            texts,
                            Path(tmp),
                            120,
                            predict_accents=name.endswith("_pitch"),
                        )
                        if status:
                            raise RuntimeError((name, age, version, fmt, status))
                        official = split(data)
                        wrapper = bindings[version][fmt]
                        mismatches = compare(official, wrapper, units)
                        records[f"{age}_model_{version}_code_{fmt}"] = {
                            "cli": digest(data.encode()),
                            "wheel": digest("".join(wrapper).encode()),
                            "mismatches": mismatches,
                        }
                        outputs[version] = official
                    records[f"{age}_model_code_delta_{fmt}"] = compare(
                        outputs["old"], outputs["new"], units
                    )
                    if age == "old":
                        records["_old_" + fmt] = outputs
                    else:
                        previous = records.pop("_old_" + fmt)
                        for version in outputs:
                            records[f"{version}_code_model_delta_{fmt}"] = compare(
                                previous[version], outputs[version], units
                            )
    args.output.write_text(json.dumps(results, indent=2) + "\n", encoding="utf-8")
    if any(
        isinstance(row, dict) and row["mismatches"]
        for model in results["models"].values()
        for row in model.values()
    ):
        raise SystemExit("wrapper differences found; see the output report")


if __name__ == "__main__":
    if sys.argv[1:2] == ["--render"]:
        print(json.dumps(render(Path(sys.argv[2]), json.load(sys.stdin))))
    else:
        main()
