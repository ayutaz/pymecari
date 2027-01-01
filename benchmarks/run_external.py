"""Download opt-in benchmark inputs to a temporary directory and keep aggregates only."""

from __future__ import annotations

import argparse
import hashlib
import subprocess
import sys
import tempfile
from pathlib import Path
from urllib.request import urlopen

from eval_external import SOURCES

URLS = {
    "joyo": (
        "https://huggingface.co/datasets/sbintuitions/joyo-kanji-yomi-benchmark/resolve/"
        "2ae383bcdac88dacf89c9ab84f9990eec55fe5c9/common_kanji_source.jsonl"
    ),
    "parakeet": (
        "https://huggingface.co/datasets/Parakeet-Inc/joyo-kanji-yomi-benchmark-parakeet/"
        "resolve/7d2d6a1c6df53d109bfe7386e7ecfa4d2b406e75/data/common_kanji_source.jsonl"
    ),
    "jvs": (
        "https://raw.githubusercontent.com/CyberAgentAILab/jvs_nonpara_kana/"
        "3c7f1cd936f3b45f4bd78171d8df9feddadc3b33/jvs_nonpara_kana.csv"
    ),
}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument(
        "--engine",
        default="pymecari",
        choices=[
            "pymecari",
            "pyopenjtalk",
            "pyopenjtalk-plus",
            "haqumei",
            "yomogi",
            "unidic-lite",
            "sudachi",
        ],
    )
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        for name, url in URLS.items():
            if args.engine in {"yomogi", "sudachi"} and name != "parakeet":
                continue
            if (
                args.engine not in {"pymecari", "yomogi", "sudachi", "unidic-lite"}
                and name == "parakeet"
            ):
                continue
            with urlopen(url, timeout=90) as stream:
                data = stream.read(64 * 1024 * 1024)
            if hashlib.sha256(data).hexdigest() != SOURCES[name][0]:
                raise ValueError(f"{name}: unrecognized data")
            file = Path(tmp) / name
            file.write_bytes(data)
            subprocess.run(
                [
                    sys.executable,
                    str(Path(__file__).with_name("eval_external.py")),
                    name,
                    str(file),
                    str(args.out / f"{args.engine}-{name}.json"),
                    "--engine",
                    args.engine,
                ],
                check=True,
            )


if __name__ == "__main__":
    main()
