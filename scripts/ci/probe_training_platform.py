"""Exercise the upstream executables on the build host. Never package them."""

from __future__ import annotations

import hashlib
import os
import platform
import shutil
import subprocess
import tempfile
from pathlib import Path

from pymecari import Analyzer, _training

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "benchmarks/data"
WS = ROOT / "build/ws"


def main() -> None:
    # Windows runner images can provide Bazelisk as an npm .CMD wrapper.
    bazel = shutil.which(os.environ.get("BAZEL", "bazelisk"))
    if bazel is None:
        raise RuntimeError("Bazelisk is missing from PATH")
    flags = ["--config=opt"]
    if platform.system() == "Windows" and platform.machine().lower() == "arm64":
        flags.append("--config=windows_arm64")
    trainer = "//mecari:mecari_train_main"
    quantizer = "//mecari/tools:quantize_model_main"
    subprocess.run([bazel, "build", *flags, trainer, quantizer], cwd=WS, check=True)
    os.environ["PYMECARI_OFFLINE"] = "1"
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        train = _training._load(DATA / "adaptation_train.jsonl", set(), set())
        dev = _training._load(DATA / "adaptation_dev.jsonl", set(), set())
        for key, rows in [("train", train), ("dev", dev)]:
            (root / key).write_bytes("".join(s.markup() + "\n" for s in rows).encode())
        dictionary = sorted({(s.surface, s.pron) for s in train})
        (root / "words").write_bytes(
            "".join(f"surface:{s}\tpron:{p}\n" for s, p in dictionary).encode()
        )
        with Analyzer("prons_pitch", offline=True) as base:
            model = base.model_info.path
            if model is None:
                raise ValueError("missing base")
        subprocess.run(
            [
                bazel,
                "run",
                *flags,
                trainer,
                "--",
                f"--initial_model={model}",
                f"--dictionary={root / 'words'}",
                f"--training_data={root / 'train'}",
                f"--test_data={root / 'dev'}",
                f"--model_prefix={root / 'trial'}",
                "--pron_type=prons",
                "--ja_train_accent=false",
                "--optimizer_arow_fobos_r=200.0",
                "--optimizer_arow_fobos_c=0.0001",
                "--margin_bonus=0.25",
                "--max_epochs=10",
                "--best_tolerant_epochs=5",
                "--lattice_builder_threads=2",
            ],
            cwd=WS,
            check=True,
        )
        out = root / "candidate.bin"
        subprocess.run(
            [
                bazel,
                "run",
                *flags,
                quantizer,
                "--",
                f"--model={root / 'trial.model'}",
                f"--output={out}",
                "--type=fixed8",
            ],
            cwd=WS,
            check=True,
        )
        with Analyzer("prons_pitch", model_path=out, offline=True) as candidate:
            print(candidate.pronunciation_batch([x.text for x in dev]))
        digest = hashlib.sha256(out.read_bytes()).hexdigest()
        print(platform.system(), platform.machine(), digest)
        if digest != "876d5c006c610f49264b7202778ea303220ba0408be762d1327f49155917a3c4":
            raise ValueError("candidate differs from the frozen Linux reference")


if __name__ == "__main__":
    main()
