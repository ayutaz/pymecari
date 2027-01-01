"""Offline acceptance matrix for installed pymecari wheels.

The command deliberately runs the installed package through subprocesses.  It
therefore exercises the same spawn, native-library and optional-PyArrow loading
paths used by an installed wheel instead of importing the checkout.

Examples::

    python scripts/ci/check_worker_matrix.py --cache-dir .model-cache
    python scripts/ci/check_worker_matrix.py --quick --ipc-repetitions 8

The default run compares one single-process output with workers 1, 2, 4 and 8
for every generated input and output format.  It also interrupts a large JSONL
run, resumes it, and repeats Arrow IPC file to Arrow IPC file on Windows.
"""

from __future__ import annotations

import argparse
import csv
import gzip
import json
import lzma
import os
import platform
import re
import signal
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

INPUT_FORMATS = (
    "txt",
    "jsonl",
    "csv",
    "tsv",
    "parquet",
    "arrow",
    "arrows",
    "jsonl.gz",
    "jsonl.xz",
    "jsonl.zst",
)
OUTPUT_FORMATS = ("jsonl", "csv", "tsv", "parquet", "arrow")
COMPRESSED_INPUTS = ("jsonl.gz", "jsonl.xz", "jsonl.zst")
DEFAULT_WORKERS = (1, 2, 4, 8)


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cache-dir", type=Path, help="model cache used with PYMECARI_OFFLINE=1")
    parser.add_argument(
        "--jobs",
        type=int,
        choices=(1, 2),
        default=1,
        help="parallel input formats (each may start multiple worker processes)",
    )
    parser.add_argument("--model", default="prons", help="model name already present in the cache")
    parser.add_argument("--rows", type=int, default=81, help="generated rows for the normal matrix")
    parser.add_argument(
        "--recovery-rows",
        type=int,
        default=100_000,
        help="rows for interruption/resume (large enough to observe a checkpoint)",
    )
    parser.add_argument("--workers", default="1,2,4,8", help="comma-separated worker counts")
    parser.add_argument("--formats", default=",".join(INPUT_FORMATS))
    parser.add_argument("--outputs", default=",".join(OUTPUT_FORMATS))
    parser.add_argument("--ipc-repetitions", type=int, default=None)
    parser.add_argument("--quick", action="store_true", help="use a small matrix and skip recovery")
    parser.add_argument("--no-recovery", action="store_true")
    parser.add_argument(
        "--output-dir",
        type=Path,
        help="retain generated inputs and report in a new or empty directory",
    )
    parser.add_argument("--report", type=Path, help="JSON report path")
    return parser.parse_args(argv)


def _rows(count: int) -> list[dict[str, Any]]:
    texts = ["東京", "京都へ行く。", "今日の予定", "大阪駅", "東京都港区"]
    return [{"id": i, "text": texts[i % len(texts)]} for i in range(count)]


def _write_inputs(directory: Path, rows: list[dict[str, Any]], formats: set[str]) -> list[Path]:
    directory.mkdir(parents=True, exist_ok=True)
    paths: list[Path] = []
    plain_formats = formats - set(COMPRESSED_INPUTS)
    for fmt in sorted(plain_formats):
        path = directory / f"input.{fmt}"
        if fmt == "txt":
            path.write_text("".join(f"{r['text']}\n" for r in rows), encoding="utf-8")
        elif fmt == "jsonl":
            path.write_text(
                "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8"
            )
        elif fmt in {"csv", "tsv"}:
            with path.open("w", encoding="utf-8", newline="") as stream:
                writer = csv.DictWriter(
                    stream, fieldnames=["id", "text"], delimiter="," if fmt == "csv" else "\t"
                )
                writer.writeheader()
                writer.writerows(rows)
        elif fmt in {"parquet", "arrow", "arrows"}:
            import pyarrow as pa  # type: ignore[import-not-found]  # noqa: PLC0415
            import pyarrow.parquet as pq  # type: ignore[import-not-found]  # noqa: PLC0415

            table = pa.Table.from_pylist(rows).replace_schema_metadata(
                {b"source": b"pymecari-worker-matrix"}
            )
            if fmt == "parquet":
                pq.write_table(table, path, row_group_size=10)
            else:
                factory = pa.ipc.new_file if fmt == "arrow" else pa.ipc.new_stream
                with pa.OSFile(str(path), "wb") as sink, factory(sink, table.schema) as writer:
                    writer.write_table(table, max_chunksize=10)
        else:
            raise ValueError(f"unknown input format {fmt}")
        paths.append(path)

    jsonl = directory / "input.jsonl"
    raw = (
        jsonl.read_bytes()
        if jsonl.exists()
        else "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows).encode()
    )
    compressors: dict[str, Any] = {
        "jsonl.gz": gzip.compress,
        "jsonl.xz": lzma.compress,
    }
    try:
        import zstandard  # type: ignore[import-not-found]  # noqa: PLC0415

        compressors["jsonl.zst"] = zstandard.ZstdCompressor().compress
    except ImportError:
        if "jsonl.zst" in formats:
            raise RuntimeError("jsonl.zst requested but zstandard is not installed") from None
    for suffix, compress in compressors.items():
        if suffix not in formats:
            continue
        path = directory / f"input.{suffix}"
        path.write_bytes(compress(raw))
        paths.append(path)
    return paths


