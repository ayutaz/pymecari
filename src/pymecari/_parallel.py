"""``pymecari preprocess --workers N``: one input file, several worker processes, one output.

pymecari is an unofficial, community-maintained binding for Google Mecari.

The input is split into contiguous shards of records (text byte ranges, or
columnar row ranges at row-group / record-batch boundaries). Each shard runs the normal
single-process ``preprocess`` code (:func:`pymecari.cli._cmd_preprocess`) on that
range, into staged output with its own checkpoint (format 2, with the shard's
range in its settings). ``<output>.parts/manifest.json`` records the shards; when
every shard is complete text parts are concatenated; columnar streams pass through
the same Arrow writer as a single-process run, with identical output bytes.

Layout of ``<output>.parts/``::

    manifest.json                 shards (byte ranges), status and counts; atomic writes
    lock                          held by the parent process while it runs
    part-00003.jsonl              output of shard 3 (the CSV/TSV header only in shard 0)
    part-00003.jsonl.ckpt.json    its checkpoint (cli.CHECKPOINT_VERSION)
    part-00003.jsonl.lock         held by the worker processing shard 3

Workers are started with the ``spawn`` method (the same on Linux, macOS and
Windows) and load the model through the memory-mapped ``.bin``, so the model's
pages are shared between them.
"""

from __future__ import annotations

import _thread
import argparse
import contextlib
import copy
import csv
import hashlib
import importlib
import io
import itertools
import json
import multiprocessing
import os
import re
import shutil
import signal
import sqlite3
import sys
import threading
import time
import traceback
import uuid
from collections import deque
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from multiprocessing.connection import Connection
from multiprocessing.connection import wait as _wait_ready
from pathlib import Path
from typing import IO, Any, Protocol, TypeGuard

from . import _arrow_io, _cpu, cli, models
from .analyzer import usable_cpu_count
from .errors import PymecariError

__all__ = ["PARTS_VERSION", "Shard", "csv_boundaries", "line_boundaries", "parts_dir", "run"]

#: Format of ``<output>.parts/manifest.json``.
PARTS_VERSION = 1
MANIFEST = "manifest.json"
RUN_LOCK = "lock"
MERGED_TMP = "merged.tmp"
#: Seconds a worker waits for the lock of its shard (an earlier worker may still be
#: writing its last checkpoint after its parent died).
SHARD_LOCK_WAIT = 30.0
#: Seconds between progress messages of a worker to its parent.
WORKER_PROGRESS_INTERVAL = 1.0
#: CSV/TSV inputs larger than this get a message while their boundaries are found.
_SCAN_NOTICE_BYTES = 64 << 20
#: Exit statuses of preprocess (as in cli): usage / input error, stopped by a signal.
_USAGE = 2
_STOPPED_BY_SIGINT = 130
_STOPPED_BY_SIGTERM = 143
_STATUSES = ("pending", "running", "done", "stopped", "failed")
_PART_NAME = re.compile(
    r"^part-\d{5}\.(jsonl|csv|tsv|parquet|arrow)(\.ckpt\.json(\.tmp)?|\.lock)?$"
)
_ARROW_PARTS = re.compile(r"^part-\d{5}\.(parquet|arrow)\.parts$")

#: Tests only: ``"module:function"`` that worker processes use instead of ``cli.Analyzer``.
_ANALYZER_FACTORY: str | None = None


class _PartsError(PymecariError):
    """A manifest or part that cannot be used (damaged, or for another run)."""


# --------------------------------------------------------------------------- shards


@dataclass(frozen=True)
class Shard:
    """Records in ``[start, end)`` of the input (bytes, or columnar row positions)."""

    index: int
    start: int
    end: int
    unit: str = "bytes"


def parts_dir(output: Path) -> Path:
    return output.with_name(output.name + ".parts")


def _part_path(parts: Path, index: int, out_fmt: str) -> Path:
    return parts / f"part-{index:05d}.{out_fmt}"


def _shard_identity(shard: Shard, header_end: int) -> dict[str, Any]:
    """What a part checkpoint records about its shard (part of its settings)."""
    value: dict[str, Any] = {
        "index": shard.index,
        "start": shard.start,
        "end": shard.end,
        "header_end": header_end,
    }
    if shard.unit != "bytes":
        value["unit"] = shard.unit
    return value


def _next_line_start(f: IO[bytes], target: int, size: int) -> int:
    """The first line start at or after ``target`` (lines end with ``\\n``)."""
    pos = target - 1
    f.seek(pos)
    while True:
        chunk = f.read(1 << 16)
        if not chunk:
            return size
        i = chunk.find(b"\n")
        if i >= 0:
            return pos + i + 1
        pos += len(chunk)


def line_boundaries(f: IO[bytes], size: int, n: int) -> list[int]:
    """Offsets ``[0, b1, ..., size]`` splitting a line-based file into at most ``n`` shards.

    Each boundary is the first line start at or after ``k * size / n``: found by
    seeking there and reading to the next newline, without reading the whole file.
    Shards are never empty, except the only shard of an empty file.
    """
    cuts = [0]
    for k in range(1, n):
        target = size * k // n
        if target <= cuts[-1]:
            continue
        pos = _next_line_start(f, target, size)
        if cuts[-1] < pos < size:
            cuts.append(pos)
    cuts.append(size)
    return cuts


#: Lines with byte offsets, as ``preprocess`` reads CSV/TSV.
_CsvLines = cli._CsvLines


