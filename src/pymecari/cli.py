"""Command line interface: ``pymecari`` (also ``python -m pymecari``).

pymecari is an unofficial, community-maintained binding for Google Mecari.

Subcommands:

* ``preprocess``: analyze a large text / JSONL / CSV / TSV file in order, with
  bounded memory, periodic checkpoints and ``--resume`` (see
  docs/DATASET_PREPROCESSING.md). It uses :meth:`pymecari.Analyzer.analyze_iter`,
  the same code as the Python API.
* ``analyze``: print the analysis of texts (arguments or stdin lines) as JSON lines.
* ``download``: download models into the cache (for offline / HPC use).
* ``info``: version, native library and cache information.
"""

from __future__ import annotations

import argparse
import contextlib
import csv
import hashlib
import io
import json
import os
import signal
import sqlite3
import sys
import threading
import time
from collections import deque
from collections.abc import Callable, Generator, Iterable, Iterator, Sequence
from pathlib import Path
from typing import IO, Any

from . import models
from ._markup import UserDictionary
from ._result_cache import ResultCache, text_key
from .analyzer import DEFAULT_BATCH_SIZE, Analyzer, usable_cpu_count
from .errors import AnalysisError, PymecariError
from .types import AnalysisResult

__all__ = ["main"]

FIELDS = ("pron", "moras", "accent", "phonemes", "prosody", "normalized", "tokens")
INPUT_FORMATS = ("txt", "jsonl", "csv", "tsv")
OUTPUT_FORMATS = ("jsonl", "csv", "tsv")
#: Format of ``<output>.ckpt.json`` (1: pymecari 0.2.x, refused when resuming).
CHECKPOINT_VERSION = 2
#: Format of ``<output>.meta.json``.
META_VERSION = 1

# --------------------------------------------------------------------------- input


def _detect_format(path: Path, fmt: str) -> str:
    if fmt != "auto":
        return fmt
    suffixes = [s.lower() for s in path.suffixes]
    for s in reversed(suffixes):
        if s in (".jsonl", ".ndjson"):
            return "jsonl"
        if s == ".csv":
            return "csv"
        if s == ".tsv":
            return "tsv"
    return "txt"


def _open_binary(path: Path) -> IO[bytes]:
    if str(path) == "-":
        return sys.stdin.buffer
    return open(path, "rb")


def _iter_txt(f: IO[bytes]) -> Iterator[tuple[Any, str]]:
    for raw in f:
        line = raw[:-1] if raw.endswith(b"\n") else raw
        line = line.removesuffix(b"\r")
        # Invalid UTF-8 becomes lone surrogates, which the analyzer reports per record.
        yield None, line.decode("utf-8", errors="surrogateescape")


def _iter_jsonl(f: IO[bytes], text_field: str) -> Iterator[tuple[Any, str]]:
    for lineno, raw in enumerate(f, 1):
        stripped = raw.strip()
        if not stripped:
            continue
        try:
            obj = json.loads(stripped)
        except json.JSONDecodeError as exc:
            raise _InputError(f"line {lineno}: invalid JSON: {exc}") from exc
        if not isinstance(obj, dict):
            raise _InputError(f"line {lineno}: expected a JSON object")
        text = obj.get(text_field)
        if not isinstance(text, str):
            raise _InputError(f"line {lineno}: field {text_field!r} is missing or not a string")
        yield obj, text


def _iter_delimited(
    f: IO[bytes], delimiter: str, text_field: str
) -> tuple[list[str], Iterator[tuple[Any, str]]]:
    text_io = io.TextIOWrapper(f, encoding="utf-8", errors="surrogateescape", newline="")
    reader = csv.reader(text_io, delimiter=delimiter)
    try:
        header = next(reader)
    except StopIteration:
        return [], iter(())
    if text_field not in header:
        raise _InputError(f"column {text_field!r} not in header {header}")
    col = header.index(text_field)

    def rows() -> Iterator[tuple[Any, str]]:
        for lineno, row in enumerate(reader, 2):
            if len(row) <= col:
                raise _InputError(f"row {lineno}: has no column {text_field!r}")
            yield row, row[col]

    return header, rows()


class _InputError(PymecariError):
    """Malformed input file."""


# --------------------------------------------------------------------------- output fields


