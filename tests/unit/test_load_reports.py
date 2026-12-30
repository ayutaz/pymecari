"""Independent long-running jobs must actually measure the same workload."""

from __future__ import annotations

import json

import pytest
from scripts.ci.check_load_reports import check


def test_load_reports_require_equal_corpora_and_outputs(tmp_path):
    for part in ("stream", "0x24", "4x6"):
        root = tmp_path / f"benchmark-phase12-{part}"
        root.mkdir()
        manifest = {"part": part, "rows": 500, "corpus_sha256": "a" * 64}
        (root / "phase12-manifest.json").write_text(json.dumps(manifest))
        if part == "stream":
            (root / "scale.json").write_text(json.dumps({"texts": 500}))
        else:
            run = {"layout": part, "records": 500, "sha256": "b" * 64, "fields": "pron,accent"}
            report = {"corpus_sha256": "a" * 64, "runs": [run]}
            (root / "preprocess-workers.json").write_text(json.dumps(report))

    check(tmp_path)
    root = tmp_path / "benchmark-phase12-4x6"
    path = root / "preprocess-workers.json"
    original = json.loads(path.read_bytes())
    for change in ({"records": 499}, {"layout": "0x24"}, {"sha256": "c" * 64}):
        changed = dict(original, runs=[{**original["runs"][0], **change}])
        path.write_text(json.dumps(changed))
        with pytest.raises(ValueError, match=r"worker report|digests differ"):
            check(tmp_path)

    path.write_text(json.dumps(original))
    other = {"part": "4x6", "rows": 500, "corpus_sha256": "c" * 64}
    (root / "phase12-manifest.json").write_text(json.dumps(other))
    path.write_text(json.dumps(dict(original, corpus_sha256="c" * 64)))
    with pytest.raises(ValueError, match="digests differ"):
        check(tmp_path)