def _command(  # noqa: PLR0913
    source: Path,
    output: Path,
    model: str,
    workers: int | None,
    output_format: str,
    *,
    fields: str = "pron",
    extra: list[str] | None = None,
) -> list[str]:
    command = [
        sys.executable,
        "-X",
        "faulthandler",
        "-m",
        "pymecari",
        "preprocess",
        str(source),
        "-o",
        str(output),
        "--output-format",
        output_format,
        "--fields",
        fields,
        "--model",
        model,
        "--offline",
        "-t",
        "1",
    ]
    if workers is not None:
        command.extend(("--workers", str(workers)))
    command.extend(extra or [])
    return command


def _run(
    command: list[str], env: dict[str, str], timeout: int = 180
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        command,
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
        check=False,
    )


def _safe_text(value: str) -> str:
    """Keep reports useful without leaking runner-specific paths or raw logs."""
    value = re.sub(r"[A-Za-z]:\\[^\r\n\"']+", "<path>", value)
    value = re.sub(r"(?<![A-Za-z0-9_])/[^\s\r\n\"']+", "<path>", value)
    return value.strip()[-400:]


def _record_failure(
    failures: list[dict[str, Any]], label: str, result: subprocess.CompletedProcess[str] | Exception
) -> None:
    if isinstance(result, Exception):
        failures.append(
            {"case": label, "error": f"{type(result).__name__}: {_safe_text(str(result))}"}
        )
    else:
        failures.append(
            {
                "case": label,
                "returncode": result.returncode,
                "error": _safe_text(result.stderr),
            }
        )


def _matrix(
    args: argparse.Namespace, root: Path, env: dict[str, str], failures: list[dict[str, Any]]
) -> int:
    formats = {x.strip() for x in args.formats.split(",") if x.strip()}
    outputs = {x.strip() for x in args.outputs.split(",") if x.strip()}
    workers = tuple(int(x) for x in args.workers.split(",") if x.strip())
    inputs = _write_inputs(root / "inputs", _rows(args.rows), formats)

    def compare(source: Path) -> tuple[int, list[dict[str, Any]]]:
        # A single task owns every baseline and output for this source.
        errors: list[dict[str, Any]] = []
        cases = 0
        for output_format in sorted(outputs):
            baseline = root / "baseline" / f"{source.name}.{output_format}"
            baseline.parent.mkdir(parents=True, exist_ok=True)
            label = f"{source.name}->single->{output_format}"
            try:
                result = _run(_command(source, baseline, args.model, None, output_format), env)
            except Exception as exc:
                _record_failure(errors, label, exc)
                continue
            cases += 1
            if result.returncode != 0 or not baseline.is_file():
                _record_failure(errors, label, result)
                continue
            expected = baseline.read_bytes()
            for worker in workers:
                output = root / "matrix" / f"{source.name}.{worker}.{output_format}"
                label = f"{source.name}->{worker}->{output_format}"
                try:
                    result = _run(_command(source, output, args.model, worker, output_format), env)
                except Exception as exc:
                    _record_failure(errors, label, exc)
                    continue
                cases += 1
                if result.returncode != 0 or not output.is_file():
                    _record_failure(errors, label, result)
                elif output.read_bytes() != expected:
                    errors.append(
                        {"case": label, "error": "output differs from single-process baseline"}
                    )
        return cases, errors

    cases = 0
    # map preserves input order even when a later subprocess finishes first.
    with ThreadPoolExecutor(max_workers=args.jobs) as pool:
        for count, errors in pool.map(compare, inputs):
            failures.extend(errors)
            cases += count
    return cases


