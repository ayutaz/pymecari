"""Stage a private, local training kit from a trusted pymecari Bazel workspace."""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TOOLS = ("mecari_train_main", "tools/quantize_model_main")
ICU = Path("_main/mecari/bazel/icudt78l.dat")


def prepare(workspace: Path, output: Path) -> None:
    upstream = (ROOT / "native/UPSTREAM_COMMIT").read_text().strip()
    if (workspace / "pymecari_native/UPSTREAM_COMMIT").read_text().strip() != upstream:
        raise ValueError("Bazel workspace has a different Mecari pin")
    source = workspace / "bazel-bin/mecari"
    data = source / "mecari_train_main.runfiles" / ICU
    if not data.is_file() or not all((source / key).is_file() for key in TOOLS):
        raise ValueError("build the training and quantization targets first")
    output.mkdir(mode=0o700)
    inputs = {}
    for key in TOOLS:
        binary = output / "bin" / Path(key).name
        binary.parent.mkdir(exist_ok=True)
        shutil.copy2(source / key, binary)
        inputs[key] = {"sha256": hashlib.sha256(binary.read_bytes()).hexdigest()}
    icu = output / "runfiles" / ICU
    icu.parent.mkdir(parents=True)
    shutil.copy2(data, icu)
    shutil.copytree(ROOT / "licenses", output / "licenses")
    shutil.copy2(workspace / "LICENSE", output / "licenses/mecari-LICENSE")
    for f in ("LICENSE", "THIRD_PARTY_NOTICES.md"):
        shutil.copy2(ROOT / f, output / f)
    report = {"upstream": upstream, "purpose": "local build", "inputs": inputs}
    (output / "tools.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workspace", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    prepare(args.workspace, args.output)


if __name__ == "__main__":
    main()
