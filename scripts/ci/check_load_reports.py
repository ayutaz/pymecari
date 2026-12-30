"""Compare results from the three independent Linux load jobs."""

from __future__ import annotations

import json
import sys
from pathlib import Path


def check(root: Path) -> None:
    inputs = set()
    outputs = set()
    for part in ("stream", "0x24", "4x6"):
        folder = root / f"benchmark-phase12-{part}"
        manifest = json.loads((folder / "phase12-manifest.json").read_bytes())
        rows = manifest["rows"]
        if manifest["part"] != part or rows <= 0:
            raise ValueError(f"unexpected workload in {part}")
        inputs.add((manifest["corpus_sha256"], rows))
        if part == "stream":
            if json.loads((folder / "scale.json").read_bytes())["texts"] != rows:
                raise ValueError("incomplete stream")
            continue
        report = json.loads((folder / "preprocess-workers.json").read_bytes())
        (run,) = report["runs"]
        if (
            report["corpus_sha256"] != manifest["corpus_sha256"]
            or run["layout"] != part
            or run["records"] != rows
            or run["fields"] != "pron,accent"
        ):
            raise ValueError(f"unexpected worker report in {part}")
        outputs.add(run["sha256"])
    if len(inputs) != 1 or len(outputs) != 1:
        raise ValueError("Phase 12 input or output digests differ")
    print("Matching inputs and worker outputs", inputs.pop(), outputs.pop())


if __name__ == "__main__":
    check(Path(sys.argv[1]))
