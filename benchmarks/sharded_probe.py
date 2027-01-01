"""Reproducible, bounded end-to-end probe for ``preprocess --workers``.

The probe generates unique JSONL records, runs the public CLI, and checks the
merged output's record count, ID order, and byte digest.  It intentionally does
not choose a large default: use ``--rows 10000000`` or ``--rows 100000000``
explicitly on a provisioned machine.  ``--dry-run`` prints the exact command
without generating input or invoking inference.

Examples::

    python benchmarks/sharded_probe.py --rows 256 --workdir .cache/probe \
        --python .venv/Scripts/python.exe
    python benchmarks/sharded_probe.py --rows 10000000 --workdir /scratch/pymecari \
        --workers 8 --shards 32 --dry-run
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import time
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
CHECKER = ROOT / "scripts" / "verify_shard_manifest.py"


def _record(index: int) -> bytes:
    # The index is part of both the identifier and text.  This makes accidental
    # duplicate, reordered, or stale output visible even when the model returns
    # the same pronunciation for neighbouring rows.
    value = {
        "id": f"probe-{index:012d}",
        "text": f"検証用の一意な文 {index:012d} です。東京の天気を記録します。",
    }
    return (json.dumps(value, ensure_ascii=False, separators=(",", ":")) + "\n").encode(
        "utf-8"
    )


def _generate(path: Path, rows: int) -> str:
    digest = hashlib.sha256()
    with path.open("wb") as stream:
        for index in range(rows):
            data = _record(index)
            stream.write(data)
            digest.update(data)
    return digest.hexdigest()


def _interrupt(process: subprocess.Popen[str]) -> None:
    if os.name == "nt":
        # CREATE_NEW_PROCESS_GROUP lets CTRL_BREAK reach the CLI without
        # killing this probe.  Some CI runners disallow it; terminate remains a
        # safe fallback and the manifest is deliberately resumable.
        try:
            process.send_signal(signal.CTRL_BREAK_EVENT)
            return
        except (AttributeError, OSError):
            pass
    try:
        process.send_signal(signal.SIGINT)
    except OSError:
        process.terminate()


def _run(
    command: list[str], interrupt_seconds: float | None, *, wait_for_manifest: Path | None = None
) -> int:
    if interrupt_seconds is None:
        return subprocess.run(command, check=False).returncode
    creationflags = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0) if os.name == "nt" else 0
    process = subprocess.Popen(command, creationflags=creationflags, text=True)
    # Startup (model loading) can be much longer than the actual first shard.
    # Wait for the durable manifest before interrupting so this mode really
    # exercises resume rather than merely killing a process before it starts.
    if wait_for_manifest is not None:
        deadline = time.monotonic() + 30.0
        while not wait_for_manifest.exists() and process.poll() is None:
            if time.monotonic() >= deadline:
                break
            time.sleep(0.05)
    time.sleep(max(0.0, interrupt_seconds))
    if process.poll() is None:
        _interrupt(process)
    return process.wait()


def _verify_output(path: Path, rows: int) -> str:
    digest = hashlib.sha256()
    seen = 0
    with path.open("rb") as stream:
        for raw in stream:
            digest.update(raw)
            try:
                item = json.loads(raw)
            except (UnicodeDecodeError, json.JSONDecodeError) as exc:
                raise RuntimeError(f"output line {seen} is not JSON: {exc}") from exc
            expected = f"probe-{seen:012d}"
            if item.get("id") != expected:
                raise RuntimeError(
                    f"output ID mismatch at row {seen}: {item.get('id')!r}, expected {expected!r}"
                )
            seen += 1
    if seen != rows:
        raise RuntimeError(f"output has {seen} rows, expected {rows}")
    return digest.hexdigest()


def _manifest_check(
    python: str, manifest: Path, input_path: Path, *, check_hash: bool
) -> dict[str, Any]:
    command = [python, str(CHECKER), str(manifest), "--input", str(input_path), "--json"]
    if check_hash:
        command.append("--hash")
    completed = subprocess.run(command, capture_output=True, text=True, check=False)
    try:
        report = json.loads(completed.stdout)
    except json.JSONDecodeError as exc:
        raise RuntimeError(f"manifest checker produced no JSON: {completed.stderr}") from exc
    if completed.returncode != 0 or not report.get("valid"):
        raise RuntimeError(f"manifest is invalid: {report}")
    return report


def _exercise_corruption(
    python: str, manifest: Path, input_path: Path, output_path: Path
) -> dict[str, Any]:
    """Flip one byte without changing size and require the checker to reject it."""
    parts = output_path.with_name(output_path.name + ".parts")
    candidates = sorted(parts.glob("part-*.jsonl"))
    if not candidates:
        raise RuntimeError("cannot exercise corruption: no text shard part exists")
    part = candidates[0]
    original = part.read_bytes()
    if not original:
        raise RuntimeError("cannot exercise corruption: selected part is empty")
    mutated = bytes((original[0] ^ 1,)) + original[1:]
    part.write_bytes(mutated)
    try:
        command = [python, str(CHECKER), str(manifest), "--input", str(input_path), "--hash"]
        completed = subprocess.run(command, capture_output=True, text=True, check=False)
        rejected = completed.returncode != 0 and "SHA-256" in (completed.stdout + completed.stderr)
        if not rejected:
            raise RuntimeError(
                "the checker accepted a same-size corrupted part; "
                f"stdout={completed.stdout!r} stderr={completed.stderr!r}"
            )
        return {"part": str(part), "same_size": len(mutated) == len(original), "rejected": True}
    finally:
        part.write_bytes(original)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rows", type=int, default=256)
    parser.add_argument("--workdir", type=Path, required=True)
    parser.add_argument("--python", default=sys.executable, dest="python_exe")
    parser.add_argument("--workers", type=int, default=2)
    parser.add_argument("--shards", type=int, default=None)
    parser.add_argument("--interrupt-seconds", type=float, default=None)
    parser.add_argument(
        "--exercise-corruption",
        action="store_true",
        help="flip and restore one shard byte; requires output_sha256 in the manifest",
    )
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)
    if not 1 <= args.rows <= 100_000_000:
        parser.error("--rows must be between 1 and 100000000")
    if args.workers < 1 or (args.shards is not None and args.shards < 1):
        parser.error("--workers and --shards must be positive")

    workdir = args.workdir.resolve()
    input_path = workdir / "probe-input.jsonl"
    output_path = workdir / "probe-output.jsonl"
    manifest = output_path.with_name(output_path.name + ".parts") / "manifest.json"
    command = [
        args.python_exe,
        "-m",
        "pymecari",
        "preprocess",
        str(input_path),
        "--output",
        str(output_path),
        "--fields",
        "pron",
        "--workers",
        str(args.workers),
        "--keep-checkpoint",
        "--overwrite",
    ]
    if args.shards is not None:
        command.extend(("--shards", str(args.shards)))
    if args.dry_run:
        print(" ".join(json.dumps(part) for part in command))
        return 0

    workdir.mkdir(parents=True, exist_ok=True)
    input_sha = _generate(input_path, args.rows)
    started = time.monotonic()
    first_rc = _run(command, args.interrupt_seconds, wait_for_manifest=manifest)
    interrupted = args.interrupt_seconds is not None
    interrupted_manifest: dict[str, Any] | None = None
    # An interrupted probe is expected to be non-zero or to leave a resumable
    # manifest.  Always exercise the explicit resume path after interruption.
    if interrupted:
        if manifest.exists():
            interrupted_manifest = json.loads(manifest.read_text(encoding="utf-8"))
        if interrupted_manifest is None:
            raise RuntimeError("the interrupt happened before a resumable manifest was created")
        resume_command = [part for part in command if part not in ("--overwrite",)]
        resume_command.append("--resume")
        resume_rc = _run(resume_command, None)
        if resume_rc != 0:
            raise RuntimeError(f"resume failed with status {resume_rc} (initial {first_rc})")
    elif first_rc != 0:
        raise RuntimeError(f"preprocess failed with status {first_rc}")
    report = _manifest_check(args.python_exe, manifest, input_path, check_hash=True)
    output_sha = _verify_output(output_path, args.rows)
    corruption = (
        _exercise_corruption(args.python_exe, manifest, input_path, output_path)
        if args.exercise_corruption
        else None
    )
    result = {
        "rows": args.rows,
        "workers": args.workers,
        "shards": args.shards or args.workers,
        "input_sha256": input_sha,
        "output_sha256": output_sha,
        "manifest": report,
        "interrupted": interrupted,
        "initial_returncode": first_rc,
        "interrupted_manifest": (
            {
                "state": interrupted_manifest.get("state"),
                "done": sum(
                    shard.get("status") == "done"
                    for shard in interrupted_manifest.get("shards", [])
                    if isinstance(shard, dict)
                ),
            }
            if interrupted_manifest is not None
            else None
        ),
        "elapsed_seconds": round(time.monotonic() - started, 3),
        "corruption_check": corruption,
    }
    report_path = workdir / "probe-report.json"
    report_path.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
