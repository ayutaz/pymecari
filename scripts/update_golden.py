#!/usr/bin/env python3
"""Regenerate (or check) the golden outputs in tests/data/golden/.

The golden files are the expected output of every sentence of
tests/data/test_sentences.tsv for each model; ``tests/integration/test_golden_outputs.py``
compares every platform with them. Generate them only from a build whose output matches
the official CLI (``scripts/compare_with_cli.py`` on Linux x86_64; Linux and macOS give
bit-identical output) and regenerate after moving the upstream SHA or the model release
(see tests/data/README.md).

Usage::

    python scripts/build_native.py
    PYMECARI_CACHE_DIR=.cache python scripts/update_golden.py          # write
    PYMECARI_CACHE_DIR=.cache python scripts/update_golden.py --check  # compare only

The pymecari package is imported from src/ (set PYMECARI_NATIVE_LIB to use another
native library). Models are not downloaded unless --allow-download is given.
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import os
import platform
import sys
from pathlib import Path
from types import ModuleType
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
ALL_MODELS = ("readings", "readings_pitch", "prons", "prons_pitch")


def _load(name: str, path: Path) -> ModuleType:
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    ap.add_argument("--models", nargs="+", choices=ALL_MODELS, default=list(ALL_MODELS))
    ap.add_argument("--check", action="store_true", help="compare only; exit 1 on difference")
    ap.add_argument("--allow-download", action="store_true", help="download missing models")
    args = ap.parse_args(argv)

    sys.path.insert(0, str(REPO_ROOT / "src"))
    if not args.allow_download:
        os.environ["PYMECARI_OFFLINE"] = "1"
    import pymecari
    from pymecari import _native, models

    golden = _load("golden_outputs", REPO_ROOT / "tests" / "integration" / "golden_outputs.py")
    compare = _load("compare_with_cli", REPO_ROOT / "scripts" / "compare_with_cli.py")

    # The canonical TSV loader (the one the CLI comparison uses).
    sentences = [(s.id, s.text) for s in compare.load_sentences(golden.SENTENCES_TSV)]
    build_info = _native.build_info()
    print(f"pymecari {pymecari.__version__} from {Path(pymecari.__file__).parent}")
    print(f"build_info: {json.dumps(build_info, ensure_ascii=False)}")
    print(f"{len(sentences)} sentences from {golden.SENTENCES_TSV}")

    meta: dict[str, Any] = {
        "format_version": golden.FORMAT_VERSION,
        "model_release": models.MODEL_RELEASE,
        "models": {},
        "generated_on": {
            "platform": f"{platform.system()} {platform.machine()}",
            "python": platform.python_version(),
            "build_info": build_info,
        },
    }
    if set(args.models) != set(ALL_MODELS) and golden.META_PATH.is_file():
        # Keep the entries of the models that are not regenerated.
        old = golden.load_meta()
        meta["models"] = {k: v for k, v in old["models"].items() if k not in args.models}

    differ = 0
    golden.GOLDEN_DIR.mkdir(parents=True, exist_ok=True)
    for name in args.models:
        spec = models.resolve_model(name)
        with pymecari.Analyzer(name, offline=not args.allow_download) as analyzer:
            records = [golden.make_record(analyzer, sid, text) for sid, text in sentences]
        meta["models"][name] = {"file": spec.filename, "sha256": spec.sha256}
        path = golden.golden_path(name)
        data = golden.dump_records(records).encode("utf-8")
        if args.check:
            same = path.is_file() and path.read_bytes() == data
            differ += not same
            print(f"{name}: {'same' if same else 'DIFFERENT'} ({path})")
        else:
            path.write_bytes(data)
            print(f"{name}: wrote {path} ({len(data):,} bytes, {len(records)} sentences)")

    if args.check:
        return 1 if differ else 0
    meta["models"] = dict(sorted(meta["models"].items(), key=lambda kv: ALL_MODELS.index(kv[0])))
    text = json.dumps(meta, ensure_ascii=False, indent=2) + "\n"
    golden.META_PATH.write_bytes(text.encode("utf-8"))
    print(f"wrote {golden.META_PATH}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