def _recovery(  # noqa: PLR0911
    args: argparse.Namespace,
    root: Path,
    env: dict[str, str],
    failures: list[dict[str, Any]],
) -> str:
    if args.no_recovery or args.quick:
        return "skipped"
    source = root / "recovery-input.jsonl"
    source.write_text(
        "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in _rows(args.recovery_rows)),
        encoding="utf-8",
    )
    baseline = root / "recovery-single.jsonl"
    result = _run(
        _command(
            source,
            baseline,
            args.model,
            None,
            "jsonl",
            extra=["--batch-size", "32", "--checkpoint-every", "25"],
        ),
        env,
        timeout=300,
    )
    if result.returncode != 0:
        _record_failure(failures, "recovery-baseline", result)
        return "failed"
    output = root / "recovery-workers.jsonl"
    command = _command(
        source,
        output,
        args.model,
        2,
        "jsonl",
        extra=["--batch-size", "32", "--checkpoint-every", "25"],
    )
    try:
        process = subprocess.Popen(
            command,
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
            start_new_session=(os.name != "nt"),
        )
        parts = output.with_name(output.name + ".parts")
        observed = False
        deadline = time.monotonic() + 90
        while process.poll() is None and time.monotonic() < deadline:
            if any(parts.glob("*.ckpt.json")):
                observed = True
                break
            time.sleep(0.1)
        if process.poll() is not None:
            failures.append(
                {
                    "case": "recovery-interrupt",
                    "error": "run finished before checkpoint interruption",
                }
            )
            return "failed"
        if os.name == "nt":
            # TerminateProcess only targets the parent.  Kill this process tree
            # first, using an absolute system path because CI PATH may contain
            # only the virtual environment's Scripts directory.
            taskkill = (
                Path(os.environ.get("SYSTEMROOT", r"C:\Windows")) / "System32" / "taskkill.exe"
            )
            subprocess.run(
                [str(taskkill), "/PID", str(process.pid), "/T", "/F"],
                capture_output=True,
                check=False,
            )
            if process.poll() is None:
                process.terminate()
        else:
            os.killpg(os.getpgid(process.pid), signal.SIGTERM)
        process.communicate(timeout=120)
        if not observed or process.returncode == 0 or not any(parts.glob("*.ckpt.json")):
            failures.append({"case": "recovery-interrupt", "error": "no interrupted checkpoint"})
            return "failed"
        if output.exists():
            failures.append(
                {
                    "case": "recovery-interrupt",
                    "error": "interrupted run produced a final output",
                }
            )
            return "failed"
        result = _run(
            _command(
                source,
                output,
                args.model,
                4,
                "jsonl",
                extra=["--resume", "--batch-size", "32", "--checkpoint-every", "25"],
            ),
            env,
            timeout=300,
        )
        if (
            result.returncode != 0
            or not output.is_file()
            or output.read_bytes() != baseline.read_bytes()
        ):
            _record_failure(failures, "recovery-resume", result)
            return "failed"
        return "passed"
    except Exception as exc:
        _record_failure(failures, "recovery-interrupt", exc)
        return "failed"


IPC_WORKERS = (1, 2, 4, 8)


def _ipc_repetitions(
    args: argparse.Namespace, root: Path, env: dict[str, str], failures: list[dict[str, Any]]
) -> tuple[int, str]:
    repetitions = args.ipc_repetitions
    if repetitions is None:
        repetitions = 10 if platform.system() == "Windows" else 1
    if repetitions <= 0:
        return 0, "skipped"
    source = root / "ipc-repeat" / "input.arrow"
    _write_inputs(source.parent, _rows(max(args.rows, 801)), {"arrow"})
    baseline = root / "ipc-repeat" / "baseline.arrow"

    def ipc_command(output: Path, count: int | None) -> list[str]:
        return _command(
            source,
            output,
            args.model,
            count,
            "arrow",
            fields="pron,accent,tokens",
            extra=["--row-group-size", "71"],
        )

    result = _run(ipc_command(baseline, None), env)
    if result.returncode != 0:
        _record_failure(failures, "ipc-baseline", result)
        return repetitions, "failed"
    expected = baseline.read_bytes()
    for trial in range(1, repetitions + 1):
        output = root / "ipc-repeat" / f"trial-{trial}.arrow"
        try:
            result = _run(
                ipc_command(output, IPC_WORKERS[(trial - 1) % len(IPC_WORKERS)]), env, timeout=300
            )
        except Exception as exc:
            _record_failure(failures, f"ipc-arrow-arrow-{trial}", exc)
            continue
        if result.returncode != 0 or not output.is_file() or output.read_bytes() != expected:
            _record_failure(failures, f"ipc-arrow-arrow-{trial}", result)
    return repetitions, "failed" if any(
        item["case"].startswith("ipc-") for item in failures
    ) else "passed"


