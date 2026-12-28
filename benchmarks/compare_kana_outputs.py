"""Compare rendered kana only for the normal sentences of the repository fixture."""

import hashlib
import json
import platform
import subprocess
import sys
import tempfile
import unicodedata
from pathlib import Path

import pymecari


def strip_punctuation(text):
    return "".join(
        c for c in text if not c.isspace() and not unicodedata.category(c).startswith("P")
    )


def main():
    other = Path(sys.argv[1])
    source = Path(__file__).resolve().parents[1] / "tests/data/test_sentences.tsv"
    rows = [
        line.split("\t", 2)
        for line in source.read_text(encoding="utf-8").split("\n")
        if line.startswith("normal-")
    ]
    if not rows or any("\\" in text for _, _, text in rows):
        raise ValueError("expected literal normal sentences")
    texts = [row[2] for row in rows]
    probe = """import json, sys, pyopenjtalk, platform
from importlib.metadata import version
from pathlib import Path
Path(sys.argv[1]).write_text(json.dumps([platform.python_version(), version("pyopenjtalk-plus"),
                  [pyopenjtalk.g2p(t, kana=True) for t in json.load(sys.stdin)]]))
"""
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "kana.json"
        subprocess.run(
            [str(other), "-I", "-c", probe, str(path)],
            input=json.dumps(texts).encode(),
            capture_output=True,
            check=True,
            timeout=120,
        )
        python, version, reference = json.loads(path.read_bytes())
    with pymecari.Analyzer("prons", offline=True) as analyzer:
        outputs = ["".join(analyzer.g2p(text, kana=True)) for text in texts]
        model = analyzer.model_info.sha256
    report = {
        "input_sha256": hashlib.sha256(json.dumps(texts).encode()).hexdigest(),
        "python": platform.python_version(),
        "other_python": python,
        "pymecari": pymecari.__version__,
        "model": model,
        "pyopenjtalk-plus": version,
        "count": len(rows),
    }
    for key, transform in [("literal", str), ("without_punctuation", strip_punctuation)]:
        mismatches = [
            row[0]
            for row, a, b in zip(rows, outputs, reference, strict=True)
            if transform(a) != transform(b)
        ]
        report[key] = {"equal": len(rows) - len(mismatches), "differences": mismatches}
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