def _field_values(
    result: AnalysisResult | str, fields: Sequence[str], options: dict[str, Any]
) -> dict[str, Any]:
    """Values of the requested fields (JSON-compatible)."""
    if isinstance(result, str):  # output="pron" fast path
        return {"pron": result}
    out: dict[str, Any] = {}
    for f in fields:
        if f == "pron":
            out["pron"] = result.pron
        elif f == "moras":
            out["moras"] = list(result.moras)
        elif f == "accent":
            out["accent_phrases"] = [
                {"pron": p.pron, "accent_type": p.accent_type, "mora_count": p.mora_count}
                for p in result.accent_phrases
            ]
        elif f == "phonemes":
            from .phonemes import to_phonemes  # noqa: PLC0415

            out["phonemes"] = list(to_phonemes(result))
        elif f == "prosody":
            from .phonemes import to_prosody_symbols  # noqa: PLC0415

            out["prosody"] = list(to_prosody_symbols(result, style=options["prosody_style"]))
        elif f == "normalized":
            out["normalized_text"] = result.normalized_text
        elif f == "tokens":
            out["tokens"] = [t.to_dict() for t in result.tokens]
    return out


def _output_keys(fields: Sequence[str]) -> list[str]:
    names = {"accent": "accent_phrases", "normalized": "normalized_text"}
    return [names.get(f, f) for f in fields]


def _cell(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, str):
        return value
    if isinstance(value, list) and all(isinstance(v, str) for v in value):
        return " ".join(value)
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


class _Writer:
    """Encodes output records to bytes (one line per record for JSONL)."""

    def __init__(
        self,
        fmt: str,
        in_fmt: str,
        in_header: list[str],
        keys: list[str],
        error_key: bool,
    ) -> None:
        self.fmt = fmt
        self.in_fmt = in_fmt
        self.keys = keys + (["error"] if error_key else [])
        self.in_header = in_header

    def header(self) -> bytes:
        if self.fmt == "jsonl":
            return b""
        cols = (self.in_header if self.in_fmt in ("csv", "tsv") else ["text"]) + self.keys
        return self._row(cols)

    def _row(self, cells: list[str]) -> bytes:
        buf = io.StringIO()
        csv.writer(buf, delimiter="," if self.fmt == "csv" else "\t", lineterminator="\n").writerow(
            cells
        )
        return buf.getvalue().encode("utf-8", errors="surrogateescape")

    def record(self, record: Any, text: str, values: dict[str, Any]) -> bytes:
        if self.fmt == "jsonl":
            if isinstance(record, dict):
                obj = dict(record)
            elif isinstance(record, list):
                obj = dict(zip(self.in_header, record, strict=False))
            else:
                obj = {"text": text}
            obj.update(values)
            line = json.dumps(obj, ensure_ascii=False, separators=(",", ":"))
            return line.encode("utf-8", errors="surrogateescape") + b"\n"
        if isinstance(record, list):
            base = list(record) + [""] * (len(self.in_header) - len(record))
        elif isinstance(record, dict):
            base = [_cell(record.get(k)) for k in self.in_header] if self.in_header else [text]
        else:
            base = [text]
        return self._row(base + [_cell(values.get(k)) for k in self.keys])


# --------------------------------------------------------------------------- checkpoint


def _checkpoint_path(output: Path) -> Path:
    return output.with_name(output.name + ".ckpt.json")


def _meta_path(output: Path) -> Path:
    return output.with_name(output.name + ".meta.json")


