"""Compare convenience reading/pronunciation calls across the v0.4 wheel and source.

Both subprocesses intentionally use the same v0.4 native DLL and models-20261217
files. The source subprocess injects explicit model-path Analyzers into its
private shared registry so a newer source model pin cannot change this baseline.
Only hashes and timings are written to the report; fixture text is never included.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import subprocess
import time
from pathlib import Path
from typing import Any

_WORKER = r"""
import hashlib, json, os, platform, sys, time
from pathlib import Path

mode, corpus_path, readings_path, prons_path = sys.argv[1:5]

def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()

texts = []
for line in Path(corpus_path).read_text(encoding="utf-8").splitlines():
    if not line or line.startswith("#") or line.startswith("id\t"):
        continue
    fields = line.split("\t")
    if len(fields) >= 3 and "\\" not in fields[2]:
        texts.append(fields[2])
if len(texts) != 345:
    raise RuntimeError(f"expected 345 public fixture sentences, got {len(texts)}")

import pymecari

if mode == "source":
    # Explicit old model paths and the old native DLL isolate this comparison
    # from the newer model pin in the source tree.
    from pymecari import analyzer as analyzer_module
    readings_analyzer = pymecari.Analyzer("readings", model_path=readings_path, offline=True)
    prons_analyzer = pymecari.Analyzer("prons", model_path=prons_path, offline=True)
    analyzer_module._shared["readings"] = readings_analyzer
    analyzer_module._shared["prons"] = prons_analyzer

reading_fn = pymecari.reading
pronunciation_fn = pymecari.pronunciation
for text in texts[:8]:
    reading_fn(text)
    pronunciation_fn(text)

def digest(values):
    payload = json.dumps(values, ensure_ascii=False, separators=(",", ":")).encode()
    return hashlib.sha256(payload).hexdigest()

rounds = []
for round_index in range(3):
    order = ("reading", "pronunciation") if round_index % 2 == 0 else ("pronunciation", "reading")
    row = {"round": round_index + 1, "order": list(order)}
    for name in order:
        fn = reading_fn if name == "reading" else pronunciation_fn
        started = time.perf_counter()
        values = [fn(text) for text in texts]
        elapsed = time.perf_counter() - started
        row[name] = {
            "elapsed_s": elapsed,
            "texts": len(values),
            "texts_per_s": len(values) / elapsed,
            "sequence_sha256": digest(values),
        }
    rounds.append(row)

package_dir = Path(pymecari.__file__).resolve().parent
native_candidates = []
if os.environ.get("PYMECARI_NATIVE_LIB"):
    native_candidates.append(Path(os.environ["PYMECARI_NATIVE_LIB"]))
native_candidates.extend(package_dir.joinpath("_lib").glob("mecari_capi.*"))
native_path = next((p for p in native_candidates if p.is_file()), None)
if native_path is None:
    raise RuntimeError("native library path was not found")

