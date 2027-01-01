"""Exercise an installed training kit without a build workspace or network."""

import argparse
import hashlib
import json
import os
import platform
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from pymecari import Analyzer

DATA = Path(__file__).resolve().parents[2] / "benchmarks/data"


def observe(model=None):
    with Analyzer("prons_pitch", model_path=model, offline=True) as analyzer:
        return analyzer.pronunciation_batch(["目下の課題を整理する。", "人気のない広場に着く。"])


def check(kit: Path, folder: Path) -> None:
    base = observe()
    with Analyzer("prons_pitch", offline=True) as analyzer:
        base_path = Path(analyzer.model_info.path).resolve()
    args = [
        sys.executable,
        "-m",
        "pymecari",
        "train",
        "--tools",
        str(kit.resolve()),
        "--train",
        str(DATA / "adaptation_train.jsonl"),
        "--dev",
        str(DATA / "adaptation_dev.jsonl"),
        "--output",
        "output",
        "--arow-r",
        "200",
        "--keep-unquantized",
    ]
    env = {**os.environ, "PYMECARI_OFFLINE": "1", "PATH": "/usr/bin:/bin"}
    env.pop("RUNFILES_DIR", None)
    run = subprocess.run(args, check=True, stdout=subprocess.PIPE, env=env, cwd=folder)
    output = folder / "output"
    report = json.loads((output / "report.json").read_bytes())
    model = output / "candidate.bin"
    if (
        report != json.loads(run.stdout)
        or report["sha256"] != hashlib.sha256(model.read_bytes()).hexdigest()
    ):
        raise ValueError("invalid training report or candidate")
    if (
        report["unquantized_sha256"]
        != hashlib.sha256((output / "unquantized.bin").read_bytes()).hexdigest()
    ):
        raise ValueError("invalid pre-quantization digest")
    if report["train"] != 80 or report["dev"] != 4:
        raise ValueError("unexpected fixture counts")
    learned = observe(model)
    if learned == base or observe(shutil.copy2(model, folder / "moved.bin")) != learned:
        raise ValueError("adaptation had no effect or changed after relocation")
    if observe() != base:
        raise ValueError("base model changed")
    root = DATA.parents[1]
    comparison = subprocess.run(
        [
            sys.executable,
            str(root / "benchmarks/eval_adaptation.py"),
            "--release-check",
            "--second-holdout",
            "--base",
            str(base_path),
            "--candidate",
            str(model),
            "--unquantized",
            str(output / "unquantized.bin"),
            "--context-dict",
            str(DATA / "adaptation.context.json"),
            "--regression",
            str(root / "tests/data/golden/prons_pitch.jsonl"),
        ],
        check=True,
        stdout=subprocess.PIPE,
        env=env,
        cwd=folder,
    )
    expected = root / "docs/benchmarks/v0.6.0/adapt-holdout-v2.json"
    reference = json.loads(expected.read_bytes())
    if platform.system() == "Linux" and platform.machine().lower() in {"aarch64", "arm64"}:
        replay = json.loads((DATA / "adaptation_linux_aarch64.json").read_bytes())
        reference["sha256"]["unquantized"] = replay["unquantized_sha256"]
    if json.loads(comparison.stdout) != reference:
        raise ValueError("frozen readings, controls or quantization regression changed")
    print("Offline training smoke passed", report["sha256"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("kit", type=Path)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as temp:
        check(args.kit, Path(temp))