def _selection(args: argparse.Namespace) -> tuple[set[str], set[str], tuple[int, ...]]:
    formats = {x.strip() for x in args.formats.split(",") if x.strip()}
    outputs = {x.strip() for x in args.outputs.split(",") if x.strip()}
    workers = tuple(int(x) for x in args.workers.split(",") if x.strip())
    invalid_formats = formats - set(INPUT_FORMATS)
    invalid_outputs = outputs - set(OUTPUT_FORMATS)
    if not formats or not outputs or not workers:
        raise SystemExit("--formats, --outputs and --workers must not be empty")
    if invalid_formats:
        raise SystemExit(f"unsupported input format(s): {sorted(invalid_formats)}")
    if invalid_outputs:
        raise SystemExit(f"unsupported output format(s): {sorted(invalid_outputs)}")
    if len(set(workers)) != len(workers):
        raise SystemExit("duplicate worker counts")
    if any(worker <= 0 for worker in workers):
        raise SystemExit("--workers values must be positive")
    if args.ipc_repetitions is not None and args.ipc_repetitions < 0:
        raise SystemExit("--ipc-repetitions cannot be negative")
    if args.quick:
        args.rows = min(args.rows, 17)
        args.recovery_rows = min(args.recovery_rows, 100)
    if args.rows <= 0 or args.recovery_rows <= 0:
        raise SystemExit("--rows and --recovery-rows must be positive")
    return formats, outputs, workers


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    formats, outputs, workers = _selection(args)
    failures: list[dict[str, Any]] = []
    temporary = args.output_dir is None
    context = tempfile.TemporaryDirectory(prefix="pymecari-worker-matrix-") if temporary else None
    root = Path(context.name) if context is not None else args.output_dir.resolve()
    root.mkdir(parents=True, exist_ok=True)
    if not temporary and any(root.iterdir()):
        raise SystemExit("--output-dir must be empty")
    env = os.environ.copy()
    env["PYMECARI_OFFLINE"] = "1"
    if args.cache_dir:
        env["PYMECARI_CACHE_DIR"] = str(args.cache_dir.resolve())
    started = time.monotonic()
    phase_durations: dict[str, float] = {}

    def run_phase(name: str, callback: Any) -> Any:
        phase_started = time.monotonic()
        try:
            return callback()
        finally:
            elapsed = round(time.monotonic() - phase_started, 3)
            phase_durations[name] = elapsed
            # Keep the timing visible in the CI log as well as in the JSON
            # report.  This makes a slow worker matrix diagnosable without
            # rerunning the full wheel job under a profiler.
            print(f"worker-matrix phase={name} duration_seconds={elapsed:.3f}", flush=True)

    try:
        cases = run_phase("matrix", lambda: _matrix(args, root, env, failures))
        if cases != len(formats) * len(outputs) * (1 + len(workers)):
            failures.append({"case": "matrix", "error": "incomplete comparison set"})
        matrix_ok = not failures
        recovery_status = run_phase(
            "recovery", lambda: _recovery(args, root, env, failures)
        )
        ipc_repetitions, ipc_status = run_phase(
            "ipc", lambda: _ipc_repetitions(args, root, env, failures)
        )
        report = {
            "platform": platform.platform(),
            "python": platform.python_version(),
            "pymecari_model": args.model,
            "rows": args.rows,
            "inputs": sorted(formats),
            "outputs": sorted(outputs),
            "workers": workers,
            "recovery_rows": args.recovery_rows if recovery_status != "skipped" else 0,
            "matrix_cases": cases,
            "jobs": args.jobs,
            "ipc_repetitions": ipc_repetitions,
            "ipc_rows": max(args.rows, 801) if ipc_repetitions else 0,
            "ipc_workers": [IPC_WORKERS[i % len(IPC_WORKERS)] for i in range(ipc_repetitions)],
            "debug_allocator": env.get("PYTHONMALLOC") == "debug",
            "checks": {
                "matrix": "passed" if matrix_ok else "failed",
                "recovery": recovery_status,
                "ipc_arrow_arrow": ipc_status,
            },
            "duration_seconds": round(time.monotonic() - started, 3),
            "phase_durations_seconds": phase_durations,
            "failures": failures,
        }
        destination = args.report or (root / "worker-matrix.json")
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_text(
            json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 1 if failures else 0
    finally:
        if context is not None:
            context.cleanup()


if __name__ == "__main__":
    raise SystemExit(main())