output = {
    "mode": mode,
    "version": getattr(pymecari, "__version__", None),
    "package_origin": "source" if mode == "source" else "pypi-wheel",
    "python": platform.python_version(),
    "python_implementation": platform.python_implementation(),
    "gil_enabled": getattr(sys, "_is_gil_enabled", lambda: None)(),
    "os": platform.system(),
    "machine": platform.machine(),
    "native_filename": native_path.name,
    "native_sha256": sha256(native_path),
    "runtime": {
        "offline": os.environ.get("PYMECARI_OFFLINE") == "1",
        "native_override": bool(os.environ.get("PYMECARI_NATIVE_LIB")),
        "explicit_model_paths": mode == "source",
        "threads": 1,
    },
    "models": {
        "readings": {
            "release": Path(readings_path).parent.name,
            "sha256": sha256(Path(readings_path)),
        },
        "prons": {
            "release": Path(prons_path).parent.name,
            "sha256": sha256(Path(prons_path)),
        },
    },
    "workload": {"fixture": "tests/data/test_sentences.tsv", "texts": len(texts), "threads": 1},
    "rounds": rounds,
}
print(json.dumps(output, ensure_ascii=False, sort_keys=True))
"""


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def find_native(old_python: Path) -> Path:
    candidates = [
        old_python.parent.parent
        / "Lib"
        / "site-packages"
        / "pymecari"
        / "_lib"
        / "mecari_capi.dll",
        old_python.parent.parent
        / "lib"
        / "python3.14"
        / "site-packages"
        / "pymecari"
        / "_lib"
        / "libmecari_capi.so",
    ]
    for candidate in candidates:
        if candidate.is_file():
            return candidate.resolve()
    raise FileNotFoundError("could not find the v0.4.0 installed native library")


def run_worker(  # noqa: PLR0913
    python: Path,
    mode: str,
    corpus: Path,
    readings: Path,
    prons: Path,
    *,
    env: dict[str, str],
) -> dict[str, Any]:
    # The worker inputs are intentionally kept separate to make the old assets
    # explicit at the call site.
    completed = subprocess.run(
        [str(python), "-c", _WORKER, mode, str(corpus), str(readings), str(prons)],
        check=False,
        capture_output=True,
        text=True,
        encoding="utf-8",
        env=env,
    )
    if completed.returncode != 0:
        raise RuntimeError(
            f"{mode} worker failed with exit {completed.returncode}: {completed.stderr[-4000:]}"
        )
    try:
        return json.loads(completed.stdout)
    except json.JSONDecodeError as exc:
        raise RuntimeError(
            f"{mode} worker did not return JSON: {completed.stdout[-4000:]}"
        ) from exc


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--old-python", type=Path, default=Path(".cache/release-v040-smoke/Scripts/python.exe")
    )
    parser.add_argument("--model-cache", type=Path, default=Path(".cache/model-cache"))
    parser.add_argument(
        "--out", type=Path, default=Path("docs/benchmarks/v0.5.0/convenience-baseline.json")
    )
    args = parser.parse_args()

    repo = Path(__file__).resolve().parents[1]
    old_python = (
        (repo / args.old_python).resolve()
        if not args.old_python.is_absolute()
        else args.old_python.resolve()
    )
    cache = (
        (repo / args.model_cache).resolve()
        if not args.model_cache.is_absolute()
        else args.model_cache.resolve()
    )
    corpus = repo / "tests" / "data" / "test_sentences.tsv"
    old_native = find_native(old_python)
    model_root = cache / "models" / "models-20261217"
    readings = model_root / "mecari_readings.bin.xz"
    prons = model_root / "mecari_prons.bin.xz"
    for path in (old_python, corpus, old_native, readings, prons):
        if not path.is_file():
            raise FileNotFoundError(path)

    base_env = dict(os.environ)
    base_env.pop("PYTHONPATH", None)
    base_env.pop("PYMECARI_NATIVE_LIB", None)
    base_env["PYMECARI_CACHE_DIR"] = str(cache)
    base_env["PYMECARI_OFFLINE"] = "1"
    base_env["PYTHONNOUSERSITE"] = "1"
    old_result = run_worker(old_python, "wheel", corpus, readings, prons, env=base_env)

    source_env = dict(base_env)
    source_env["PYTHONPATH"] = str(repo / "src")
    source_env["PYMECARI_NATIVE_LIB"] = str(old_native)
    source_env["PYMECARI_CACHE_DIR"] = str(repo / ".cache" / "v050" / "convenience-source-cache")
    # Reuse the wheel's interpreter for the source import so timing differences
    # are not mixed with a Python-version difference.
    source_result = run_worker(old_python, "source", corpus, readings, prons, env=source_env)

    for name in ("readings", "prons"):
        if old_result["models"][name] != source_result["models"][name]:
            raise RuntimeError(f"{name} model identity differs between workers")
    if old_result["native_sha256"] != source_result["native_sha256"]:
        raise RuntimeError("native library identity differs between workers")

    comparisons = []
    for api in ("reading", "pronunciation"):
        old_hashes = [row[api]["sequence_sha256"] for row in old_result["rounds"]]
        source_hashes = [row[api]["sequence_sha256"] for row in source_result["rounds"]]
        if len(set(old_hashes + source_hashes)) != 1:
            raise RuntimeError(f"{api} output sequence differs between wheel and source")
        comparisons.append(
            {"api": api, "texts": 345, "sequence_sha256": old_hashes[0], "equal_all_rounds": True}
        )

    report = {
        "schema": "pymecari-convenience-baseline-v1",
        "measured_at_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "fixture": "tests/data/test_sentences.tsv",
        "purpose": "v0.4 wheel versus source convenience API using identical old native/models",
        "assets": {
            "native_filename": old_native.name,
            "native_sha256": sha256(old_native),
            "models": {
                "readings": {"release": model_root.name, "sha256": sha256(readings)},
                "prons": {"release": model_root.name, "sha256": sha256(prons)},
            },
        },
        "runtime": {
            "offline": True,
            "native_override": True,
            "source_model_paths": "models-20261217/*.bin.xz",
            "source_import": "repository src",
            "threads": 1,
        },
        "workers": {"wheel": old_result, "source": source_result},
        "comparisons": comparisons,
        "limitations": [
            "345 fixed public test fixtures on one machine",
            "one thread; timings exclude process start and model loading",
            "same old assets are used to isolate the convenience dispatch change",
            "not a v0.5 performance or large-dataset claim",
        ],
    }
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"out": str(args.out), "comparisons": comparisons}, ensure_ascii=False))


if __name__ == "__main__":
    main()