def csv_boundaries(f: IO[bytes], size: int, n: int, delimiter: str) -> tuple[int, list[int]]:
    """``(header_end, cuts)`` for a CSV/TSV file: shards start at record boundaries.

    A quoted field may contain newlines, so a boundary cannot be found by seeking:
    the file is parsed once from the start with the same ``csv`` settings as
    ``preprocess`` (stopping after the last boundary). Malformed quoting stops the
    search; the rest of the file is then the last shard, whose worker reports the
    error as a single-process run would. Raises :class:`cli._InputError` for an
    unreadable header.
    """
    lines = _CsvLines(f)
    reader = csv.reader(lines, delimiter=delimiter)
    try:
        next(reader)
    except StopIteration:
        return size, [size, size]
    except csv.Error as exc:
        raise cli._InputError(f"line {reader.line_num}: {exc}") from exc
    header_end = lines.offset
    cuts = [header_end]
    targets = deque(header_end + (size - header_end) * k // n for k in range(1, n))
    while targets:
        try:
            next(reader)
        except (StopIteration, csv.Error):
            break
        offset = lines.offset
        while targets and offset >= targets[0]:
            targets.popleft()
            if cuts[-1] < offset < size:
                cuts.append(offset)
    cuts.append(size)
    return header_end, cuts


def _find_shards(input_path: Path, in_fmt: str, size: int, n: int) -> tuple[int, list[Shard]]:
    with open(input_path, "rb") as f:
        if in_fmt in ("csv", "tsv"):
            if size > _SCAN_NOTICE_BYTES:
                cli._info(
                    "finding shard boundaries (CSV records may span lines: reading the input)"
                )
            header_end, cuts = csv_boundaries(f, size, n, "," if in_fmt == "csv" else "\t")
        else:
            header_end, cuts = 0, line_boundaries(f, size, n)
    shards = [Shard(i, a, b) for i, (a, b) in enumerate(itertools.pairwise(cuts))]
    return header_end, shards


class _ShardReader(io.RawIOBase):
    """Reads the byte ranges ``segments`` of a file one after the other.

    For CSV/TSV the segments are the header line(s) and the shard, so the normal
    reader sees a complete CSV file. ``consumed`` is how far into the shard (the
    last segment) reading has got.
    """

    def __init__(self, path: Path, segments: list[tuple[int, int]]) -> None:
        super().__init__()
        self._f = open(path, "rb", buffering=0)  # noqa: SIM115 - closed by close()
        self._segments = segments
        self._i = 0
        self._pos = segments[0][0]
        self._f.seek(self._pos)

    def readable(self) -> bool:
        return True

    @property
    def consumed(self) -> int:
        start, end = self._segments[-1]
        if self._i < len(self._segments) - 1:
            return 0
        return max(0, min(self._pos, end) - start)

    def readinto(self, buffer: Any) -> int:
        view = memoryview(buffer).cast("B")
        while self._i < len(self._segments):
            start, end = self._segments[self._i]
            self._pos = max(self._pos, start)
            if self._pos >= end:
                self._i += 1
                if self._i < len(self._segments):
                    self._pos = self._segments[self._i][0]
                    self._f.seek(self._pos)
                continue
            n = min(len(view), end - self._pos)
            got = self._f.readinto(view[:n]) or 0
            if got == 0:  # the file is shorter than recorded (it changed: checked later)
                return 0
            self._pos += got
            return got
        return 0

    def close(self) -> None:
        with contextlib.suppress(OSError):
            self._f.close()
        super().close()


# --------------------------------------------------------------------------- worker side


class WorkerContext:
    """What ``cli._cmd_preprocess`` uses when it runs one shard (``args.worker``)."""

    def __init__(self, shard: Shard, header_end: int, report: Callable[[tuple[Any, ...]], None]):
        self.shard = shard
        self.header_end = header_end
        self._report = report
        self._lock = threading.Lock()
        self._stop: Any = None
        self._requested: int | None = None
        self._finished = False
        self._reader: _ShardReader | None = None
        #: Shard bytes a resumed run seeked past (counted as consumed in progress).
        self._skipped = 0

    @property
    def write_header(self) -> bool:
        """Only the first shard writes the CSV/TSV header (the parts are concatenated)."""
        return self.shard.index == 0

    def identity(self) -> dict[str, Any]:
        return _shard_identity(self.shard, self.header_end)

    def open_input(self, path: Path, resume_at: int | None = None) -> IO[bytes]:
        """The shard as one stream: the CSV/TSV header lines, then the shard's bytes.

        ``resume_at``: a position in that stream after the header (from a checkpoint);
        the stream then continues there after the header, skipping the bytes between.
        """
        start = self.shard.start
        if resume_at is not None:
            self._skipped = resume_at - self.header_end
            start += self._skipped
        segments = [(0, self.header_end), (start, self.shard.end)]
        self._reader = _ShardReader(path, segments)
        return io.BufferedReader(self._reader, buffer_size=1 << 16)

    def attach(self, stop: Any) -> None:
        """Called with the record loop's ``cli._StopRequest`` before the loop starts."""
        with self._lock:
            self._stop = stop
            if self._requested is not None and stop.signum is None:
                stop.signum = self._requested

    def request_stop(self, signum: int) -> None:
        """Stop at the next record boundary, as a signal would; a second request stops at once.

        If the worker already got the signal itself (Ctrl+C reaches every process of
        a Windows console), the first request changes nothing.
        """
        with self._lock:
            if self._finished:  # preprocess has returned: nothing to interrupt
                return
            again = self._requested is not None
            if not again:
                self._requested = signum
                if self._stop is not None and self._stop.signum is None:
                    self._stop.signum = signum
        if again:
            _thread.interrupt_main(signal.Signals(signum))

    def finish(self) -> None:
        with self._lock:
            self._finished = True

    def progress(self, value: tuple[int, ...]) -> None:
        """``value``: ``cli._Position.value`` (records, output position, errors, ...)."""
        records, errors = value[0], value[2]
        if self.shard.unit == "rows":
            consumed = max(0, value[4] - self.shard.start)
        else:
            consumed = self._skipped + (self._reader.consumed if self._reader is not None else 0)
        self._report(("progress", records, errors, consumed))


class _ShardStderr(io.TextIOBase):
    """Prefixes a worker's messages with its shard and passes errors to the parent."""

    def __init__(self, target: IO[str], label: str, report: Callable[[tuple[Any, ...]], None]):
        super().__init__()
        self._target = target
        self._label = label
        self._report = report
        self._buf = ""

    def writable(self) -> bool:
        return True

    def write(self, s: str) -> int:
        self._buf += s
        while "\n" in self._buf:
            line, self._buf = self._buf.split("\n", 1)
            if line.startswith("pymecari: "):
                rest = line[len("pymecari: ") :]
                if rest.startswith("error: "):
                    self._report(("error", rest[len("error: ") :]))
                line = f"pymecari: {self._label}: {rest}"
            else:
                line = f"[{self._label}] {line}"
            self._target.write(line + "\n")
        return len(s)

    def flush(self) -> None:
        if self._buf:
            self.write("\n")
        with contextlib.suppress(OSError, ValueError):
            self._target.flush()


@dataclass(frozen=True)
class _Job:
    shard: Shard
    header_end: int
    shards: int
    args: dict[str, Any]
    analyzer_factory: str | None = None


def _prepare_text_arrow_schema(
    args: argparse.Namespace,
    input_path: Path,
    in_fmt: str,
    settings: dict[str, Any],
) -> None:
    """Infer one Arrow schema in the parent and freeze it for all text workers.

    JSONL schema inference is intentionally the same first-record sample used by
    the single-process path.  Workers must not infer from their own byte shard:
    that can produce a different key order or type and would make the merged
    output depend on the worker count.
    """
    if in_fmt == "jsonl":
        sample: list[dict[str, Any]] = []
        inputs = settings["input"].get("files") or [{"path": str(input_path)}]
        silent = cli._InputErrors("skip")
        silent.replaying = True
        for entry in inputs:
            with contextlib.ExitStack() as stack:
                stream = cli._open_binary(
                    Path(entry["path"]), settings["input"].get("compression", "none"), stack
                )
                records = cli._iter_jsonl(stream, args.text_field, silent)
                remaining = _arrow_io.JSONL_SCHEMA_SAMPLE - len(sample)
                sample.extend(obj for obj, _ in itertools.islice(records, remaining))
            if len(sample) >= _arrow_io.JSONL_SCHEMA_SAMPLE:
                break
        schema = _arrow_io.jsonl_schema(sample, args.text_field)
        sample_size = len(sample)
    elif in_fmt in ("csv", "tsv"):
        bad = cli._InputErrors("fail")
        with contextlib.ExitStack() as stack:
            f = cli._open_binary(input_path, settings["input"].get("compression", "none"), stack)
            header, _, _ = cli._open_records(f, in_fmt, args.text_field, bad)
        schema = _arrow_io.text_schema(header)
        sample_size = 0
    else:
        schema = _arrow_io.text_schema(["text"])
        sample_size = 0
    payload = _arrow_io.schema_to_bytes(schema)
    args._worker_arrow_schema = payload
    args._worker_arrow_schema_sample_size = sample_size
    digest = hashlib.sha256(payload).hexdigest()
    args._worker_arrow_schema_sha256 = digest
    settings["output"]["arrow_schema_sha256"] = digest


def _load_factory(spec: str) -> Any:
    module, _, name = spec.partition(":")
    return getattr(importlib.import_module(module), name)


def _run_job(
    job: _Job,
    report: Callable[[tuple[Any, ...]], None],
    on_context: Callable[[WorkerContext], None] | None = None,
) -> tuple[int, WorkerContext]:
    """Run one shard with ``cli._cmd_preprocess``; returns its exit status."""
    if job.analyzer_factory is not None:  # tests: a stand-in analyzer in a worker process
        cli.Analyzer = _load_factory(job.analyzer_factory)  # type: ignore[attr-defined]
    ctx = WorkerContext(job.shard, job.header_end, report)
    if on_context is not None:
        on_context(ctx)
    args = argparse.Namespace(**job.args, worker=ctx)
    old_stderr = sys.stderr
    sys.stderr = _ShardStderr(old_stderr, f"shard {job.shard.index}/{job.shards}", report)
    lock_path = Path(job.args["output"] + ".lock")
    try:
        with _lock(lock_path, SHARD_LOCK_WAIT) as locked:
            if not locked:
                cli._err(f"shard {job.shard.index} is being processed by another process")
                return 1, ctx
            try:
                with cli._sigterm_as_interrupt():
                    return cli._cmd_preprocess(args), ctx
            finally:
                ctx.finish()
    except PymecariError as exc:
        cli._err(str(exc))
        return 1, ctx
    except KeyboardInterrupt as exc:
        cli._err("interrupted")
        return (
            _STOPPED_BY_SIGTERM if isinstance(exc, cli._Terminated) else _STOPPED_BY_SIGINT
        ), ctx
    except Exception as exc:  # a bug: report it instead of losing it in a worker
        traceback.print_exc()
        cli._err(f"worker crashed: {type(exc).__name__}: {exc}")
        return 1, ctx
    finally:
        with contextlib.suppress(OSError, ValueError):
            sys.stderr.flush()
        sys.stderr = old_stderr


def _watch_parent(ctx: WorkerContext, control: Connection) -> None:
    """Worker thread: stop requests from the parent; the parent's death also stops."""
    parent = multiprocessing.parent_process()
    sources: list[Any] = [control]
    if parent is not None:
        sources.append(parent.sentinel)
    while True:
        try:
            ready = _wait_ready(sources)
        except OSError:
            ready = []
        if control in ready:
            try:
                message = control.recv()
            except (EOFError, OSError):  # the parent is gone
                ctx.request_stop(signal.SIGTERM)
                return
            if message[0] == "stop":
                ctx.request_stop(int(message[1]))
            continue
        ctx.request_stop(signal.SIGTERM)  # the parent died
        return


def _worker_entry(job: _Job, control: Connection, reports: Connection) -> None:
    """Entry point of a worker process (spawn)."""
    if hasattr(os, "setpgid"):
        # Ctrl+C in a terminal reaches the parent only, which stops the workers in order.
        with contextlib.suppress(OSError):
            os.setpgid(0, 0)

    def report(message: tuple[Any, ...]) -> None:
        with contextlib.suppress(OSError, ValueError):
            reports.send(message)

    def watch(ctx: WorkerContext) -> None:
        threading.Thread(
            target=_watch_parent, args=(ctx, control), name="pymecari-parent-watch", daemon=True
        ).start()

    rc, _ = _run_job(job, report, on_context=watch)
    with contextlib.suppress(OSError, ValueError):
        sys.stdout.flush()
        sys.stderr.flush()
    sys.exit(rc)


# --------------------------------------------------------------------------- locks


@contextlib.contextmanager
def _lock(path: Path, wait: float) -> Iterator[bool]:
    """Exclusive inter-process lock on ``path``; yields False if it stays busy ``wait`` s.

    An OS lock (``flock`` / ``msvcrt.locking``): released when the process exits,
    however it exits, so a killed run never leaves a stale lock.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(path, os.O_RDWR | os.O_CREAT, 0o644)
    try:
        deadline = time.monotonic() + wait
        while True:
            try:
                models._try_lock(fd)
                break
            except OSError:
                if time.monotonic() >= deadline:
                    yield False
                    return
                time.sleep(0.2)
        try:
            yield True
        finally:
            models._unlock(fd)
    finally:
        os.close(fd)


# --------------------------------------------------------------------------- launchers


class _Handle(Protocol):
    def waitables(self) -> list[Any]: ...
    def drain(self) -> list[tuple[Any, ...]]: ...
    def exitcode(self) -> int | None: ...
    def stop(self, signum: int) -> None: ...
    def kill(self) -> None: ...
    def join(self, timeout: float | None = None) -> None: ...


class _ProcessHandle:
    """A worker process (spawn) with a control pipe and a report pipe."""

    def __init__(self, job: _Job) -> None:
        mp = multiprocessing.get_context("spawn")
        control_r, self._control = mp.Pipe(duplex=False)
        self._reports, report_w = mp.Pipe(duplex=False)
        self._process = mp.Process(
            target=_worker_entry,
            args=(job, control_r, report_w),
            name=f"pymecari-shard-{job.shard.index}",
        )
        self._process.start()
        control_r.close()
        report_w.close()
        self._open = True

    def waitables(self) -> list[Any]:
        return ([self._reports] if self._open else []) + [self._process.sentinel]

    def drain(self) -> list[tuple[Any, ...]]:
        out: list[tuple[Any, ...]] = []
        while self._open:
            try:
                if not self._reports.poll():
                    break
                out.append(self._reports.recv())
            except (EOFError, OSError):
                self._open = False
        return out

    def exitcode(self) -> int | None:
        return self._process.exitcode

    def stop(self, signum: int) -> None:
        with contextlib.suppress(OSError, ValueError):
            self._control.send(("stop", signum))

    def kill(self) -> None:
        with contextlib.suppress(OSError, ValueError):
            self._process.kill()

    def join(self, timeout: float | None = None) -> None:
        self._process.join(timeout)
        if self._process.exitcode is not None:
            for conn in (self._control, self._reports):
                with contextlib.suppress(OSError):
                    conn.close()
            self._open = False


class _InlineHandle:
    """Runs a shard in this process when started (tests: the monkeypatched analyzer applies)."""

    def __init__(self, job: _Job) -> None:
        self._messages: list[tuple[Any, ...]] = []
        self._rc, _ = _run_job(job, self._messages.append)

    def waitables(self) -> list[Any]:
        return []

    def drain(self) -> list[tuple[Any, ...]]:
        out, self._messages = self._messages, []
        return out

    def exitcode(self) -> int | None:
        return self._rc

    def stop(self, signum: int) -> None:
        pass

    def kill(self) -> None:
        pass

    def join(self, timeout: float | None = None) -> None:
        pass


#: How workers are started; tests replace it with ``_InlineHandle``.
_launcher: Callable[[_Job], _Handle] = _ProcessHandle


# --------------------------------------------------------------------------- manifest


def _load_manifest(path: Path) -> dict[str, Any]:  # noqa: PLR0912 - manifest validation
    """Read and validate ``manifest.json`` (raises :class:`_PartsError`)."""
    hint = f"delete {path.parent} (or rerun with --overwrite) to start over"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise _PartsError(f"cannot read {path}: {exc}; {hint}") from exc

    def damaged(what: str) -> _PartsError:
        return _PartsError(f"{path} is damaged ({what}); {hint}")

    if not isinstance(data, dict):
        raise damaged("not a JSON object")
    version = data.get("pymecari_preprocess_parts")
    if version != PARTS_VERSION:
        raise _PartsError(
            f"{path} has format {version!r}; this pymecari reads format {PARTS_VERSION}; {hint}"
        )
    settings = data.get("settings")
    if not isinstance(settings, dict) or not isinstance(settings.get("input"), dict):
        raise damaged("no settings")
    header_end = data.get("header_end")
    shards = data.get("shards")
    if not _is_count(header_end):
        raise damaged(f"header_end = {header_end!r}")
    if not isinstance(shards, list) or not shards:
        raise damaged("no shards")
    requested = data.get("requested_shards")
    if requested is not None and (not _is_count(requested) or requested < 1):
        raise damaged("requested_shards")
    expected = header_end
    unit = data.get("range_unit", "bytes")
    if unit not in ("bytes", "rows") or (unit == "rows" and header_end != 0):
        raise damaged("range_unit")
    for k, s in enumerate(shards):
        if not isinstance(s, dict) or s.get("index") != k:
            raise damaged(f"shard {k}")
        start, end = s.get("start"), s.get("end")
        if not (_is_count(start) and _is_count(end)) or start != expected or end < start:
            raise damaged(f"byte range of shard {k}: {start!r}..{end!r}")
        if s.get("status") not in _STATUSES:
            raise damaged(f"status of shard {k}: {s.get('status')!r}")
        expected = end
    # ``range_size`` is the byte size actually sharded.  For compressed text
    # it is the staged, uncompressed size, while settings.input.size remains
    # the original file size used for source identity checks.
    total = (
        data.get("input_rows")
        if unit == "rows"
        else data.get("range_size", settings["input"].get("size"))
    )
    if not _is_count(total) or expected != total:
        raise damaged("the shards do not cover the input")
    return data


def _is_count(value: object) -> TypeGuard[int]:
    return isinstance(value, int) and not isinstance(value, bool) and value >= 0


def _new_manifest(
    settings: dict[str, Any], output: Path, header_end: int, shards: list[Shard]
) -> dict[str, Any]:
    now = cli._utc_now()
    return {
        "pymecari_preprocess_parts": PARTS_VERSION,
        "output": str(output.resolve()),
        "settings": settings,
        "header_end": header_end,
        "range_unit": shards[0].unit,
        **({"range_size": shards[-1].end} if shards[0].unit == "bytes" else {}),
        **({"input_rows": shards[-1].end} if shards[0].unit == "rows" else {}),
        "shards": [
            {
                "index": s.index,
                "start": s.start,
                "end": s.end,
                "status": "pending",
                "records": 0,
                "errors": 0,
                "input_errors": 0,
                "error": None,
            }
            for s in shards
        ],
        "state": "running",
        "created": now,
        "updated": now,
    }


def _clear_parts(parts: Path, *, keep_lock: bool) -> list[str]:
    """Delete the files a parallel run writes in ``parts``; returns names of other files."""
    others: list[str] = []
    for entry in sorted(parts.iterdir()):
        name = entry.name
        if keep_lock and _STAGE_NAME.fullmatch(name):
            continue
        if _ARROW_PARTS.fullmatch(name) and entry.is_dir() and not _arrow_io._is_link(entry):
            children = list(entry.iterdir())
            if all(
                _arrow_io._PART_RE.fullmatch(p.name) and p.is_file() and not p.is_symlink()
                for p in children
            ):
                for child in children:
                    child.unlink()
                entry.rmdir()
                continue
        ours = (
            name in (MANIFEST, MANIFEST + ".tmp", MERGED_TMP)
            or _PART_NAME.match(name) is not None
            or (name == RUN_LOCK and not keep_lock)
        )
        if ours and entry.is_file():
            entry.unlink(missing_ok=True)
        elif name != RUN_LOCK:
            others.append(name)
    return others


def _busy_shard_locks(parts: Path) -> list[Path]:
    """Shard locks still held (by a worker whose parent was killed, still stopping)."""
    busy: list[Path] = []
    for path in sorted(parts.glob("part-*.lock")):
        with _lock(path, 0) as locked:
            if not locked:
                busy.append(path)
    return busy


# --------------------------------------------------------------------------- parent side


@dataclass
class _ShardState:
    shard: Shard
    entry: dict[str, Any]
    #: Records already in the part when its worker started (a resumed shard).
    base_records: int = 0
    records: int = 0
    errors: int = 0
    consumed: int = 0
    #: ``consumed`` at the first report of a resumed worker (past its done records).
    base_consumed: int | None = None
    message: str | None = None
    handle: _Handle | None = None
    started: float = 0.0
    #: Stop requests sent to its worker (the second one stops it at once).
    stops: int = 0
    messages: list[str] = field(default_factory=list)

    def stop(self, signum: int) -> None:
        if self.handle is not None:
            self.stops += 1
            self.handle.stop(signum)


def _signal_status(signum: int | None) -> int:
    return _STOPPED_BY_SIGTERM if signum == signal.SIGTERM else _STOPPED_BY_SIGINT


def _format_eta(seconds: float) -> str:
    seconds = int(seconds)
    return f"{seconds // 3600}:{seconds // 60 % 60:02d}:{seconds % 60:02d}"


class _Run:
    """The parent process of ``preprocess --workers``."""

    def __init__(  # noqa: PLR0913, PLR0917
        self,
        args: argparse.Namespace,
        input_path: Path,
        output: Path,
        in_fmt: str,
        out_fmt: str,
        settings: dict[str, Any],
        workers: int,
        threads: int,
    ) -> None:
        self.args = args
        self.input_path = input_path
        # A compressed text input may be staged to a temporary uncompressed file
        # for byte-range workers.  Keep the original path for checkpoint
        # identity/immutability checks while using the staged path for reads.
        self.source_input_path = Path(getattr(args, "_original_input_path", input_path))
        self.source_input_paths = tuple(
            Path(path) for path in getattr(args, "_original_input_paths", [self.source_input_path])
        )
        self.output = output
        self.in_fmt = in_fmt
        self.out_fmt = out_fmt
        self.settings = settings
        self.workers = workers
        self.threads = threads
        self.parts = parts_dir(output)
        self.manifest_path = self.parts / MANIFEST
        self.manifest: dict[str, Any] = {}
        self.states: list[_ShardState] = []
        self.header_end = 0

    # ---- manifest and parts

    def _save(self, state: str | None = None) -> None:
        if state is not None:
            self.manifest["state"] = state
        self.manifest["updated"] = cli._utc_now()
        cli._write_json_atomic(self.manifest_path, self.manifest)

    def _part(self, shard: Shard) -> Path:
        return _part_path(self.parts, shard.index, self.out_fmt)

    def _part_sha256(self, shard: Shard) -> str:
        """Hash a completed part so equal-size corruption is caught on resume."""
        path = self._part(shard)
        digest = hashlib.sha256()
        if self.out_fmt in _arrow_io.ARROW_FORMATS:
            directory = _arrow_io.parts_dir(path)
            # An empty input has a valid Arrow schema in the merged output but
            # no worker stream part, so its staging directory is intentionally
            # absent. Hash that empty part deterministically instead of
            # turning a successful run into WinError 3 on Windows.
            if directory.is_symlink():
                raise _PartsError(f"refusing linked part directory {directory}")
            if not directory.exists():
                return digest.hexdigest()
            for child in sorted(directory.iterdir(), key=lambda p: p.name):
                if child.is_symlink() or not child.is_file():
                    raise _PartsError(f"refusing non-regular part {child}")
                digest.update(child.name.encode("utf-8"))
                with child.open("rb") as stream:
                    for chunk in iter(lambda: stream.read(1 << 20), b""):
                        digest.update(chunk)
        else:
            with path.open("rb") as stream:
                for chunk in iter(lambda: stream.read(1 << 20), b""):
                    digest.update(chunk)
        return digest.hexdigest()

    def _part_settings(self, shard: Shard) -> dict[str, Any]:
        settings = copy.deepcopy(self.settings)
        settings["input"]["shard"] = _shard_identity(shard, self.header_end)
        return settings

    def _check_sources_unchanged(self, *, content: bool = True) -> None:
        sources = self.settings["input"]
        for path, identity in zip(
            self.source_input_paths, sources.get("files", [sources]), strict=True
        ):
            cli._check_input_unchanged(path, {"input": identity}, content=content)

    def _part_checkpoint(self, shard: Shard) -> dict[str, Any] | None:
        """The part's checkpoint, checked against this run (None if there is none)."""
        path = cli._checkpoint_path(self._part(shard))
        if not path.exists():
            return None
        try:
            ckpt = cli._load_checkpoint(path)
        except cli._CheckpointError as exc:
            raise _PartsError(
                f"{exc}; delete {self.parts} (or use --overwrite) to start over"
            ) from None
        changed = cli._differences(ckpt["settings"], self._part_settings(shard))
        if changed:
            raise _PartsError(
                f"{path} was written for another run ({'; '.join(changed[:3])}); "
                f"delete {self.parts} (or use --overwrite) to start over"
            )
        return ckpt

    def _complete_counts(self, shard: Shard) -> tuple[int, int, int] | None:
        """``(records, errors, input_errors)`` of a complete part, or None if unfinished."""
        ckpt = self._part_checkpoint(shard)
        if ckpt is None or not (ckpt.get("complete") is True and ckpt.get("input_exhausted")):
            return None
        part = self._part(shard)
        if self.out_fmt in _arrow_io.ARROW_FORMATS:
            try:
                parts = _arrow_io.ArrowSink.validate_parts(
                    _arrow_io.parts_dir(part), ckpt.get("parts")
                )
            except _arrow_io.ArrowError as exc:
                raise _PartsError(str(exc)) from exc
            size = sum(p["bytes"] for p in parts)
            if sum(p["rows"] for p in parts) != ckpt.get("output_rows"):
                raise _PartsError(f"{part}: output row count does not match its checkpoint")
        else:
            size = part.stat().st_size if part.exists() else -1
        if size != ckpt["output_bytes"]:
            raise _PartsError(
                f"{part} has {size:,} bytes, its checkpoint {ckpt['output_bytes']:,}; "
                f"delete {self.parts} (or use --overwrite) to start over"
            )
        expected_digest = self.manifest.get("shards", [])[shard.index].get("output_sha256")
        if isinstance(expected_digest, str) and self._part_sha256(shard) != expected_digest:
            raise _PartsError(
                f"{part} has a different SHA-256 from its manifest; "
                "delete the damaged part or rerun with --overwrite"
            )
        return int(ckpt["records"]), int(ckpt["errors"]), int(ckpt["input_errors"])

    def _prepare(self) -> int | None:  # noqa: PLR0911
        """Load or create the manifest; returns an exit status to stop with, else None."""
        args = self.args
        if args.resume and self.manifest_path.exists():
            self.manifest = _load_manifest(self.manifest_path)
            changed = cli._differences(self.manifest["settings"], self.settings)
            if changed:
                shown = "\n  ".join(changed[: cli._SHOWN_DIFFERENCES])
                cli._err(
                    f"{self.manifest_path} was written for a different input file, model, "
                    f"library version or options:\n  {shown}\n"
                    "rerun with the same ones, or use --overwrite to start over"
                )
                return 2
            actual = len(self.manifest["shards"])
            requested = self.manifest.get("requested_shards", actual)
            if args.shards is not None and args.shards not in (actual, requested):
                cli._err(
                    f"the run was started with {len(self.manifest['shards'])} shards; "
                    "resume it without --shards (or with the same number)"
                )
                return 2
            self.header_end = int(self.manifest["header_end"])
            unit = self.manifest.get("range_unit", "bytes")
            shards = [
                Shard(s["index"], s["start"], s["end"], unit) for s in self.manifest["shards"]
            ]
            if self.manifest.get("state") == "merged" and self.output.exists():
                cli._info(f"{self.output} is already complete (see {self.manifest_path})")
                return 0
        else:
            if self.output.exists() and not args.overwrite:
                hint = " (or --resume to continue)" if self.manifest_path.exists() else ""
                cli._err(f"{self.output} exists; use --overwrite{hint}")
                return 2
            if self.manifest_path.exists() and not args.overwrite:
                cli._err(
                    f"{self.parts} holds an unfinished run; use --resume to continue it, "
                    "or --overwrite to start over"
                )
                return 2
            busy = _busy_shard_locks(self.parts)
            if busy:
                cli._err(f"a worker of an earlier run still holds {busy[0]}; wait for it to stop")
                return 2
            others = _clear_parts(self.parts, keep_lock=True)
            if others:
                cli._err(f"{self.parts} contains files pymecari did not write: {others[:5]}")
                return 2
            # Files of an earlier run of this output must not outlive this one.
            cli._checkpoint_path(self.output).unlink(missing_ok=True)
            cli._meta_path(self.output).unlink(missing_ok=True)
            n = args.shards if args.shards is not None else self.workers
            # ``settings`` records the original input (including a compressed
            # file's size).  Sharding is over the staged, uncompressed bytes.
            size = self.input_path.stat().st_size
            if self.in_fmt in _arrow_io.ARROW_FORMATS:
                source = _arrow_io.ArrowInput(self.input_path, self.in_fmt, args.text_field)
                try:
                    cuts = source.boundaries(args.shards or self.workers * 4)
                finally:
                    source.close()
                shards = [
                    Shard(i, a, b, "rows") for i, (a, b) in enumerate(itertools.pairwise(cuts))
                ]
            else:
                self.header_end, shards = _find_shards(self.input_path, self.in_fmt, size, n)
            self.manifest = _new_manifest(self.settings, self.output, self.header_end, shards)
            self.manifest["requested_shards"] = args.shards
            self._save()
        self.states = [_ShardState(s, self.manifest["shards"][s.index]) for s in shards]
        return None

    # ---- workers

    def _job(self, state: _ShardState, resume: bool) -> _Job:
        part = self._part(state.shard)
        values = {k: v for k, v in vars(self.args).items() if k not in ("func", "worker")}
        values.update(
            _parent_input=self.settings["input"],
            output=str(part),
            format=self.in_fmt,
            output_format=self.out_fmt,
            resume=resume,
            overwrite=True,
            keep_checkpoint=True,
            meta=False,
            limit=None,
            threads=self.threads,
            workers=None,
            shards=None,
            progress=WORKER_PROGRESS_INTERVAL if self.args.progress else 0,
        )
        return _Job(state.shard, self.header_end, len(self.states), values, _ANALYZER_FACTORY)

    def _start(self, state: _ShardState) -> None:
        ckpt = self._part_checkpoint(state.shard)
        state.base_records = int(ckpt["records"]) if ckpt is not None else 0
        state.records = state.base_records
        state.base_consumed = None if ckpt is not None else 0
        state.started = time.monotonic()
        state.entry.update(status="running", error=None)
        state.entry.pop("exit_status", None)
        self._save()
        state.handle = _launcher(self._job(state, resume=ckpt is not None))

    def _receive(self, state: _ShardState, message: tuple[Any, ...]) -> None:
        if message[0] == "progress":
            _, state.records, state.errors, state.consumed = message
            if state.base_consumed is None:
                state.base_consumed = state.consumed
        elif message[0] == "error":
            state.messages.append(str(message[1]))

    def _finished(
        self, state: _ShardState, rc: int, stop: Any, failures: list[_ShardState]
    ) -> None:
        entry = state.entry
        state.handle = None
        counts = ckpt = None
        try:
            counts = self._complete_counts(state.shard)
            ckpt = self._part_checkpoint(state.shard)
        except _PartsError as exc:
            state.messages.append(str(exc))
            rc = rc or 1
        if ckpt is not None:
            entry.update(
                records=int(ckpt["records"]),
                errors=int(ckpt["errors"]),
                input_errors=int(ckpt["input_errors"]),
            )
        if counts is not None:
            entry["output_sha256"] = self._part_sha256(state.shard)
        # A cooperative stop may race with the last record. A crash after the
        # final checkpoint still fails this run; an explicit resume can reuse it.
        stopped = rc in (_STOPPED_BY_SIGINT, _STOPPED_BY_SIGTERM)
        if counts is not None and (rc == 0 or stopped):
            entry.update(status="done", error=None)
        elif stopped:
            entry["status"] = "stopped"
            if stop.signum is None and not failures:  # signalled directly (e.g. by Slurm)
                stop.signum = signal.SIGTERM if rc == _STOPPED_BY_SIGTERM else signal.SIGINT
        else:
            if rc == 0:
                state.messages.append("the worker finished without completing its shard")
            detail = state.messages[-1] if state.messages else None
            if detail is None:
                detail = (
                    f"the worker was killed (signal {-rc})"
                    if rc < 0
                    else f"the worker exited with status {rc}"
                )
            entry.update(status="failed", error=detail)
            state.message = detail
            failures.append(state)
            failures.sort(key=lambda s: s.shard.index)
            entry["exit_status"] = rc
        self._save()

    def _progress(self, t0: float) -> None:
        records = errors = 0
        total = sum(s.shard.end - s.shard.start for s in self.states) or 1
        done_bytes = new_bytes = 0
        done = 0
        for s in self.states:
            size = s.shard.end - s.shard.start
            if s.entry["status"] == "done":
                done += 1
                records += int(s.entry["records"])
                errors += int(s.entry["errors"])
                done_bytes += size
                if s.started:  # finished in this run
                    new_bytes += size - (s.base_consumed or 0)
            else:
                records += s.records
                errors += s.errors
                done_bytes += s.consumed
                if s.base_consumed is not None:
                    new_bytes += s.consumed - s.base_consumed
        new_records = sum(
            (int(s.entry["records"]) if s.entry["status"] == "done" else s.records) - s.base_records
            for s in self.states
            if s.started
        )
        elapsed = max(time.monotonic() - t0, 1e-9)
        fraction = min(1.0, done_bytes / total)
        eta = ""
        if new_bytes > 0:
            eta = f", ETA {_format_eta((total - done_bytes) / (new_bytes / elapsed))}"
        cli._info(
            f"{records:,} records ({new_records / elapsed:,.0f}/s), {fraction:.1%} of the input"
            f"{eta}, {errors} errors, {done}/{len(self.states)} shards done"
        )

    def _loop(self) -> tuple[int | None, list[_ShardState]]:
        """Run the shards; returns (signal that stopped the run, failed shards)."""
        stop = cli._StopRequest()
        failures: list[_ShardState] = []
        pending = deque(s for s in self.states if s.entry["status"] != "done")
        running: list[_ShardState] = []
        t0 = time.monotonic()

        # The loop is in a function of its own so that an interrupt always reaches the
        # handlers below: in CPython 3.13+ the backward jump of a loop whose body ends in an
        # `if` lies outside the frame's exception table, and a KeyboardInterrupt raised there
        # skips the except / with of that frame.
        def run() -> None:
            stop_sent = False
            last_report = t0
            while pending or running:
                while (
                    pending and len(running) < self.workers and stop.signum is None and not failures
                ):
                    state = pending.popleft()
                    self._start(state)
                    running.append(state)
                if not running:
                    break
                waitables = [w for s in running for w in s.handle.waitables()]  # type: ignore[union-attr]
                if waitables:
                    _wait_ready(waitables, timeout=0.5)
                self._collect(running, stop, failures)
                if (stop.signum is not None or failures) and not stop_sent:
                    for s in running:
                        s.stop(stop.signum or signal.SIGTERM)
                    stop_sent = True
                if self.args.progress and time.monotonic() - last_report >= self.args.progress:
                    self._progress(t0)
                    last_report = time.monotonic()

        try:
            with cli._deferred_signals(stop):
                run()
        except KeyboardInterrupt as exc:  # a second signal: stop the workers at once
            if stop.signum is None:
                stop.signum = signal.SIGTERM if isinstance(exc, cli._Terminated) else signal.SIGINT
            self._abort(running, stop, failures)
        return stop.signum, failures

    def _collect(self, running: list[_ShardState], stop: Any, failures: list[_ShardState]) -> None:
        for state in list(running):
            handle = state.handle
            assert handle is not None
            for message in handle.drain():
                self._receive(state, message)
            rc = handle.exitcode()
            if rc is None:
                continue
            handle.join()
            for message in handle.drain():
                self._receive(state, message)
            running.remove(state)
            self._finished(state, rc, stop, failures)

    def _abort(self, running: list[_ShardState], stop: Any, failures: list[_ShardState]) -> None:
        """Stop the running workers at once (they still write a consistent checkpoint)."""
        for s in running:
            while s.stops < 2:  # noqa: PLR2004 - the second request stops at once
                s.stop(stop.signum or signal.SIGTERM)
        deadline = time.monotonic() + 60
        try:
            while running and time.monotonic() < deadline:
                waitables = [w for s in running for w in s.handle.waitables()]  # type: ignore[union-attr]
                if waitables:
                    _wait_ready(waitables, timeout=0.5)
                self._collect(running, stop, failures)
        except KeyboardInterrupt:
            pass
        for s in list(running):
            s.handle.kill()  # type: ignore[union-attr]
            s.handle.join(5)  # type: ignore[union-attr]
            s.entry["status"] = "stopped"
        with contextlib.suppress(OSError):
            self._save()

    # ---- merge

    def _merge(self) -> tuple[int, int, int]:
        """Merge completed shards in order; columnar outputs use a proper Arrow writer."""
        self._check_sources_unchanged(content=False)
        totals = [0, 0, 0]
        for s in self.states:
            counts = self._complete_counts(s.shard)
            if counts is None:
                raise _PartsError(f"shard {s.shard.index} is not complete")
            for k in range(3):
                totals[k] += counts[k]
        if self.out_fmt in _arrow_io.ARROW_FORMATS:
            self._merge_arrow()
            return totals[0], totals[1], totals[2]
        tmp = self.parts / MERGED_TMP
        with open(tmp, "wb") as dst:
            for s in self.states:
                with open(self._part(s.shard), "rb") as src:
                    shutil.copyfileobj(src, dst, 1 << 20)
            dst.flush()
            os.fsync(dst.fileno())
        self.output.parent.mkdir(parents=True, exist_ok=True)
        self._check_sources_unchanged()
        os.replace(tmp, self.output)
        cli._fsync_dir(self.output.parent)
        return totals[0], totals[1], totals[2]

    def _merge_arrow(self) -> None:
        if self.in_fmt in _arrow_io.ARROW_FORMATS:
            source = _arrow_io.ArrowInput(self.input_path, self.in_fmt, self.args.text_field)
            try:
                in_schema = source.schema
                fields = self.settings["output"]["fields"]
                keys = cli._output_keys(fields)
                if self.args.on_error == "record":
                    keys += ["error"]
                sink = _arrow_io.ArrowSink(
                    output=self.output,
                    in_schema=in_schema,
                    keys=keys,
                    replace_fields=self.args.replace_fields,
                )
            finally:
                source.close()
        else:
            payload = getattr(self.args, "_worker_arrow_schema", None)
            if not isinstance(payload, bytes):
                raise _PartsError("text-to-columnar run has no frozen Arrow schema")
            in_schema = _arrow_io.schema_from_bytes(payload)
            fields = self.settings["output"]["fields"]
            keys = cli._output_keys(fields)
            if self.args.on_error == "record":
                keys += ["error"]
            sink = _arrow_io.ArrowSink(
                output=self.output,
                in_schema=in_schema,
                keys=keys,
                replace_fields=self.args.replace_fields,
            )
        # Workers commit Arrow streams, without assembling a duplicate final file.
        # Reuse the single-process writer so output row groups ignore shard boundaries.
        for state in self.states:
            ckpt = self._part_checkpoint(state.shard)
            assert ckpt is not None
            directory = _arrow_io.parts_dir(self._part(state.shard)).name
            sink.parts.extend({**p, "file": f"{directory}/{p['file']}"} for p in ckpt["parts"])
        sink.assemble(
            self.output,
            self.out_fmt,
            self.args.row_group_size,
            before_replace=self._check_sources_unchanged,
        )

    def _write_meta(self, records: int, errors: int, input_errors: int) -> None:
        cli._write_json_atomic(
            cli._meta_path(self.output),
            {
                "pymecari_preprocess_meta": cli.META_VERSION,
                "output": str(self.output.resolve()),
                "records": records,
                "errors": errors,
                "input_errors": input_errors,
                "limit": None,
                "input_exhausted": True,
                "settings": self.settings,
                "parallel": {
                    **(
                        {"memory_plan": self.args.memory_plan}
                        if hasattr(self.args, "memory_plan")
                        else {}
                    ),
                    "workers": self.workers,
                    "threads": self.threads,
                    "header_end": self.header_end,
                    "range_unit": self.manifest.get("range_unit", "bytes"),
                    "shards": [
                        {
                            k: s.entry[k]
                            for k in ("index", "start", "end", "records", "errors", "input_errors")
                        }
                        for s in self.states
                    ],
                },
                "finished": cli._utc_now(),
            },
        )

    # ---- whole run

    def run(self) -> int:
        t0 = time.monotonic()
        rc = self._prepare()
        if rc is not None:
            return rc
        for s in self.states:  # a shard may have completed after its last manifest update
            if s.entry["status"] != "done" and self._complete_counts(s.shard) is not None:
                s.entry.update(status="done", error=None)
                s.entry.pop("exit_status", None)
        todo = sum(1 for s in self.states if s.entry["status"] != "done")
        if todo:
            cli._info(
                f"{len(self.states)} shards, {todo} to process with "
                f"{min(self.workers, todo)} workers x {self.threads} threads"
            )
        signum, failures = self._loop()
        if failures:
            self._save("failed")
            for s in failures:
                cli._err(
                    f"shard {s.shard.index} ({s.shard.unit} "
                    f"{s.shard.start:,}..{s.shard.end:,} of the "
                    f"input) failed: {s.message}"
                )
            cli._err(
                "the other shards were stopped at a checkpoint; fix the problem and rerun "
                "with --resume (finished shards are kept)"
            )
            codes = [s.entry.get("exit_status", 1) for s in failures]
            return _USAGE if _USAGE in codes else 1
        if signum is not None:
            self._save("stopped")
            done = sum(1 for s in self.states if s.entry["status"] == "done")
            cli._info(
                f"stopped ({done}/{len(self.states)} shards done); rerun with --resume to continue"
            )
            return _signal_status(signum)
        records, errors, input_errors = self._merge()
        if self.args.meta:
            self._write_meta(records, errors, input_errors)
        if self.args.keep_checkpoint:
            self._save("merged")
        elapsed = time.monotonic() - t0
        bad_note = f", {input_errors:,} malformed input records skipped" if input_errors else ""
        cli._info(
            f"done: {records:,} records, {errors} errors{bad_note}, {elapsed:.1f} s "
            f"({len(self.states)} shards, {self.workers} workers x {self.threads} threads)"
        )
        return 0


def _inside(path: Path, directory: Path) -> bool:
    try:
        return directory.resolve() in path.resolve().parents
    except OSError:
        return False


def _unsupported(  # noqa: PLR0913, PLR0917
    args: argparse.Namespace,
    input_path: Path,
    output: Path,
    in_fmt: str,
    out_fmt: str,
    settings: dict[str, Any],
) -> str | None:
    """Why ``--workers`` cannot process this input / output, or None.

    Text shards use byte ranges; columnar shards use row ranges. Compressed text
    and IPC streams cannot use random access. Text -> Arrow uses one common
    parent schema inference pass before any worker starts.
    """
    if str(input_path) == "-":
        return "--workers needs an input file, not stdin"
    if str(output) == "-":
        return "--workers needs an output file, not stdout"
    if args.limit is not None:
        return "--limit cannot be combined with --workers"
    for what, fmt in (("input", in_fmt), ("output", out_fmt)):
        if fmt not in ("txt", "jsonl", "csv", "tsv", *_arrow_io.ARROW_FORMATS):
            return (
                f"--workers does not support {fmt} {what} yet (TXT, JSONL, CSV and TSV only); "
                "run without --workers, or convert the file"
            )
    return None


def single_run_conflict(args: argparse.Namespace, output: Path) -> str | None:
    """Refuse a single-process ``--resume`` of an output that ``--workers`` started."""
    if args.resume and (parts_dir(output) / MANIFEST).exists():
        return (
            f"{output} was started with --workers ({parts_dir(output)}); resume it with --workers"
        )
    return None


def _prepare_model(args: argparse.Namespace) -> None:
    """Fetch the model and its uncompressed ``.bin`` once, before the workers map it."""
    if args.model_path:
        return
    fields = {
        field.strip() for field in str(getattr(args, "fields", "")).split(",") if field.strip()
    }
    if fields and fields <= cli.REVERSE_FIELDS:
        # Reverse Braille conversion is rule based and model free.  Do not
        # download the default prons_pitch model merely because workers were
        # requested for this preprocessing job.
        return
    from .analyzer import _mmap_enabled  # noqa: PLC0415

    spec = models.resolve_model(args.model)
    if _mmap_enabled():
        models.ensure_model_bin(spec, offline=args.offline)
    else:
        models.ensure_model(spec, offline=args.offline)


_STAGE_NAME = re.compile(r"\.pymecari-stage-[a-f0-9]{32}\.tmp")


def _remove_stale_stages(parts: Path) -> None:
    """Called with the parent lock. Never follow links or scan a shared temp directory."""
    stale = [p for p in parts.iterdir() if _STAGE_NAME.fullmatch(p.name)]
    if stale and _busy_shard_locks(parts):
        raise _PartsError("a worker of an earlier run is still stopping; retry shortly")
    for path in stale:
        if _arrow_io._is_link(path) or not path.is_file():
            raise _PartsError(f"unexpected staging entry: {path}")
        path.unlink()


def _new_stage(parts: Path) -> Path:
    path = parts / f".pymecari-stage-{uuid.uuid4().hex}.tmp"
    fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    os.close(fd)
    return path


def _stage_compressed_input(input_path: Path, compression: str, parts: Path) -> Path:
    """Materialize compressed text once so workers can use byte-range shards.

    gzip, XZ and zstd streams cannot be resumed or split at arbitrary compressed
    offsets.  Staging is explicit and bounded by disk space rather than RAM;
    the original compressed path remains the checkpoint identity.
    """
    staged = _new_stage(parts)
    try:
        with contextlib.ExitStack() as stack:
            source = cli._open_binary(input_path, compression, stack)
            with staged.open("wb") as target:
                shutil.copyfileobj(source, target, length=1 << 20)
        return staged
    except BaseException:
        staged.unlink(missing_ok=True)
        raise


def _stage_arrow_stream(input_path: Path, parts: Path) -> Path:
    """Convert a seekless Arrow IPC stream to a temporary IPC file.

    Record batches are copied one at a time, preserving the stream schema and
    keeping memory bounded by the largest batch.  The original stream remains
    the checkpoint identity.
    """
    pa = _arrow_io.pyarrow()
    staged = _new_stage(parts)
    try:
        with pa.OSFile(str(input_path), "rb") as source:
            reader = pa.ipc.open_stream(source)
            with (
                pa.OSFile(str(staged), "wb") as target,
                pa.ipc.new_file(target, reader.schema) as writer,
            ):
                for batch in reader:
                    writer.write_batch(batch)
        return staged
    except BaseException:
        staged.unlink(missing_ok=True)
        raise


def _stage_text_inputs(
    parts: Path,
    paths: tuple[Path, ...],
    in_fmt: str,
    compression: str,
    spans: list[tuple[int, int]] | None = None,
) -> Path:
    """Concatenate ordered text inputs into one bounded staging stream.

    CSV/TSV headers are copied only from the first file; quoted newlines are
    handled by the same record scanner used for shard boundaries.
    """
    staged = _new_stage(parts)
    delimiter = "," if in_fmt == "csv" else "\t"
    try:
        expected_header: list[str] | None = None
        if in_fmt in ("csv", "tsv"):
            headers: list[list[str] | None] = []
            for path in paths:
                with contextlib.ExitStack() as stack:
                    source = cli._open_binary(path, compression, stack)
                    lines = cli._CsvLines(source)
                    try:
                        header = next(csv.reader(lines, delimiter=delimiter))
                    except StopIteration:
                        header = None
                    headers.append(header)
            expected_header = headers[0]
            if any(header != expected_header for header in headers[1:]):
                raise cli._InputError("CSV/TSV input files have different headers")
        with staged.open("wb") as target:
            for index, path in enumerate(paths):
                with contextlib.ExitStack() as stack:
                    source = cli._open_binary(path, compression, stack)
                    header_bytes = 0
                    if index and in_fmt in ("csv", "tsv"):
                        lines = cli._CsvLines(source)
                        next(csv.reader(lines, delimiter=delimiter), None)
                        header_bytes = lines.offset
                        # A lone CR can leave bytes already read past the header.
                        pending = b"".join(lines._pending)
                    else:
                        pending = b""
                    start = target.tell() - header_bytes
                    last = b""
                    if pending:
                        target.write(pending)
                        last = pending[-1:]
                    while chunk := source.read(1 << 20):
                        target.write(chunk)
                        last = chunk[-1:]
                    if index + 1 < len(paths) and last and last != b"\n":
                        target.write(b"\n")
                    if spans is not None:
                        spans.append((target.tell(), start))
        return staged
    except BaseException:
        staged.unlink(missing_ok=True)
        raise


def _stage_columnar_inputs(  # noqa: PLR0912
    parts: Path, paths: tuple[Path, ...], in_fmt: str, spans: list[tuple[int, int]] | None = None
) -> Path:
    """Stage one source at a time, retaining only schema, row boundaries and one batch."""
    pa = _arrow_io.pyarrow()
    staged = _new_stage(parts)
    rows = 0
    try:
        import pyarrow.parquet as pq  # noqa: PLC0415

        schema = None
        with contextlib.ExitStack() as output:
            for path in paths:
                with contextlib.ExitStack() as source:
                    if in_fmt == "parquet":
                        reader = source.enter_context(pq.ParquetFile(str(path)))
                        current = reader.schema_arrow
                        batches = reader.iter_batches(batch_size=_arrow_io.READ_BATCH_ROWS)
                    else:
                        stream = source.enter_context(pa.OSFile(str(path), "rb"))
                        if _arrow_io._is_ipc_file(path):
                            reader = pa.ipc.open_file(stream)
                            batches = map(reader.get_batch, range(reader.num_record_batches))
                        else:
                            reader = source.enter_context(pa.ipc.open_stream(stream))
                            batches = iter(reader)
                        current = reader.schema
                    if schema is None:
                        schema = current
                        if in_fmt == "parquet":
                            output_schema = schema
                            writer = output.enter_context(pq.ParquetWriter(str(staged), schema))
                        else:
                            output_schema = _arrow_io._without_dictionaries(schema)
                            target = output.enter_context(pa.OSFile(str(staged), "wb"))
                            writer = output.enter_context(pa.ipc.new_file(target, output_schema))
                    elif not schema.equals(current, check_metadata=True):
                        raise cli._InputError(
                            "columnar input files have different schemas or metadata"
                        )
                    start = rows
                    for batch in batches:
                        if not batch.num_rows:
                            continue
                        if not output_schema.equals(batch.schema, check_metadata=True):
                            table = pa.Table.from_batches([batch]).cast(output_schema)
                            for decoded in table.to_batches():
                                writer.write_batch(decoded)
                        else:
                            writer.write_batch(batch)
                        rows += batch.num_rows
                    if spans is not None:
                        spans.append((rows, start))
        return staged
    except BaseException:
        staged.unlink(missing_ok=True)
        raise


def run(  # noqa: PLR0911, PLR0912, PLR0913, PLR0915
    args: argparse.Namespace,
    *,
    input_path: Path,
    output: Path,
    in_fmt: str,
    out_fmt: str,
    settings: dict[str, Any],
) -> int:
    """``preprocess --workers``: called by ``cli._cmd_preprocess`` after its checks."""
    refused = _unsupported(args, input_path, output, in_fmt, out_fmt, settings)
    if refused:
        cli._err(refused)
        return 2
    if out_fmt in _arrow_io.ARROW_FORMATS and in_fmt not in _arrow_io.ARROW_FORMATS:
        try:
            _prepare_text_arrow_schema(args, input_path, in_fmt, settings)
        except cli._decompression_errors() as exc:
            cli._err(f"cannot decompress input: {exc}")
            return 2
        except (cli._InputError, _arrow_io.ArrowError, OSError) as exc:
            cli._err(f"{input_path}: {exc}")
            return 2
    if args.resume and cli._checkpoint_path(output).exists():
        cli._err(f"{output} was started without --workers; resume it without --workers")
        return 2
    parts = parts_dir(output)
    if _arrow_io._is_link(parts):
        cli._err(f"staging directory is a link or junction: {parts}")
        return 2
    # Reject a changed source before expanding a compressed input again.  This
    # keeps resume cheap and makes the original-input identity the first gate,
    # rather than comparing shard checkpoints after staging.
    if args.resume and (parts / MANIFEST).exists():
        try:
            previous = _load_manifest(parts / MANIFEST)
        except _PartsError:
            previous = None
        if previous is not None:
            changed = cli._differences(previous["settings"], settings)
            if changed:
                shown = "\n  ".join(changed[: cli._SHOWN_DIFFERENCES])
                cli._err(
                    f"{parts / MANIFEST} was written for a different input file, model, "
                    f"library version or options:\n  {shown}\n"
                    "rerun with the same ones, or use --overwrite to start over"
                )
                return 2
    reads = [("the input", input_path)]
    reads += [
        ("--input-file", Path(item["path"])) for item in settings["input"].get("files", [])[1:]
    ]
    reads += [
        (name, Path(p))
        for name, p in (
            ("--user-dict", args.user_dict),
            ("--model-path", args.model_path),
            ("--whitespace-model-path", getattr(args, "whitespace_model_path", None)),
            ("--pron-aligner-model-path", getattr(args, "pron_aligner_model_path", None)),
            ("--cache", args.cache),
        )
        if p
    ]
    for name, path in reads:
        if cli._same_file(path, output):
            cli._err(f"{name} and output are the same file; nothing was written")
            return 2
        if any(
            cli._same_file(path, sidecar)
            for sidecar in (
                cli._meta_path(output),
                cli._checkpoint_path(output),
                output.with_name(output.name + ".tmp"),
            )
        ):
            cli._err(f"{name} conflicts with an output sidecar; nothing was written")
            return 2
        if _inside(path, parts):
            cli._err(f"{name} is inside {parts}, which this run writes and deletes")
            return 2
    budget = usable_cpu_count()
    workers, threads, warning = _cpu.plan_workers(
        budget, None if args.workers == "auto" else args.workers, args.threads or None
    )
    try:
        plan = cli._plan_memory(args, workers, auto=args.workers == "auto")
    except (ValueError, OSError) as exc:
        cli._err(str(exc))
        return 2
    if plan is not None and plan.workers != workers:
        workers, threads, warning = _cpu.plan_workers(budget, plan.workers, args.threads or None)
    if warning:
        cli._info(f"warning: {warning}")
    try:
        parts.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        cli._err(f"cannot create {parts}: {exc}")
        return 1
    staged_input: Path | None = None
    original_input = input_path
    try:
        with _lock(parts / RUN_LOCK, 0) as locked:
            if not locked:
                cli._err(f"another pymecari preprocess is using {parts}")
                return 2
            _remove_stale_stages(parts)
            compression = settings["input"].get("compression", "none")
            input_files = tuple(Path(item["path"]) for item in settings["input"].get("files", []))
            if len(input_files) > 1:
                args._source_spans = []
                actual_compressions = [
                    cli._detect_compression(path, "auto") for path in input_files
                ]
                if len(set(actual_compressions)) != 1 or actual_compressions[0] != compression:
                    cli._err(
                        "all input files must have the same compression as the first input "
                        f"({compression!r})"
                    )
                    return 2
                for path in input_files[1:]:
                    if cli._detect_format(path, args.format) != in_fmt:
                        cli._err(f"all input files must have format {in_fmt!r}: {path}")
                        return 2
                    if in_fmt not in _arrow_io.ARROW_FORMATS:
                        other_compression = cli._detect_compression(path, args.compression)
                        if other_compression != compression:
                            cli._err(
                                f"all input files must use compression {compression!r}: {path}"
                            )
                            return 2
                if in_fmt in _arrow_io.ARROW_FORMATS:
                    staged_input = _stage_columnar_inputs(
                        parts, input_files, in_fmt, args._source_spans
                    )
                    input_path = staged_input
                    args._original_input_paths = [str(path) for path in input_files]
                    args._original_input_path = str(input_files[0])
                    args._worker_input_path = str(staged_input)
                elif compression not in (None, "none"):
                    cli._info(
                        f"staging {compression}-compressed input files for parallel processing"
                    )
                    staged_input = _stage_text_inputs(
                        parts, input_files, in_fmt, compression or "none", args._source_spans
                    )
                    input_path = staged_input
                    args._original_input_paths = [str(path) for path in input_files]
                    args._original_input_path = str(input_files[0])
                    args._worker_input_path = str(staged_input)
                elif in_fmt in ("txt", "jsonl", "csv", "tsv"):
                    staged_input = _stage_text_inputs(
                        parts, input_files, in_fmt, "none", args._source_spans
                    )
                    input_path = staged_input
                    args._original_input_paths = [str(path) for path in input_files]
                    args._original_input_path = str(input_files[0])
                    args._worker_input_path = str(staged_input)
                else:
                    cli._err(f"--input-file does not support {in_fmt} inputs")
                    return 2
            elif in_fmt not in _arrow_io.ARROW_FORMATS and compression not in (None, "none"):
                cli._info(f"staging {compression}-compressed input for parallel processing")
                staged_input = _stage_compressed_input(input_path, compression, parts)
                input_path = staged_input
                args._original_input_path = str(original_input)
                args._worker_input_path = str(staged_input)
            elif in_fmt == "arrow" and not _arrow_io._is_ipc_file(input_path):
                cli._info("staging Arrow IPC stream for parallel processing")
                staged_input = _stage_arrow_stream(input_path, parts)
                input_path = staged_input
                args._original_input_path = str(original_input)
                args._worker_input_path = str(staged_input)
            _prepare_model(args)
            if args.cache:  # create it once, before several workers open it at the same time
                from ._result_cache import ResultCache  # noqa: PLC0415

                ResultCache(args.cache, cli._cache_settings(settings)).close()
            job = _Run(args, input_path, output, in_fmt, out_fmt, settings, workers, threads)
            rc = job.run()
            if staged_input is not None:
                staged_input.unlink(missing_ok=True)
                staged_input = None
        if rc == 0 and not args.keep_checkpoint:
            others = _clear_parts(parts, keep_lock=False)
            with contextlib.suppress(OSError):
                parts.rmdir()
            if others:
                cli._info(f"kept {parts}: it contains other files {others[:5]}")
        return rc
    except _PartsError as exc:
        cli._err(str(exc))
        return 2
    except _arrow_io.ArrowInputError as exc:
        cli._err(str(exc))
        return 2
    except _arrow_io.ArrowError as exc:
        cli._err(str(exc))
        return 1
    except cli._InputError as exc:
        cli._err(f"{input_path}: {exc}")
        return 2
    except cli._decompression_errors() as exc:
        cli._err(f"cannot decompress input: {exc}")
        return 2
    except cli._InputChanged as exc:
        cli._err(str(exc))
        return 1
    except sqlite3.Error as exc:
        cli._err(f"--cache {args.cache}: {exc}")
        return 2
    except OSError as exc:
        cli._err(f"{exc}; finished shards are kept: fix the problem and rerun with --resume")
        return 1
    finally:
        if staged_input is not None:
            staged_input.unlink(missing_ok=True)
        # Do not leak implementation-only transport values into callers that
        # reuse the argparse namespace (or into diagnostics).
        for name in (
            "_original_input_path",
            "_original_input_paths",
            "_worker_input_path",
            "_source_spans",
        ):
            with contextlib.suppress(AttributeError):
                delattr(args, name)