def _write_json_atomic(path: Path, data: dict[str, Any]) -> None:
    """Write ``data`` to ``path`` through a temporary file, fsync'ed, then renamed."""
    tmp = path.with_name(path.name + ".tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)
    _fsync_dir(path.parent)


def _fsync_dir(path: Path) -> None:
    """Make a rename in ``path`` durable (POSIX; a no-op where directories cannot be opened)."""
    try:
        fd = os.open(path, os.O_RDONLY)
    except OSError:
        return
    try:
        os.fsync(fd)
    except OSError:
        pass
    finally:
        os.close(fd)


class _CheckpointError(PymecariError):
    """A checkpoint that cannot be used to resume this run."""


_OLD_CHECKPOINT = (
    "{path} was written by pymecari 0.2.x or older (checkpoint format 1). That format "
    "does not record the model checksum or the pymecari / native library versions, so "
    "resuming could mix outputs of different versions. Finish the run with the pymecari "
    "version that started it, or delete the checkpoint and the output to start over"
)


def _load_checkpoint(path: Path) -> dict[str, Any]:
    """Read and validate a checkpoint (format :data:`CHECKPOINT_VERSION`)."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:  # ValueError: bad JSON or bad UTF-8
        raise _CheckpointError(f"cannot read {path}: {exc}") from exc
    if not isinstance(data, dict):
        raise _CheckpointError(f"{path} is not a pymecari checkpoint")
    version = data.get("checkpoint_version")
    settings = data.get("settings")
    if version is None and isinstance(settings, dict) and settings.get("version") == 1:
        raise _CheckpointError(_OLD_CHECKPOINT.format(path=path))
    if version != CHECKPOINT_VERSION:
        newer = isinstance(version, int) and version > CHECKPOINT_VERSION
        raise _CheckpointError(
            f"{path} has checkpoint format {version!r}"
            + (" (written by a newer pymecari)" if newer else "")
            + f"; this pymecari reads format {CHECKPOINT_VERSION}"
        )
    if not isinstance(settings, dict):
        raise _CheckpointError(f"{path} is damaged (no settings)")
    for key in ("records", "output_bytes", "errors"):
        value = data.get(key)
        if isinstance(value, bool) or not isinstance(value, int) or value < 0:
            raise _CheckpointError(f"{path} is damaged ({key} = {value!r})")
    return data


def _differences(old: Any, new: Any, prefix: str = "") -> list[str]:
    """Human-readable list of the values that differ between two settings dicts."""
    if isinstance(old, dict) and isinstance(new, dict):
        out: list[str] = []
        for key in sorted(set(old) | set(new), key=str):
            name = f"{prefix}.{key}" if prefix else str(key)
            out += _differences(old.get(key), new.get(key), name)
        return out
    return [] if old == new else [f"{prefix}: {old!r} -> {new!r}"]


# --------------------------------------------------------------------------- preprocess


def _load_user_dict(path: str | None) -> tuple[UserDictionary | None, str | None]:
    """The --user-dict file and its SHA-256 (part of the checkpoint fingerprint)."""
    if not path:
        return None, None
    data = Path(path).read_bytes()
    return UserDictionary.load(path), hashlib.sha256(data).hexdigest()


def _with_user_dict(
    analyzer: Analyzer,
    user_dict: UserDictionary | None,
    text: str,
    result: AnalysisResult | str | AnalysisError,
) -> AnalysisResult | str | AnalysisError:
    """Analyze ``text`` again with ``user_dict`` when one of its words occurs."""
    if user_dict is None or isinstance(result, AnalysisError) or not user_dict.find(text):
        return result
    try:
        forced = analyzer.analyze_with(text, dictionary=user_dict)
    except (ValueError, PymecariError) as exc:
        return AnalysisError(f"--user-dict: {exc}")
    return forced.pron if isinstance(result, str) else forced


def _file_sha256(path: str | Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _native_build_info() -> dict[str, Any] | None:
    from . import _native  # noqa: PLC0415

    try:
        return _native.build_info()
    except PymecariError:  # no native library (only with a stand-in analyzer, in tests)
        return None


def _native_abi_minor() -> int | None:
    from . import _native  # noqa: PLC0415

    try:
        return _native.abi_minor_version()
    except PymecariError:
        return None


def _package_version() -> str:
    from . import __version__  # noqa: PLC0415

    return __version__


def _model_identity(args: argparse.Namespace) -> dict[str, Any]:
    """Name, release and SHA-256 of the model the run uses (raises OSError / ValueError)."""
    if args.model_path:
        path = Path(args.model_path)
        if not path.is_file():
            raise OSError(f"model file not found: {path}")
        # The file's own checksum: replacing the file at the same path is detected.
        return {"name": None, "file": path.name, "release": None, "sha256": _file_sha256(path)}
    spec = models.resolve_model(args.model)  # cached models are verified against this
    if spec.kind != "analyzer":
        raise ValueError(f"{spec.name!r} is an auxiliary model, not an analysis model")
    return {"name": spec.name, "file": None, "release": models.MODEL_RELEASE, "sha256": spec.sha256}


def _input_identity(input_path: Path) -> dict[str, Any]:
    if str(input_path) == "-":
        return {"path": "-"}
    st = input_path.stat()
    return {"path": str(input_path.resolve()), "size": st.st_size, "mtime_ns": st.st_mtime_ns}


def _cache_settings(settings: dict[str, Any]) -> dict[str, Any]:
    """Everything the cached values depend on (the cache namespace; same as in 0.2.x)."""
    return {
        "cache_version": 1,
        "pymecari": settings["pymecari"],
        "native": settings["native"]["build"],
        "model_sha256": settings["model"]["sha256"],
        "fields": settings["output"]["fields"],
        "prosody_style": settings["output"]["prosody_style"],
        "user_dict_sha256": settings["user_dict_sha256"],
    }


#: One processed record: (record, text, analysis result or error, cached values, cache key).
_Item = tuple[Any, str, Any, "dict[str, Any] | None", "bytes | None"]


def _plain_source(
    analyzer: Analyzer, records: Iterable[tuple[Any, str]], **iter_args: Any
) -> Generator[_Item, None, None]:
    """Records with their analysis, through one order-preserving ``analyze_iter`` stream."""
    pending: deque[tuple[Any, str]] = deque()

    def texts() -> Iterator[str]:
        for rec, text in records:
            pending.append((rec, text))
            yield text

    stream = analyzer.analyze_iter(texts(), **iter_args)
    try:
        for raw in stream:
            rec, text = pending.popleft()
            yield rec, text, raw, None, None
    finally:
        close = getattr(stream, "close", None)
        if close is not None:
            close()


def _cached_source(
    analyzer: Analyzer,
    records: Iterable[tuple[Any, str]],
    cache: ResultCache,
    chunk_size: int,
    **iter_args: Any,
) -> Generator[_Item, None, None]:
    """Like :func:`_plain_source`, analyzing only texts the cache does not have.

    Works on chunks of ``chunk_size`` records, so memory stays bounded however long
    a run of cache hits is.
    """
    it = iter(records)
    while True:
        chunk = [r for _, r in zip(range(chunk_size), it, strict=False)]
        if not chunk:
            return
        keys = [text_key(text) for _, text in chunk]
        found = cache.get_many(keys)
        misses = [text for (_, text), key in zip(chunk, keys, strict=True) if key not in found]
        cache.count(len(chunk) - len(misses), len(misses))
        stream = analyzer.analyze_iter(misses, **iter_args) if misses else iter(())
        try:
            for (rec, text), key in zip(chunk, keys, strict=True):
                hit = found.get(key)
                if hit is not None:
                    yield rec, text, None, hit, key
                else:
                    yield rec, text, next(stream), None, key
        finally:
            close = getattr(stream, "close", None)
            if close is not None:
                close()


def _preprocess_settings(
    args: argparse.Namespace,
    in_fmt: str,
    out_fmt: str,
    fields: list[str],
    user_dict_sha256: str | None,
) -> dict[str, Any]:
    """Everything the output depends on. A checkpoint resumes only with equal settings.

    Raises ``OSError`` / ``ValueError`` for a missing input or model file or an
    unknown model name.
    """
    return {
        "checkpoint_version": CHECKPOINT_VERSION,
        "input": {
            **_input_identity(Path(args.input)),
            "format": in_fmt,
            "text_field": args.text_field,
        },
        "output": {
            "format": out_fmt,
            "fields": fields,
            "prosody_style": args.prosody_style,
            "on_error": args.on_error,
        },
        "model": _model_identity(args),
        "user_dict_sha256": user_dict_sha256,
        "pymecari": _package_version(),
        "native": {"build": _native_build_info(), "abi_minor_version": _native_abi_minor()},
    }


#: Most setting differences listed when a checkpoint is refused.
_SHOWN_DIFFERENCES = 12


def _resume_point(
    ckpt_path: Path, settings: dict[str, Any], limit: int | None
) -> dict[str, Any] | None:
    """The checkpoint to resume from, or ``None`` when the run is already complete.

    Raises :class:`_CheckpointError` when the checkpoint is damaged, old, or was
    written with other settings (input file, model, library versions, options).
    """
    ckpt = _load_checkpoint(ckpt_path)
    changed = _differences(ckpt["settings"], settings)
    if changed:
        shown = "\n  ".join(changed[:_SHOWN_DIFFERENCES])
        if len(changed) > _SHOWN_DIFFERENCES:
            shown += "\n  ..."
        raise _CheckpointError(
            f"{ckpt_path} was written for a different input file, model, library version "
            f"or options:\n  {shown}\n"
            "rerun with the same ones, or delete the checkpoint and the output to start over"
        )
    records = int(ckpt["records"])
    if limit is not None and limit < records:
        raise _CheckpointError(
            f"--limit {limit} is smaller than the {records:,} records already processed"
        )
    if ckpt.get("complete") is True and (
        ckpt.get("input_exhausted") is True or (limit is not None and limit <= records)
    ):
        return None
    return ckpt


def _cmd_preprocess(args: argparse.Namespace) -> int:  # noqa: PLR0911, PLR0912, PLR0915
    input_path = Path(args.input)
    output = Path(args.output)
    in_fmt = _detect_format(input_path, args.format)
    out_fmt = args.output_format or (in_fmt if in_fmt in ("csv", "tsv") else "jsonl")
    fields = [f.strip() for f in args.fields.split(",") if f.strip()]
    bad = [f for f in fields if f not in FIELDS]
    if bad or not fields:
        _err(f"unknown --fields {bad}; choose from {', '.join(FIELDS)}")
        return 2
    if str(input_path) == "-" and args.resume:
        _err("--resume needs a file input, not stdin")
        return 2
    try:
        user_dict, user_dict_sha256 = _load_user_dict(args.user_dict)
    except (OSError, ValueError) as exc:
        _err(f"--user-dict: {exc}")
        return 2
    try:
        settings = _preprocess_settings(args, in_fmt, out_fmt, fields, user_dict_sha256)
    except (OSError, ValueError) as exc:
        _err(str(exc))
        return 2

    is_file = str(output) != "-"
    ckpt_path = _checkpoint_path(output)
    meta_path = _meta_path(output)
    skip = 0
    errors = 0
    truncate_to: int | None = None
    if args.resume and ckpt_path.exists():
        try:
            ckpt = _resume_point(ckpt_path, settings, args.limit)
        except _CheckpointError as exc:
            _err(str(exc))
            return 2
        if ckpt is None:
            _info(f"{output} is already complete (see {ckpt_path})")
            return 0
        skip = int(ckpt["records"])
        errors = int(ckpt["errors"])
        truncate_to = int(ckpt["output_bytes"])
        if not output.exists() or output.stat().st_size < truncate_to:
            _err(f"{output} is shorter than its checkpoint; delete both to start over")
            return 2
    elif output.exists() and is_file and not args.overwrite:
        hint = " (or --resume to continue)" if ckpt_path.exists() else ""
        _err(f"{output} exists; use --overwrite{hint}")
        return 2

    analyzer = Analyzer(args.model, model_path=args.model_path, offline=args.offline)
    if "prosody" in fields and not analyzer.model_info.has_pitch_accent:
        _err("--fields prosody needs a *_pitch model")
        analyzer.close()
        return 2
    cache: ResultCache | None = None
    if args.cache:
        try:
            cache = ResultCache(args.cache, _cache_settings(settings))
        except (OSError, sqlite3.Error) as exc:
            _err(f"--cache {args.cache}: {exc}")
            analyzer.close()
            return 2
    num_threads = args.threads or None
    pron_only = fields == ["pron"]
    if is_file:
        # A stale checkpoint or metadata file of an earlier run must not outlive this one.
        if truncate_to is None:
            ckpt_path.unlink(missing_ok=True)
        meta_path.unlink(missing_ok=True)

    f_in = _open_binary(input_path)
    try:
        header: list[str] = []
        if in_fmt == "txt":
            records: Iterator[tuple[Any, str]] = _iter_txt(f_in)
        elif in_fmt == "jsonl":
            records = _iter_jsonl(f_in, args.text_field)
        else:
            header, records = _iter_delimited(
                f_in, "," if in_fmt == "csv" else "\t", args.text_field
            )
        for _ in range(skip):
            if next(records, None) is None:
                _err("the input has fewer records than the checkpoint")
                return 2
        if args.limit is not None:
            import itertools  # noqa: PLC0415

            records = itertools.islice(records, max(0, args.limit - skip))

        writer = _Writer(out_fmt, in_fmt, header, _output_keys(fields), args.on_error == "record")
        if not is_file:
            f_out: IO[bytes] = sys.stdout.buffer
            out_bytes = 0
        elif truncate_to is not None:
            f_out = open(output, "r+b")  # noqa: SIM115
            f_out.truncate(truncate_to)
            f_out.seek(truncate_to)
            out_bytes = truncate_to
        else:
            output.parent.mkdir(parents=True, exist_ok=True)
            f_out = open(output, "wb")  # noqa: SIM115
            out_bytes = 0
        if out_bytes == 0:
            h = writer.header()
            f_out.write(h)
            out_bytes += len(h)

        done = skip
        written_since_ckpt = 0
        t0 = last_report = time.monotonic()

        def checkpoint(complete: bool = False, input_exhausted: bool = False) -> None:
            if cache is not None:
                cache.flush()  # before the checkpoint, so resumed runs find these entries
            if not is_file:
                return
            f_out.flush()
            os.fsync(f_out.fileno())
            _write_json_atomic(
                ckpt_path,
                {
                    "checkpoint_version": CHECKPOINT_VERSION,
                    "settings": settings,
                    "records": done,
                    "output_bytes": out_bytes,
                    "errors": errors,
                    "limit": args.limit,
                    "complete": complete,
                    "input_exhausted": input_exhausted,
                    "updated": _utc_now(),
                },
            )

        iter_args: dict[str, Any] = {
            "num_threads": num_threads,
            "batch_size": args.batch_size,
            "output": "pron" if pron_only else "result",
            "on_error": "return",
        }
        stream = (
            _cached_source(analyzer, records, cache, max(args.batch_size, 1) * 8, **iter_args)
            if cache is not None
            else _plain_source(analyzer, records, **iter_args)
        )
        try:
            for rec, text, raw_result, cached, key in stream:
                if cached is not None:
                    values: dict[str, Any] = cached
                    data = writer.record(rec, text, values)
                    f_out.write(data)
                    out_bytes += len(data)
                    done += 1
                    written_since_ckpt += 1
                    if written_since_ckpt >= args.checkpoint_every:
                        checkpoint()
                        written_since_ckpt = 0
                    continue
                result = _with_user_dict(analyzer, user_dict, text, raw_result)
                if isinstance(result, AnalysisError):
                    errors += 1
                    if args.on_error == "fail":
                        checkpoint()
                        _err(f"record {done + 1}: {result}")
                        return 1
                    if args.on_error == "skip":
                        done += 1
                        continue
                    values = {"error": str(result)}
                else:
                    values = _field_values(result, fields, settings["output"])
                    if cache is not None and key is not None:
                        cache.put(key, values)
                data = writer.record(rec, text, values)
                f_out.write(data)
                out_bytes += len(data)
                done += 1
                written_since_ckpt += 1
                if written_since_ckpt >= args.checkpoint_every:
                    checkpoint()
                    written_since_ckpt = 0
                if args.progress:
                    now = time.monotonic()
                    if now - last_report >= args.progress:
                        rate = (done - skip) / (now - t0)
                        _info(f"{done:,} records ({rate:,.0f}/s, {errors} errors)")
                        last_report = now
        except KeyboardInterrupt as exc:
            stream.close()
            checkpoint()
            _info(f"interrupted after {done:,} records; rerun with --resume to continue")
            return 143 if isinstance(exc, _Terminated) else 130
        input_exhausted = args.limit is None or done < args.limit
        checkpoint(complete=True, input_exhausted=input_exhausted)
        if is_file:
            f_out.close()
            if args.meta:
                _write_json_atomic(
                    meta_path,
                    {
                        "pymecari_preprocess_meta": META_VERSION,
                        "output": str(output.resolve()),
                        "records": done,
                        "errors": errors,
                        "limit": args.limit,
                        "input_exhausted": input_exhausted,
                        "settings": settings,
                        "finished": _utc_now(),
                    },
                )
            if not args.keep_checkpoint:
                ckpt_path.unlink(missing_ok=True)
        elapsed = time.monotonic() - t0
        rate = (done - skip) / elapsed if elapsed > 0 else 0.0
        _info(f"done: {done:,} records, {errors} errors, {elapsed:.1f} s ({rate:,.0f} records/s)")
        if cache is not None:
            _info(f"cache: {cache.hits:,} hits, {cache.misses:,} misses ({cache.path})")
        return 0
    except _InputError as exc:
        _err(f"{input_path}: {exc}")
        return 2
    finally:
        if f_in is not sys.stdin.buffer:
            f_in.close()
        if cache is not None:
            cache.close()
        analyzer.close()


def _utc_now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


# --------------------------------------------------------------------------- other commands


def _cmd_analyze(args: argparse.Namespace) -> int:
    texts: Sequence[str] | Iterator[str] = args.text or (line.rstrip("\r\n") for line in sys.stdin)
    try:
        user_dict, _ = _load_user_dict(args.user_dict)
    except (OSError, ValueError) as exc:
        _err(f"--user-dict: {exc}")
        return 2
    with Analyzer(args.model, model_path=args.model_path, offline=args.offline) as analyzer:
        fields = [f.strip() for f in args.fields.split(",") if f.strip()]
        bad = [f for f in fields if f not in (*FIELDS, "full")]
        if bad:
            _err(f"unknown --fields {bad}")
            return 2
        for r in analyzer.analyze_iter(texts, num_threads=args.threads or None):
            if user_dict is not None and user_dict.find(r.text):
                r = analyzer.analyze_with(r.text, dictionary=user_dict)  # noqa: PLW2901
            obj = (
                r.to_dict()
                if fields == ["full"]
                else {"text": r.text, **_field_values(r, fields, {"prosody_style": "piper-plus"})}
            )
            sys.stdout.write(json.dumps(obj, ensure_ascii=False) + "\n")
    return 0


def _cmd_download(args: argparse.Namespace) -> int:
    names = args.models or list(models.MODELS)
    for name in names:
        path = models.download_model(name, progress=not args.quiet)
        _info(f"{name}: {path}")
    return 0


def _cmd_info(args: argparse.Namespace) -> int:
    from . import __version__, _native  # noqa: PLC0415

    info: dict[str, Any] = {
        "pymecari": __version__,
        "python": sys.version.split()[0],
        "cache_dir": str(models.cache_dir()),
        "usable_cpus": usable_cpu_count(),
    }
    try:
        info["native"] = _native.build_info()
        info["abi_minor_version"] = _native.abi_minor_version()
    except PymecariError as exc:
        info["native_error"] = str(exc)
    cached = {}
    for name in (*models.MODELS, *models.AUX_MODELS):
        try:
            cached[name] = (
                str(models.model_path(name)) if models.model_path(name).exists() else None
            )
        except PymecariError:
            cached[name] = None
    info["models"] = cached
    sys.stdout.write(json.dumps(info, ensure_ascii=False, indent=2) + "\n")
    return 0


# --------------------------------------------------------------------------- main


def _err(msg: str) -> None:
    sys.stderr.write(f"pymecari: error: {msg}\n")


def _info(msg: str) -> None:
    sys.stderr.write(f"pymecari: {msg}\n")


def _add_model_args(p: argparse.ArgumentParser) -> None:
    p.add_argument(
        "--user-dict",
        default=None,
        metavar="TSV",
        help="user dictionary: surface<TAB>pron[<TAB>accent_type] per line (UTF-8)",
    )
    p.add_argument("-m", "--model", default="prons_pitch", help="model name (default: prons_pitch)")
    p.add_argument("--model-path", default=None, help="use this model file instead of the cache")
    p.add_argument(
        "--offline",
        action="store_const",
        const=True,
        default=None,
        help="never download (same as PYMECARI_OFFLINE=1)",
    )
    p.add_argument(
        "-t", "--threads", type=int, default=0, help="threads (default: usable CPUs, max 32)"
    )


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(
        prog="pymecari",
        description="Unofficial command line tool for Google Mecari (via pymecari).",
    )
    sub = ap.add_subparsers(dest="command", required=True)

    p = sub.add_parser("preprocess", help="analyze a large file in order, with resume")
    p.add_argument("input", help="input file (txt: one text per line; jsonl; csv; tsv) or -")
    p.add_argument("-o", "--output", required=True, help="output file or - for stdout")
    p.add_argument("--format", choices=("auto", *INPUT_FORMATS), default="auto")
    p.add_argument("--output-format", choices=OUTPUT_FORMATS, default=None)
    p.add_argument("--text-field", default="text", help="JSONL key / CSV column with the text")
    p.add_argument(
        "--fields",
        default="pron",
        help=f"comma-separated output fields: {', '.join(FIELDS)} (default: pron)",
    )
    p.add_argument("--prosody-style", default="piper-plus", choices=("piper-plus", "espnet"))
    p.add_argument("--batch-size", type=int, default=DEFAULT_BATCH_SIZE)
    p.add_argument("--checkpoint-every", type=int, default=10_000, help="records per checkpoint")
    p.add_argument("--resume", action="store_true", help="continue from the checkpoint")
    p.add_argument("--overwrite", action="store_true", help="replace an existing output")
    p.add_argument("--keep-checkpoint", action="store_true", help="keep the checkpoint when done")
    p.add_argument(
        "--no-meta",
        dest="meta",
        action="store_false",
        help="do not write <output>.meta.json (model, versions and options of the run)",
    )
    p.add_argument(
        "--on-error",
        choices=("fail", "skip", "record"),
        default="fail",
        help="per-record analysis errors: stop, drop the record, or write it with an error field",
    )
    p.add_argument("--limit", type=int, default=None, help="process at most N records")
    p.add_argument(
        "--cache",
        default=None,
        metavar="FILE",
        help="SQLite cache of processed texts: reuse results of texts seen before "
        "(same model, fields and options); created if missing",
    )
    p.add_argument(
        "--progress", type=float, default=0, metavar="SEC", help="report progress every SEC s"
    )
    _add_model_args(p)
    p.set_defaults(func=_cmd_preprocess)

    p = sub.add_parser("analyze", help="analyze texts (arguments or stdin) to JSON lines")
    p.add_argument("text", nargs="*")
    p.add_argument("--fields", default="full", help="'full' (default) or fields as in preprocess")
    _add_model_args(p)
    p.set_defaults(func=_cmd_analyze)

    p = sub.add_parser("download", help="download models into the cache")
    p.add_argument(
        "models",
        nargs="*",
        help="model names (default: every model in pymecari.MODELS, tenji included)",
    )
    p.add_argument("-q", "--quiet", action="store_true")
    p.set_defaults(func=_cmd_download)

    p = sub.add_parser("info", help="show version, native library and cache information")
    p.set_defaults(func=_cmd_info)
    return ap


class _Terminated(KeyboardInterrupt):
    """SIGTERM (e.g. a batch scheduler's time limit), handled like Ctrl+C."""


def _raise_terminated(signum: int, frame: object) -> None:
    raise _Terminated


@contextlib.contextmanager
def _sigterm_as_interrupt() -> Iterator[None]:
    """Turn SIGTERM into ``_Terminated`` while preprocess runs (main thread only)."""
    old: Any = None
    installed = False
    if threading.current_thread() is threading.main_thread():
        try:
            old = signal.signal(signal.SIGTERM, _raise_terminated)
            installed = True
        except (ValueError, OSError, AttributeError):
            installed = False
    try:
        yield
    finally:
        if installed:
            signal.signal(signal.SIGTERM, old)


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    for name in ("threads", "batch_size", "checkpoint_every"):
        value = getattr(args, name, None)
        if value is not None and value < (0 if name == "threads" else 1):
            _err(f"--{name.replace('_', '-')} must be positive")
            return 2
    func: Callable[[argparse.Namespace], int] = args.func
    try:
        if func is _cmd_preprocess:
            with _sigterm_as_interrupt():
                return func(args)
        return func(args)
    except PymecariError as exc:
        _err(str(exc))
        return 1
    except KeyboardInterrupt as exc:  # before any output (e.g. while loading the model)
        _err("interrupted")
        return 143 if isinstance(exc, _Terminated) else 130
    except BrokenPipeError:  # e.g. `pymecari analyze ... | head`
        with contextlib.suppress(OSError):
            sys.stdout.close()
        return 0


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
