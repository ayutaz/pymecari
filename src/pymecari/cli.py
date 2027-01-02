"""Command line interface: ``pymecari`` (also ``python -m pymecari``).

pymecari is an unofficial, community-maintained binding for Google Mecari.

Subcommands:

* ``preprocess``: analyze a large text / JSONL / CSV / TSV (gzip / zstd / XZ compressed
  too), Parquet or Arrow IPC file in order, with bounded memory, periodic
  checkpoints and ``--resume`` (see
  docs/DATASET_PREPROCESSING.md). It uses :meth:`pymecari.Analyzer.analyze_iter`,
  the same code as the Python API.
* ``analyze``: print the analysis of texts (arguments or stdin lines) as JSON lines.
* ``tenji``: convert Japanese text, kana, and Unicode braille as JSON lines.
* ``download``: download models into the cache (for offline / HPC use).
* ``info``: version, native library and cache information.
"""

from __future__ import annotations

import argparse
import base64
import contextlib
import csv
import gzip
import hashlib
import importlib
import io
import itertools
import json
import lzma
import os
import re
import signal
import sqlite3
import sys
import tempfile
import threading
import time
import zlib
from bisect import bisect_left
from collections import Counter, deque
from collections.abc import Callable, Generator, Iterable, Iterator, Sequence
from dataclasses import asdict
from pathlib import Path
from typing import IO, Any, Literal, cast

from . import _arrow_io, _cache_cli, _cpu, _diagnostics, _memory, models, profiles
from ._compression import open_xz
from ._context import ContextDictionary
from ._input_set import InputSetError, expand_inputs, identities
from ._markup import UserDictionary
from ._result_cache import ResultCache, text_key
from ._tenji_preprocess import TenjiPreprocessAnalyzer
from .analyzer import (
    DEFAULT_BATCH_SIZE,
    Analyzer,
    _normalize_selected_fields,
    _select_result_fields,
    usable_cpu_count,
)
from .errors import AnalysisError, PymecariError
from .tenji import TenjiConverter, TenjiResult, kana_to_tenji, tenji_to_hiragana
from .types import AnalysisResult, ReadingOverride

__all__ = ["main"]

REVERSE_FIELDS = frozenset({"tenji_hiragana", "tenji_hiragana_edits"})
FIELDS = (
    "pron",
    "moras",
    "accent",
    "phonemes",
    "prosody",
    "normalized",
    "tokens",
    "tenji_kana",
    "tenji",
    "tenji_kana_edits",
    "tenji_edits",
    "tenji_hiragana",
    "tenji_hiragana_edits",
)
INPUT_FORMATS = ("txt", "jsonl", "csv", "tsv", "parquet", "arrow")
OUTPUT_FORMATS = ("jsonl", "csv", "tsv", "parquet", "arrow")
#: Compression of text input (Parquet and Arrow files compress internally).
COMPRESSIONS = ("auto", "none", "gzip", "zstd", "xz")
#: Default rows per Parquet row group / Arrow record batch of the output.
DEFAULT_ROW_GROUP_SIZE = 10_000
#: Format of ``<output>.ckpt.json`` (1: pymecari 0.2.x, refused when resuming).
CHECKPOINT_VERSION = 2
#: Format of ``<output>.meta.json``.
META_VERSION = 1

# --------------------------------------------------------------------------- input


_SUFFIX_FORMATS = {
    ".jsonl": "jsonl",
    ".ndjson": "jsonl",
    ".csv": "csv",
    ".tsv": "tsv",
    ".parquet": "parquet",
    ".pq": "parquet",
    ".arrow": "arrow",
    ".feather": "arrow",
    ".ipc": "arrow",
    ".arrows": "arrow",  # Arrow IPC stream (input only)
}
_COMPRESSED_SUFFIXES = (".gz", ".gzip", ".zst", ".zstd", ".bz2", ".xz")


def _detect_format(path: Path, fmt: str) -> str:
    """The input format: ``fmt``, or from the file name (``in.jsonl.gz`` is JSONL)."""
    if fmt != "auto":
        return fmt
    for s in reversed([s.lower() for s in path.suffixes]):
        if s in _SUFFIX_FORMATS:
            return _SUFFIX_FORMATS[s]
    return "txt"


def _detect_output_format(output: Path, in_fmt: str) -> str:
    """Output format from the output's last suffix, else the input's (CSV, TSV, Arrow) or JSONL."""
    found = _SUFFIX_FORMATS.get(output.suffix.lower())
    if found is not None and found in OUTPUT_FORMATS and output.suffix.lower() != ".arrows":
        return found
    return in_fmt if in_fmt in ("csv", "tsv", "parquet", "arrow") else "jsonl"


_GZIP_MAGIC = b"\x1f\x8b"
_ZSTD_MAGIC = b"\x28\xb5\x2f\xfd"
_XZ_MAGIC = b"\xfd7zXZ\x00"


def _detect_compression(path: Path, compression: str) -> str:
    """``compression``, or from the first bytes of the input (``auto``).

    gzip, XZ and zstd start with bytes that valid UTF-8 text cannot start with.
    """
    if compression != "auto":
        return compression
    try:
        if str(path) == "-":
            peek = getattr(sys.stdin.buffer, "peek", None)
            head = peek(6)[:6] if peek is not None else b""
        else:
            with open(path, "rb") as f:
                head = f.read(6)
    except (OSError, ValueError, AttributeError):  # reported when the input is opened
        return "none"
    if head.startswith(_GZIP_MAGIC):
        return "gzip"
    if head.startswith(_ZSTD_MAGIC):
        return "zstd"
    if head.startswith(_XZ_MAGIC):
        return "xz"
    return "none"


def _zstd_reader(raw: IO[bytes]) -> IO[bytes]:
    """A zstd decompressor: ``compression.zstd`` (Python 3.14+), else ``zstandard``."""
    try:
        zstd: Any = importlib.import_module("compression.zstd")
    except ImportError:
        pass
    else:
        return cast(IO[bytes], zstd.ZstdFile(raw, "rb"))
    try:
        zstandard: Any = importlib.import_module("zstandard")
    except ImportError:
        raise _InputError(
            "zstd input needs Python 3.14 or later, or the zstandard package: "
            'pip install "pymecari[zstd]"'
        ) from None
    stream = zstandard.ZstdDecompressor().stream_reader(raw, read_across_frames=True)
    return cast(IO[bytes], io.BufferedReader(stream))


def _open_binary(path: Path, compression: str, stack: contextlib.ExitStack) -> IO[bytes]:
    """The input as decompressed bytes; files are closed by ``stack``."""
    raw: IO[bytes] = (
        sys.stdin.buffer if str(path) == "-" else stack.enter_context(open(path, "rb"))  # noqa: SIM115
    )
    if compression == "gzip":
        return cast(IO[bytes], stack.enter_context(gzip.GzipFile(fileobj=raw, mode="rb")))
    if compression == "zstd":
        return stack.enter_context(_zstd_reader(raw))
    if compression == "xz":
        return stack.enter_context(open_xz(raw))
    return raw


def _decompression_errors() -> tuple[type[BaseException], ...]:
    """Exceptions of a damaged compressed input (zstd ones only once a reader exists)."""
    errors: list[type[BaseException]] = [gzip.BadGzipFile, zlib.error, lzma.LZMAError, EOFError]
    for module, name in (("compression.zstd", "ZstdError"), ("zstandard", "ZstdError")):
        error = getattr(sys.modules.get(module), name, None)
        if isinstance(error, type) and issubclass(error, BaseException):
            errors.append(error)
    return tuple(errors)


class _InputError(PymecariError):
    """Malformed input file."""


#: Malformed records reported one by one with --on-input-error skip (the rest are counted).
_REPORTED_INPUT_ERRORS = 10


class _InputErrors:
    """What happens to a malformed input record (``--on-input-error``).

    ``fail`` raises :class:`_InputError`; ``skip`` drops the record, reports the
    first few on stderr and counts them. Records dropped while a resumed run skips
    the part already processed were counted by the earlier run (``replaying``).
    """

    def __init__(self, policy: str) -> None:
        self.policy = policy
        self.count = 0
        self.replaying = False
        self.location: Callable[[str], str] | None = None

    def __call__(self, where: str, message: str) -> None:
        if self.location is not None:
            where = self.location(where)
        if self.policy == "fail":
            raise _InputError(f"{where}: {message}")
        if self.replaying:
            return
        self.count += 1
        if self.count <= _REPORTED_INPUT_ERRORS:
            _info(f"skipped malformed input ({where}): {message}")
            if self.count == _REPORTED_INPUT_ERRORS:
                _info("further malformed input records are skipped without a message")


def _source_location(spans: list[tuple[int, int]], offset: int, *, columnar: bool) -> str:
    """Identify the original input by ordinal, without embedding paths or text."""
    # Inclusive ends permit empty files, even when several are adjacent.
    index = bisect_left(spans, (offset,))
    position = offset - spans[index][1]
    unit = "row" if columnar else "staged byte end"
    return f"input {index + 1}, {unit} {position}"


def _failed_records(
    records: Iterator[tuple[Any, str]], header: list[str], fmt: str
) -> Iterator[tuple[Any, str]]:
    """Select failures before batching, cache lookup and checkpoint replay."""
    column = header.index("error") if fmt != "jsonl" else -1
    for record, text in records:
        if isinstance(record, _arrow_io.Row):
            error = record.holder.batch.column(column)[record.index].as_py()
        elif isinstance(record, list):
            error = record[column]
        else:
            error = record.get("error")
        if error is not None and not isinstance(error, str):
            raise _InputError("--retry-errors expects a string or null in error")
        if error:
            yield record, text


class _LineCounter:
    """Lines of a binary input, counting the bytes and lines read so far.

    ``offset`` / ``lines`` are the input stream position after the last line handed
    out: read right after a record is yielded, they are where the next one starts.
    A checkpoint stores them, so ``--resume`` seeks there instead of re-reading.
    """

    __slots__ = ("_f", "lines", "offset")

    def __init__(self, f: Iterable[bytes], offset: int = 0, lines: int = 0) -> None:
        self._f = f
        self.offset = offset
        self.lines = lines

    def __iter__(self) -> Iterator[bytes]:
        for line in self._f:
            self.offset += len(line)
            self.lines += 1
            yield line


#: A lone CR ends a line for the csv module (the input is read with newline="").
_LONE_CR = re.compile(rb"(?<=\r)(?=[^\n])")


class _CsvLines:
    """Lines of a binary file as ``csv`` reads them in ``preprocess``, with byte offsets.

    The same lines as ``TextIOWrapper(newline="")`` gives (ending with ``\\r\\n``,
    ``\\r`` or ``\\n``). ``offset`` is the byte offset after the last line returned,
    so after ``next(reader)`` it is where the next record starts. ``lines`` is set by
    the reader of the records (the line number of the record's last line).
    """

    def __init__(self, f: IO[bytes]) -> None:
        self._f = f
        self._pending: deque[bytes] = deque()
        self.offset = 0
        self.lines = 0

    def __iter__(self) -> _CsvLines:
        return self

    def __next__(self) -> str:
        if self._pending:
            piece = self._pending.popleft()
        else:
            piece = self._f.readline()
            if not piece:
                raise StopIteration
            cr = piece.find(b"\r")
            if cr >= 0 and not (cr == len(piece) - 2 and piece.endswith(b"\n")):
                self._pending.extend(_LONE_CR.split(piece))
                piece = self._pending.popleft()
        self.offset += len(piece)
        return piece.decode("utf-8", errors="surrogateescape")


def _csv_header_end(f: IO[bytes], delimiter: str) -> int:
    """The byte offset where the records of a CSV/TSV file start (after its header)."""
    lines = _CsvLines(f)
    with contextlib.suppress(StopIteration, csv.Error):  # reported when the input is read
        next(csv.reader(lines, delimiter=delimiter))
    return lines.offset


def _bounded_texts(records: Iterable[tuple[Any, str]], maximum: int) -> Iterator[tuple[Any, str]]:
    """Reject oversized decoded text before cache lookup or native inference.

    This is not a bound on parser/Arrow buffers or on other columns. Always stop:
    silently dropping a row here would break the reader's checkpoint accounting.
    """
    for record, text in records:
        if len(text) > maximum:
            raise _InputError(
                f"text has {len(text):,} characters, exceeding --max-text-chars {maximum:,}"
            )
        yield record, text


def _iter_txt(f: Iterable[bytes]) -> Iterator[tuple[Any, str]]:
    for raw in f:
        line = raw[:-1] if raw.endswith(b"\n") else raw
        line = line.removesuffix(b"\r")
        # Invalid UTF-8 becomes lone surrogates, which the analyzer reports per record.
        yield None, line.decode("utf-8", errors="surrogateescape")


def _iter_jsonl(
    f: Iterable[bytes],
    text_field: str,
    bad: _InputErrors,
    check: Callable[[dict[str, Any]], str | None] | None = None,
    first_line: int = 1,
) -> Iterator[tuple[Any, str]]:
    for lineno, raw in enumerate(f, first_line):
        stripped = raw.strip()
        if not stripped:
            continue
        try:
            # Invalid UTF-8 becomes lone surrogates (an analysis error for that record,
            # as in text input); the output writes the original bytes back.
            obj = json.loads(stripped.decode("utf-8", errors="surrogateescape"))
        except json.JSONDecodeError as exc:
            bad(f"line {lineno}", f"invalid JSON: {exc}")
            continue
        if not isinstance(obj, dict):
            bad(f"line {lineno}", "expected a JSON object")
            continue
        text = obj.get(text_field)
        if not isinstance(text, str):
            what = (
                "missing"
                if text_field not in obj
                else "null"
                if text is None
                else f"a {type(text).__name__}, not a string"
            )
            bad(f"line {lineno}", f"field {text_field!r} is {what}")
            continue
        if check is not None:
            problem = check(obj)
            if problem is not None:
                bad(f"line {lineno}", problem)
                continue
        yield obj, text


def _iter_delimited(  # noqa: PLR0913
    f: IO[bytes],
    delimiter: str,
    text_field: str,
    bad: _InputErrors,
    *,
    lines: _CsvLines | None = None,
    resume_at: tuple[int, int] | None = None,
) -> tuple[list[str], Iterator[tuple[Any, str]]]:
    """``(header, records)``; ``lines`` (reading ``f``) tracks the input position.

    ``resume_at``: ``(offset, line)`` of the record that follows the header in ``f``
    (``f`` holds the header and then the input from ``offset``, see ``--resume``).
    """
    if lines is None:
        lines = _CsvLines(f)
    reader = csv.reader(lines, delimiter=delimiter)
    try:
        header = next(reader)
    except StopIteration:
        return [], iter(())
    except csv.Error as exc:
        raise _InputError(f"line {reader.line_num}: {exc}") from exc
    # Line numbers in messages count from the start of the input, also after a seek.
    base = 0
    if resume_at is not None:
        base = resume_at[1] - reader.line_num
        lines.offset = resume_at[0]
    track = lines
    if text_field not in header:
        raise _InputError(f"column {text_field!r} not in header {header}")
    if header.count(text_field) > 1:
        raise _InputError(f"column {text_field!r} appears more than once in the header")
    col = header.index(text_field)
    width = len(header)

    def rows() -> Iterator[tuple[Any, str]]:
        while True:
            try:
                row = next(reader)
            except StopIteration:
                return
            except csv.Error as exc:
                # The quoting is broken (or a field is over csv.field_size_limit()): the rows
                # after it cannot be trusted, so this always stops the run.
                raise _InputError(f"line {base + reader.line_num}: {exc}") from exc
            line = base + reader.line_num
            track.lines = line
            if not row:  # a blank line
                if width != 1:
                    continue
                row = [""]  # one column: an empty text, as in text input
            if len(row) > width:
                bad(f"line {line}", f"{len(row)} columns, the header has {width}")
                continue
            if len(row) <= col:
                bad(f"line {line}", f"no column {text_field!r}")
                continue
            yield row, row[col]

    return header, rows()


# --------------------------------------------------------------------------- output fields


def _field_values(
    result: AnalysisResult | str, fields: Sequence[str], options: dict[str, Any]
) -> dict[str, Any]:
    """Values of the requested fields (JSON-compatible)."""
    if hasattr(result, "kana") and hasattr(result, "braille"):
        tenji_result = cast(Any, result)
        out: dict[str, Any] = {}
        kana = tenji_result.kana
        braille = tenji_result.braille
        hiragana = getattr(tenji_result, "hiragana", None)
        if "tenji_kana" in fields and kana is not None:
            out["tenji_kana"] = kana.output
        if "tenji" in fields and braille is not None:
            out["tenji"] = braille.output
        if "tenji_kana_edits" in fields and kana is not None:
            out["tenji_kana_edits"] = _tenji_edits(kana)
        if "tenji_edits" in fields and braille is not None:
            out["tenji_edits"] = _tenji_edits(braille)
        if "tenji_hiragana" in fields and hiragana is not None:
            out["tenji_hiragana"] = hiragana.output
        if "tenji_hiragana_edits" in fields and hiragana is not None:
            out["tenji_hiragana_edits"] = _tenji_edits(hiragana)
        return out
    if isinstance(result, str):  # output="pron" fast path
        return {"pron": result}
    selected = _normalize_selected_fields(fields)
    return _select_result_fields(result, selected, prosody_style=options["prosody_style"])


def _tenji_edits(result: TenjiResult) -> list[dict[str, Any]]:
    return [
        {
            "source_byte_start": span.source_byte_start,
            "source_byte_end": span.source_byte_end,
            "destination_byte_start": span.destination_byte_start,
            "destination_byte_end": span.destination_byte_end,
            "source_codepoint_start": span.source_codepoint_start,
            "source_codepoint_end": span.source_codepoint_end,
            "destination_codepoint_start": span.destination_codepoint_start,
            "destination_codepoint_end": span.destination_codepoint_end,
            "changed": span.changed,
        }
        for span in result.edits
    ]


def _output_keys(fields: Sequence[str]) -> list[str]:
    names = {"accent": "accent_phrases", "normalized": "normalized_text"}
    return [names.get(f, f) for f in fields]


def _json_default(value: Any) -> Any:
    """JSON for Arrow values without a JSON type (dates, decimals, binary, ...)."""
    if isinstance(value, bytes | bytearray | memoryview):
        return base64.b64encode(bytes(value)).decode("ascii")
    isoformat = getattr(value, "isoformat", None)
    if callable(isoformat):  # date, time, datetime (also pandas.Timestamp)
        return str(isoformat())
    if isinstance(value, tuple):  # map entries
        return list(value)
    return str(value)  # Decimal, timedelta, ...


def _dumps(value: Any, *, ensure_ascii: bool = False) -> str:
    return json.dumps(
        value, ensure_ascii=ensure_ascii, separators=(",", ":"), default=_json_default
    )


def _cell(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, str):
        return value
    if isinstance(value, list) and all(isinstance(v, str) for v in value):
        return " ".join(value)
    return _dumps(value)


class _Writer:
    """Encodes output records to bytes (one line per record for JSONL).

    Input columns / keys with the name of an output field (``pron``, ``error``, ...)
    are refused unless ``replace_fields``: the generated value would silently
    replace the original one. Duplicate CSV column names cannot become JSONL keys.
    """

    def __init__(
        self,
        fmt: str,
        in_fmt: str,
        in_header: list[str],
        keys: list[str],
        *,
        replace_fields: bool,
    ) -> None:
        self.fmt = fmt
        self.in_fmt = in_fmt
        self.keys = keys
        self.replace_fields = replace_fields
        self._generated = frozenset(self.keys)
        clash = [c for c in in_header if c in self._generated]
        if clash and not replace_fields:
            raise _InputError(
                f"input columns {clash} have the names of output fields; rename them, "
                "or use --replace-fields to replace them"
            )
        if fmt == "jsonl":
            dup = sorted({c for c in in_header if in_header.count(c) > 1})
            if dup:
                raise _InputError(f"duplicate column names {dup} cannot be written as JSONL keys")
        #: Positions of the input columns that are written (replaced ones are dropped).
        self._keep = [i for i, c in enumerate(in_header) if c not in self._generated]
        self.in_header = [in_header[i] for i in self._keep]

    def header(self) -> bytes:
        if self.fmt == "jsonl":
            return b""
        tabular = self.in_fmt in ("csv", "tsv", *_arrow_io.ARROW_FORMATS)
        cols = (self.in_header if tabular else ["text"]) + self.keys
        return self._row(cols)

    def _row(self, cells: list[str]) -> bytes:
        buf = io.StringIO()
        csv.writer(buf, delimiter="," if self.fmt == "csv" else "\t", lineterminator="\n").writerow(
            cells
        )
        line = buf.getvalue()
        try:
            return line.encode("utf-8", errors="surrogateescape")
        except UnicodeEncodeError:  # a surrogate that is not an escaped byte (from JSON "\ud800")
            return line.encode("utf-8", errors="backslashreplace")

    def record(self, record: Any, text: str, values: dict[str, Any]) -> bytes:
        if isinstance(record, _arrow_io.Row):  # Parquet / Arrow input
            row = record.as_dict()
            if self.fmt == "jsonl":
                obj = {name: row[name] for name in self.in_header}
                obj.update(values)
                return self._json_line(obj)
            base = [_cell(row[name]) for name in self.in_header]
            return self._row(base + [_cell(values.get(k)) for k in self.keys])
        if self.fmt == "jsonl":
            if isinstance(record, dict):
                if not self.replace_fields and not self._generated.isdisjoint(record):
                    clash = sorted(self._generated.intersection(record))
                    raise _InputError(
                        f"a record has the keys {clash} of output fields; rename them, "
                        "or use --replace-fields to replace them"
                    )
                obj = dict(record)
                if self.replace_fields:
                    for key in self.keys:
                        obj.pop(key, None)
            elif isinstance(record, list):
                obj = {
                    name: record[i]
                    for name, i in zip(self.in_header, self._keep, strict=True)
                    if i < len(record)
                }
            else:
                obj = {"text": text}
            obj.update(values)
            return self._json_line(obj)
        if isinstance(record, list):
            base = [record[i] if i < len(record) else "" for i in self._keep]
        elif isinstance(record, dict):
            base = [_cell(record.get(k)) for k in self.in_header] if self.in_header else [text]
        else:
            base = [text]
        return self._row(base + [_cell(values.get(k)) for k in self.keys])

    @staticmethod
    def _json_line(obj: dict[str, Any]) -> bytes:
        line = _dumps(obj)
        try:
            return line.encode("utf-8", errors="surrogateescape") + b"\n"
        except UnicodeEncodeError:  # see _row(); JSON can escape it losslessly
            return _dumps(obj, ensure_ascii=True).encode("ascii") + b"\n"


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
    for key in ("records", "output_bytes", "errors", "input_errors"):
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


def _load_user_dict(
    path: str | None,
) -> tuple[UserDictionary | ContextDictionary | None, str | None]:
    """The --user-dict file and its SHA-256 (part of the checkpoint fingerprint)."""
    if not path:
        return None, None
    data = Path(path).read_bytes()
    if path.lower().endswith(".context.json"):
        return ContextDictionary._from_bytes(data), hashlib.sha256(data).hexdigest()
    return UserDictionary.load(path), hashlib.sha256(data).hexdigest()


def _with_user_dict(
    analyzer: Analyzer | TenjiPreprocessAnalyzer,
    user_dict: UserDictionary | ContextDictionary | None,
    text: str,
    result: AnalysisResult | str | AnalysisError,
) -> AnalysisResult | str | AnalysisError:
    """Analyze ``text`` again with ``user_dict`` when one of its words occurs.

    A full result is reused as the ordinary analysis (no second ``analyze()``).
    """
    if user_dict is None or isinstance(result, AnalysisError):
        return result
    if not callable(getattr(analyzer, "_analyze_with", None)):
        return AnalysisError("--user-dict cannot be combined with Tenji fields")
    dictionary_analyzer = cast(Analyzer, analyzer)
    matches = user_dict.find(text)
    if not matches:
        return result
    try:
        base = result if isinstance(result, AnalysisResult) else dictionary_analyzer.analyze(text)
        forced = dictionary_analyzer._analyze_with(text, base, matches=matches)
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
    return identities((input_path,))[0]


def _cache_settings(settings: dict[str, Any]) -> dict[str, Any]:
    """Everything the cached values depend on (the cache namespace; same as in 0.2.x)."""
    return {
        "cache_version": 1,
        "pymecari": settings["pymecari"],
        "native": settings["native"]["build"],
        "model_sha256": settings["model"]["sha256"],
        **({"tenji": settings["model"]} if "auxiliary" in settings["model"] else {}),
        "fields": settings["output"]["fields"],
        "prosody_style": settings["output"]["prosody_style"],
        "user_dict_sha256": settings["user_dict_sha256"],
    }


#: One processed record: (record, text, analysis result or error, cached values, cache key).
_Item = tuple[Any, str, Any, "dict[str, Any] | None", "bytes | None"]


def _plain_source(
    analyzer: Analyzer | TenjiPreprocessAnalyzer,
    records: Iterable[tuple[Any, str]],
    **iter_args: Any,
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


def _batch_keys(chunk: list[tuple[Any, str]]) -> list[bytes]:
    # Bound deduplication to this chunk. Repeated long inputs share both the
    # UTF-8 conversion and digest without retaining corpus data between batches.
    sample = chunk[:32]
    if len({text for _, text in sample}) == len(sample):
        keys = [text_key(text) for _, text in chunk]
    else:
        hashed = {text: text_key(text) for text in {text for _, text in chunk}}
        keys = [hashed[text] for _, text in chunk]
    return keys


def _cached_source(
    analyzer: Analyzer | TenjiPreprocessAnalyzer,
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
        keys = _batch_keys(chunk)
        found = cache.get_many(keys)
        # A text repeated within the chunk is analyzed once (the result is a pure
        # function of the text and the settings the cache key covers).
        # Only results still needed by a later record are kept: holding every result
        # of the chunk makes the garbage collector's passes slower.
        missed = {key: text for (_, text), key in zip(chunk, keys, strict=True) if key not in found}
        left = Counter(key for key in keys if key not in found)
        n_miss = sum(left.values())
        cache.count(len(chunk) - n_miss, n_miss)
        stream = analyzer.analyze_iter(list(missed.values()), **iter_args) if missed else iter(())
        reuse: dict[bytes, Any] = {}
        try:
            for (rec, text), key in zip(chunk, keys, strict=True):
                hit = found.get(key)
                if hit is not None:
                    yield rec, text, None, hit, key
                    continue
                raw = reuse.pop(key) if key in reuse else next(stream)
                left[key] -= 1
                if left[key]:
                    reuse[key] = raw
                yield rec, text, raw, None, key
        finally:
            close = getattr(stream, "close", None)
            if close is not None:
                close()


def _validate_tenji_fields(args: argparse.Namespace, fields: list[str]) -> tuple[bool, bool]:
    """Return whether Tenji was requested and whether it needs no model."""
    tenji_fields = [f for f in fields if f.startswith("tenji")]
    model_free_tenji = [f for f in tenji_fields if f in REVERSE_FIELDS]
    if model_free_tenji and len(model_free_tenji) != len(tenji_fields):
        raise ValueError("reverse Tenji fields cannot be combined with forward conversion")
    if model_free_tenji and any(
        getattr(args, key, None)
        for key in (
            "model_path",
            "whitespace_model_path",
            "pron_aligner_model_path",
            "use_pron_aligner",
        )
    ):
        raise ValueError("reverse Tenji fields are model-free and take no model paths or aligner")
    if tenji_fields and not model_free_tenji and args.model != "tenji":
        raise ValueError("Tenji fields require --model tenji")
    return bool(tenji_fields), bool(model_free_tenji)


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
    arrow_in = in_fmt in _arrow_io.ARROW_FORMATS
    compression = "none" if arrow_in else _detect_compression(Path(args.input), args.compression)
    tenji_fields, model_free_tenji = _validate_tenji_fields(args, fields)
    settings: dict[str, Any] = {
        "checkpoint_version": CHECKPOINT_VERSION,
        "input": {
            **(getattr(args, "_parent_input", None) or _input_identity(Path(args.input))),
            "format": in_fmt,
            "compression": compression,
            "text_field": args.text_field,
        },
        "output": {
            "format": out_fmt,
            "fields": fields,
            "prosody_style": args.prosody_style,
            "on_error": args.on_error,
            "on_input_error": args.on_input_error,
            "replace_fields": args.replace_fields,
        },
        "model": (
            {"name": "tenji-rules", "file": None, "release": None, "sha256": "model-free"}
            if model_free_tenji
            else _model_identity(args)
        ),
        "user_dict_sha256": user_dict_sha256,
        "pymecari": _package_version(),
        "native": {"build": _native_build_info(), "abi_minor_version": _native_abi_minor()},
    }
    if tenji_fields and not model_free_tenji:
        auxiliary: dict[str, Any] = {}
        for name, path_arg in (
            ("tenji_whitespace", "whitespace_model_path"),
            ("pron_aligner", "pron_aligner_model_path"),
        ):
            explicit = getattr(args, path_arg, None)
            if name == "pron_aligner" and not (
                getattr(args, "use_pron_aligner", False) or explicit
            ):
                continue
            if explicit:
                path = Path(explicit)
                if not path.is_file():
                    raise OSError(f"model file not found: {path}")
                auxiliary[name] = {"file": path.name, "sha256": _file_sha256(path)}
            else:
                spec = models.resolve_model(name)
                auxiliary[name] = {
                    "file": spec.filename,
                    "release": spec.release,
                    "project": spec.project,
                    "sha256": spec.sha256,
                }
        settings["model"]["auxiliary"] = auxiliary
        settings["model"]["alignment"] = {
            "use_pron_aligner": bool(getattr(args, "use_pron_aligner", False))
            or bool(getattr(args, "pron_aligner_model_path", None))
        }
    if getattr(args, "retry_errors", False):
        settings["input"]["retry_errors"] = True
    if getattr(args, "max_text_chars", None) is not None:
        settings["input"]["max_text_chars"] = args.max_text_chars
    if out_fmt in _arrow_io.ARROW_FORMATS:
        settings["output"]["row_group_size"] = args.row_group_size
        # ``--workers`` performs text schema inference once in the parent and
        # hands the frozen schema to every worker.  Keep only its fingerprint in
        # checkpoints/manifests; the serialized schema itself is a worker-only
        # transport value.
        schema_sha256 = getattr(args, "_worker_arrow_schema_sha256", None)
        if schema_sha256 is not None:
            settings["output"]["arrow_schema_sha256"] = schema_sha256
    if arrow_in or out_fmt in _arrow_io.ARROW_FORMATS:
        settings["pyarrow"] = _arrow_io.pyarrow_version()  # conversions and file encoding
    return settings


#: Most setting differences listed when a checkpoint is refused.
_SHOWN_DIFFERENCES = 12


def _resume_point(
    ckpt_path: Path, settings: dict[str, Any], limit: int | None
) -> tuple[dict[str, Any], bool]:
    """The checkpoint to resume from, and whether its run is already complete.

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
    arrow = _arrow_io.ARROW_FORMATS
    for key, needed in (
        ("input_rows", settings["input"]["format"] in arrow),
        ("output_rows", settings["output"]["format"] in arrow),
    ):
        value = ckpt.get(key)
        if needed and (isinstance(value, bool) or not isinstance(value, int) or value < 0):
            raise _CheckpointError(f"{ckpt_path} is damaged ({key} = {value!r})")
    records = int(ckpt["records"])
    if limit is not None and limit < records:
        raise _CheckpointError(
            f"--limit {limit} is smaller than the {records:,} records already processed"
        )
    finished = ckpt.get("complete") is True and (
        ckpt.get("input_exhausted") is True or (limit is not None and limit <= records)
    )
    return ckpt, finished


def _same_file(a: Path, b: Path) -> bool:
    """Whether ``a`` and ``b`` name the same file (symbolic and hard links included)."""
    try:
        if a.exists() and b.exists():
            return os.path.samefile(a, b)
        return a.resolve() == b.resolve()
    except OSError:
        return False


def _path_conflict(
    args: argparse.Namespace, input_path: Path, output: Path, *, parts: bool = False
) -> str | None:
    """An error message when a file the run writes is also one it reads or writes."""
    reads: list[tuple[str, Path]] = []
    if str(input_path) != "-":
        reads.append(("the input", input_path))
    if args.user_dict:
        reads.append(("--user-dict", Path(args.user_dict)))
    if args.model_path:
        reads.append(("--model-path", Path(args.model_path)))
    for field in ("whitespace_model_path", "pron_aligner_model_path"):
        if path_arg := getattr(args, field, None):
            reads.append(("--" + field.replace("_", "-"), Path(path_arg)))
    writes: list[tuple[str, Path]] = []
    if str(output) != "-":
        writes += [
            ("the output", output),
            ("the checkpoint", _checkpoint_path(output)),
            ("the metadata file", _meta_path(output)),
        ]
        if parts:
            writes.append(("the part directory", _arrow_io.parts_dir(output)))
            writes.append(("the temporary output", output.with_name(output.name + ".tmp")))
    if args.cache:
        writes.append(("--cache", Path(args.cache)))
    for i, (name, path) in enumerate(writes):
        for other, other_path in [*reads, *writes[i + 1 :]]:
            if _same_file(path, other_path):
                return f"{name} and {other} are the same file ({path})"
    return None


class _InputChanged(PymecariError):
    """The input file changed while it was processed."""


def _check_input_unchanged(
    input_path: Path, settings: dict[str, Any], *, content: bool = False
) -> None:
    expected = settings["input"]
    if expected.get("path") == "-":
        return
    st = input_path.stat()
    if (st.st_size, st.st_mtime_ns) != (expected["size"], expected["mtime_ns"]) or (
        content and _file_sha256(input_path) != expected["sha256"]
    ):
        raise _InputChanged(
            f"{input_path} changed while it was processed (size, modification time or SHA-256); "
            "the output may mix old and new contents: start over"
        )


class _StopRequest:
    """Set by the first SIGINT / SIGTERM while records are processed."""

    def __init__(self) -> None:
        self.signum: int | None = None


@contextlib.contextmanager
def _deferred_signals(stop: _StopRequest) -> Iterator[None]:
    """Let the first SIGINT / SIGTERM stop the record loop at a record boundary.

    The loop then writes a checkpoint and exits; a second signal interrupts at once
    (``KeyboardInterrupt`` / :class:`_Terminated`). Main thread only.
    """
    if threading.current_thread() is not threading.main_thread():
        yield
        return

    def handler(signum: int, frame: object) -> None:
        if stop.signum is not None:
            raise _Terminated if signum == signal.SIGTERM else KeyboardInterrupt
        stop.signum = signum

    old: dict[signal.Signals, Any] = {}
    for sig in (signal.SIGINT, signal.SIGTERM):
        with contextlib.suppress(ValueError, OSError):
            old[sig] = signal.signal(sig, handler)
    try:
        yield
    finally:
        for sig, previous in old.items():
            with contextlib.suppress(TypeError, ValueError, OSError):
                signal.signal(sig, signal.SIG_DFL if previous is None else previous)


def _open_records(
    f_in: IO[bytes],
    in_fmt: str,
    text_field: str,
    bad: _InputErrors,
    resume_at: tuple[int, int] | None = None,
) -> tuple[list[str], Iterator[tuple[Any, str]], _LineCounter | _CsvLines]:
    """``(header, records, position)``: ``position.offset`` / ``.lines`` follow the records.

    ``resume_at``: ``(offset, line)`` where ``f_in`` continues (after a CSV/TSV header).
    """
    offset, line = resume_at or (0, 0)
    if in_fmt in ("txt", "jsonl"):
        counter = _LineCounter(f_in, offset, line)
        if in_fmt == "txt":
            return [], _iter_txt(counter), counter
        return [], _iter_jsonl(counter, text_field, bad, first_line=line + 1), counter
    lines = _CsvLines(f_in)
    delimiter = "," if in_fmt == "csv" else "\t"
    header, records = _iter_delimited(
        f_in, delimiter, text_field, bad, lines=lines, resume_at=resume_at
    )
    return header, records, lines


def _resume_offset(
    resumed: dict[str, Any] | None, settings: dict[str, Any], records: int
) -> tuple[int, int] | None:
    """``(offset, line)`` to seek to in a resumed text input, or ``None`` to re-read it.

    Only an uncompressed file input whose checkpoint recorded where its last record
    ended (``input_offset``, ``input_lines``); older checkpoints are replayed.
    """
    if resumed is None or records == 0 or not _seekable_input(settings):
        return None
    offset, line = resumed.get("input_offset"), resumed.get("input_lines")
    for value in (offset, line):
        if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
            return None
    assert isinstance(offset, int)
    assert isinstance(line, int)
    return offset, line


def _seekable_input(settings: dict[str, Any]) -> bool:
    """Whether checkpoints record a byte offset in the input (uncompressed text files)."""
    inp = settings["input"]
    return (
        inp.get("path") != "-"
        and inp["format"] not in _arrow_io.ARROW_FORMATS
        and inp.get("compression") == "none"
    )


def _open_input_at(
    input_path: Path, in_fmt: str, offset: int, stack: contextlib.ExitStack
) -> IO[bytes]:
    """An uncompressed input file from ``offset`` on (after its CSV/TSV header lines)."""
    from ._parallel import _ShardReader  # noqa: PLC0415

    with open(input_path, "rb") as f:
        header_end = (
            _csv_header_end(f, "," if in_fmt == "csv" else "\t") if in_fmt in ("csv", "tsv") else 0
        )
        size = f.seek(0, io.SEEK_END)
    if not header_end <= offset <= size:
        raise _InputError("the input has fewer records than the checkpoint")
    reader = _ShardReader(input_path, [(0, header_end), (offset, size)])
    return stack.enter_context(io.BufferedReader(reader, buffer_size=1 << 16))


class _Position:
    """Progress of the run, as one tuple assigned at once.

    ``(records, output, errors, input_errors, input_rows, input_offset, input_lines)``:
    records consumed from the input (written, or dropped by ``--on-error skip``), the
    output that holds them (bytes of a text output, rows of a Parquet / Arrow output),
    analysis errors among them, malformed input records dropped before the last of
    them, for Parquet / Arrow input the input rows up to the last of them, and for
    text input the byte offset and line number where the last of them ends. A single assignment
    means an interrupt never leaves a checkpoint whose counts disagree with its
    output position.
    """

    __slots__ = ("value",)

    def __init__(  # noqa: PLR0913
        self,
        records: int,
        output: int,
        errors: int,
        input_errors: int,
        *,
        input_rows: int = 0,
        input_offset: int = 0,
        input_lines: int = 0,
    ) -> None:
        self.value = (
            records,
            output,
            errors,
            input_errors,
            input_rows,
            input_offset,
            input_lines,
        )

    def advance(
        self, n_out: int, error: int, input_errors: int, where: tuple[int, int, int]
    ) -> None:
        """One more record; ``where`` is ``(input_rows, input_offset, input_lines)``."""
        records, out, errors = self.value[:3]
        self.value = (records + 1, out + n_out, errors + error, input_errors, *where)


def _jsonl_sample(
    input_path: Path, compression: str, f_in: IO[bytes], text_field: str
) -> tuple[list[dict[str, Any]], Iterable[bytes]]:
    """The first JSONL records (to infer an Arrow schema) and the input lines to process.

    A file is opened a second time for the sample; stdin lines read for it are kept
    and processed first.
    """
    silent = _InputErrors("skip")
    silent.replaying = True
    n = _arrow_io.JSONL_SCHEMA_SAMPLE
    if str(input_path) != "-":
        with contextlib.ExitStack() as stack:
            f = _open_binary(input_path, compression, stack)
            sample = [obj for obj, _ in itertools.islice(_iter_jsonl(f, text_field, silent), n)]
        return sample, f_in
    seen: list[bytes] = []

    def tee() -> Iterator[bytes]:
        for line in f_in:
            seen.append(line)
            yield line

    sample = [obj for obj, _ in itertools.islice(_iter_jsonl(tee(), text_field, silent), n)]
    return sample, itertools.chain(seen, f_in)


def _int_or_zero(data: dict[str, Any], key: str) -> int:
    value = data.get(key)
    return value if isinstance(value, int) and not isinstance(value, bool) else 0


def _model_budget(args: argparse.Namespace, mmap_enabled: bool) -> tuple[int, bool]:
    """Include all active models. Legacy compressed paths can require private copies."""
    fields = {f.strip() for f in args.fields.split(",") if f.strip()}
    if fields and fields <= REVERSE_FIELDS:
        return 0, False
    sources = [(args.model, args.model_path)]
    if any(f.startswith("tenji") for f in fields):
        sources.append(("tenji_whitespace", getattr(args, "whitespace_model_path", None)))
        aligner = getattr(args, "pron_aligner_model_path", None)
        if aligner or getattr(args, "use_pron_aligner", False):
            sources.append(("pron_aligner", aligner))
    size = 0
    for name, explicit in sources:
        if explicit:
            path = Path(explicit)
            if path.suffix.lower() == ".bin":
                size += path.stat().st_size
            else:
                size += 512 << 20
                mmap_enabled = False
        else:
            size += models.resolve_model(name).bin_size or (512 << 20)
    return size, mmap_enabled


def _plan_memory(
    args: argparse.Namespace, workers: int, *, auto: bool = False
) -> _memory.Plan | None:
    """Apply an advisory batch/worker plan; no effect without an explicit/auto budget."""
    from .analyzer import _mmap_enabled  # noqa: PLC0415

    explicit = getattr(args, "memory_limit", None)
    if explicit is None and not auto:
        return None
    available = _memory.memory_report()
    headroom = available["available_bytes"]
    budget = explicit
    if headroom is not None:
        safe = headroom * 4 // 5
        budget = safe if budget is None else min(budget, safe)
    if budget is None:  # unknown platform: retain the CPU-only plan
        _info("available memory is unknown; retaining CPU-based workers/batch size")
        return None
    model_bytes, shared = _model_budget(args, _mmap_enabled())
    plan = _memory.plan(
        budget=budget,
        workers=workers,
        batch_size=args.batch_size,
        model_bytes=model_bytes,
        auto_workers=auto,
        model_shared=shared,
        full_result=args.fields.strip() != "pron",
        arrow_output=(
            args.output_format
            or _detect_output_format(
                Path(args.output), _detect_format(Path(args.input), args.format)
            )
        )
        in _arrow_io.ARROW_FORMATS,
        row_group_size=args.row_group_size,
        cache=bool(args.cache),
    )
    args.batch_size = plan.batch_size
    args.memory_plan = {
        **plan.report(),
        "requested_bytes": explicit,
        "available_at_start": available,
    }
    _info(
        f"advisory memory target {budget:,} bytes: {plan.workers} workers, "
        f"batch size {plan.batch_size} (estimated {plan.estimated_bytes:,} bytes; "
        f"model pages estimated {'shared once' if shared else 'private per worker'}; "
        "not an OS limit)"
    )
    return plan


def _cmd_preprocess(args: argparse.Namespace) -> int:  # noqa: PLR0911, PLR0912, PLR0915
    # Set when this process runs one shard of a --workers run (see _parallel.WorkerContext).
    worker = getattr(args, "worker", None)
    input_path = Path(args.input)
    # Parallel compressed text runs are staged by the parent into a temporary
    # uncompressed file.  Keep ``input_path`` as the original path for manifest
    # identity and use this separate path only for reading the shard.
    read_path = (
        Path(getattr(args, "_worker_input_path", args.input)) if worker is not None else input_path
    )
    output = Path(args.output)
    in_fmt = _detect_format(input_path, args.format)
    out_fmt = args.output_format or _detect_output_format(output, in_fmt)
    if getattr(args, "retry_errors", False) and (
        in_fmt == "txt"
        or not args.replace_fields
        or args.on_error != "record"
        or args.text_field == "error"
    ):
        _err(
            "--retry-errors needs --replace-fields --on-error record and structured "
            "input with separate text and error fields"
        )
        return 2
    fields = [f.strip() for f in args.fields.split(",") if f.strip()]
    unknown = [f for f in fields if f not in FIELDS]
    if unknown or not fields:
        _err(f"unknown --fields {unknown}; choose from {', '.join(FIELDS)}")
        return 2
    tenji_fields = [field for field in fields if field.startswith("tenji")]
    standard_fields = [field for field in fields if not field.startswith("tenji")]
    if tenji_fields and standard_fields:
        _err("Tenji fields cannot be combined with standard analysis fields")
        return 2
    if tenji_fields and args.user_dict:
        _err("--user-dict cannot be combined with Tenji fields")
        return 2
    if str(input_path) == "-" and args.resume:
        _err("--resume needs a file input, not stdin")
        return 2
    is_file = str(output) != "-"
    arrow_in = in_fmt in _arrow_io.ARROW_FORMATS
    arrow_out = out_fmt in _arrow_io.ARROW_FORMATS
    if arrow_out and not is_file:
        _err(f"{out_fmt} output needs a file (-o FILE), not stdout")
        return 2
    if is_file and output.suffix.lower() in _COMPRESSED_SUFFIXES:
        _err(
            f"compressed output ({output.suffix}) is not supported; write the uncompressed "
            "file and compress it afterwards, or write to stdout (-o -) through a compressor"
        )
        return 2
    if arrow_in and args.compression not in ("auto", "none"):
        _err("--compression is for text input; Parquet and Arrow files compress internally")
        return 2
    if arrow_in or arrow_out:
        try:
            if worker is not None and sys.platform == "win32":
                _arrow_io.prepare_worker_arrow()
            else:
                _arrow_io.pyarrow()
        except _arrow_io.ArrowError as exc:
            _err(str(exc))
            return 2
    conflict = _path_conflict(args, input_path, output, parts=arrow_out)
    if conflict:
        _err(f"{conflict}; nothing was written")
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
    if args.input_file and worker is None:
        try:
            input_set = expand_inputs(args.input, args.input_file)
            first_identity = {
                k: settings["input"][k] for k in ("path", "size", "mtime_ns", "sha256")
            }
            settings["input"]["files"] = [first_identity, *identities(input_set[1:])]
        except (OSError, InputSetError) as exc:
            _err(f"--input-file: {exc}")
            return 2
        if args.workers is None and worker is None:
            _err("--input-file requires --workers so input order and resume state are durable")
            return 2
    shared_schema = getattr(args, "_worker_arrow_schema", None)
    if shared_schema is not None:
        expected_schema_sha256 = getattr(args, "_worker_arrow_schema_sha256", None)
        if not isinstance(shared_schema, bytes) or not isinstance(expected_schema_sha256, str):
            _err("worker Arrow schema transport is damaged")
            return 2
        if hashlib.sha256(shared_schema).hexdigest() != expected_schema_sha256:
            _err("worker Arrow schema fingerprint does not match its payload")
            return 2
    if worker is not None:
        settings["input"]["shard"] = worker.identity()

    from . import _parallel  # noqa: PLC0415

    if getattr(args, "shards", None) is not None and getattr(args, "workers", None) is None:
        _err("--shards needs --workers")
        return 2
    if getattr(args, "workers", None) is not None:
        return _parallel.run(
            args,
            input_path=input_path,
            output=output,
            in_fmt=in_fmt,
            out_fmt=out_fmt,
            settings=settings,
        )
    conflict = _parallel.single_run_conflict(args, output) if worker is None else None
    if conflict:
        _err(conflict)
        return 2
    if worker is None:
        try:
            _plan_memory(args, 1)
        except (ValueError, OSError) as exc:
            _err(str(exc))
            return 2
    compression: str = settings["input"]["compression"]
    seekable = is_file and _seekable_input(settings)

    ckpt_path = _checkpoint_path(output)
    meta_path = _meta_path(output)
    parts_path = _arrow_io.parts_dir(output)
    start = _Position(0, 0, 0, 0)
    resumed: dict[str, Any] | None = None
    #: A complete checkpoint whose Parquet / Arrow output was not assembled yet.
    finishing = False
    truncate_to: int | None = None
    if args.resume and ckpt_path.exists():
        try:
            resumed, finished = _resume_point(ckpt_path, settings, args.limit)
        except _CheckpointError as exc:
            _err(str(exc))
            return 2
        if finished and (not arrow_out or resumed.get("assembled") is True):
            _info(f"{output} is already complete (see {ckpt_path})")
            return 0
        finishing = finished
        out_pos = int(resumed["output_rows"] if arrow_out else resumed["output_bytes"])
        start = _Position(
            int(resumed["records"]),
            out_pos,
            int(resumed["errors"]),
            int(resumed["input_errors"]),
            input_rows=_int_or_zero(resumed, "input_rows"),
            input_offset=_int_or_zero(resumed, "input_offset"),
            input_lines=_int_or_zero(resumed, "input_lines"),
        )
        if not arrow_out:
            truncate_to = out_pos
            if not output.exists() or output.stat().st_size < truncate_to:
                _err(f"{output} is shorter than its checkpoint; delete both to start over")
                return 2
    elif (
        is_file and not args.overwrite and (output.exists() or (arrow_out and parts_path.exists()))
    ):
        hint = " (or --resume to continue)" if ckpt_path.exists() else ""
        what = output if output.exists() else parts_path
        _err(f"{what} exists; use --overwrite{hint}")
        return 2

    if any(field.startswith("tenji") for field in fields):
        analyzer: Analyzer | TenjiPreprocessAnalyzer = TenjiPreprocessAnalyzer(
            fields=fields,
            mecari_model_path=args.model_path,
            whitespace_model_path=getattr(args, "whitespace_model_path", None),
            pron_aligner_model_path=getattr(args, "pron_aligner_model_path", None),
            use_pron_aligner=getattr(args, "use_pron_aligner", False),
            offline=args.offline,
            max_decompressed_bytes=getattr(args, "max_decompressed_bytes", 0),
        )
    else:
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
    skip = start.value[0]
    pos = _Position(*start.value[:4])
    pos.value = start.value
    bad = _InputErrors(args.on_input_error)
    bad.count = start.value[3]
    stack = contextlib.ExitStack()
    f_out: IO[bytes] | None = None
    sink: _arrow_io.ArrowSink | None = None
    stream: Generator[_Item, None, None] | None = None
    try:
        in_schema: Any = None
        records: Iterator[tuple[Any, str]]
        where: _LineCounter | _CsvLines | None = None
        # Seek to where the checkpoint's last record ended instead of re-reading.
        resume_at = None if finishing else _resume_offset(resumed, settings, skip)
        if arrow_in:
            source = _arrow_io.ArrowInput(
                read_path, in_fmt, args.text_field, use_threads=worker is None
            )
            stack.callback(source.close)
            header = source.names
            in_schema = source.schema
            first = start.value[4]
            end = None
            if worker is not None:
                first = max(first, worker.shard.start)
                end = worker.shard.end
            records = source.records(first, bad, end)
        else:
            if worker is not None:
                at = resume_at[0] if resume_at is not None else None
                f_in = stack.enter_context(worker.open_input(read_path, at))
            elif resume_at is not None:
                f_in = _open_input_at(read_path, in_fmt, resume_at[0], stack)
            else:
                # A worker's staged file is already uncompressed; the parent
                # settings retain the original compression for resume identity.
                staged = getattr(args, "_worker_input_path", None)
                f_in = _open_binary(read_path, "none" if staged is not None else compression, stack)
            if arrow_out and in_fmt == "jsonl":
                shared_schema = getattr(args, "_worker_arrow_schema", None)
                if shared_schema is None:
                    sample, lines = _jsonl_sample(input_path, compression, f_in, args.text_field)
                    in_schema = _arrow_io.jsonl_schema(sample, args.text_field)
                    sample_size = len(sample)
                else:
                    in_schema = _arrow_io.schema_from_bytes(shared_schema)
                    lines = f_in
                    sample_size = getattr(args, "_worker_arrow_schema_sample_size", 0)
                check = _arrow_io.jsonl_checker(in_schema, sample_size)
                offset, line = resume_at or (0, 0)
                where = _LineCounter(lines, offset, line)
                header = []
                records = _iter_jsonl(where, args.text_field, bad, check, first_line=line + 1)
            else:
                header, records, where = _open_records(
                    f_in, in_fmt, args.text_field, bad, resume_at
                )
                if arrow_out:
                    in_schema = _arrow_io.text_schema(
                        header if in_fmt in ("csv", "tsv") else ["text"]
                    )
        keys = _output_keys(fields) + (["error"] if args.on_error == "record" else [])
        writer: _Writer | None = None
        if arrow_out:
            sink = _arrow_io.ArrowSink(
                output=output, in_schema=in_schema, keys=keys, replace_fields=args.replace_fields
            )
            if resumed is not None:
                try:
                    sink.resume(resumed.get("parts"))
                except _arrow_io.ArrowError as exc:
                    _err(f"cannot resume from {ckpt_path}: {exc}; delete it to start over")
                    return 2
        else:
            writer = _Writer(out_fmt, in_fmt, header, keys, replace_fields=args.replace_fields)
        spans = getattr(args, "_source_spans", None)
        base_offset = worker.shard.start - worker.header_end if worker is not None else 0
        if spans:
            if arrow_in:
                bad.location = lambda label: _source_location(
                    spans, int(label.removeprefix("row ")), columnar=True
                )
            else:
                assert where is not None
                cursor = where
                bad.location = lambda label: _source_location(
                    spans, cursor.offset + base_offset, columnar=False
                )
        if getattr(args, "retry_errors", False):
            if in_fmt != "jsonl" and header.count("error") != 1:
                raise _InputError("--retry-errors needs exactly one error column")
            records = _failed_records(records, header, in_fmt)
        if finishing:
            records = iter(())
        elif not arrow_in and resume_at is None:  # others start at the checkpoint's record
            bad.replaying = True
            for _ in range(skip):
                if next(records, None) is None:
                    _err("the input has fewer records than the checkpoint")
                    return 2
            bad.replaying = False
        if args.limit is not None:
            records = itertools.islice(records, max(0, args.limit - skip))
        if args.max_text_chars is not None:
            records = _bounded_texts(records, args.max_text_chars)
        # Each record carries the number of malformed records dropped before it and,
        # for text input, the input position after it (read before the next record).
        counted: Iterator[tuple[tuple[Any, int, int, int], str]]
        if where is not None:
            track = where
            counted = (((rec, bad.count, track.offset, track.lines), text) for rec, text in records)
        else:
            counted = (((rec, bad.count, 0, 0), text) for rec, text in records)

        emit: Callable[[Any, str, dict[str, Any]], int]
        if sink is not None:
            if resumed is None:  # a stale output, checkpoint or part of an earlier run
                ckpt_path.unlink(missing_ok=True)
                output.unlink(missing_ok=True)
                _arrow_io.remove_parts(output)
            meta_path.unlink(missing_ok=True)
            emit = sink.add
        else:
            assert writer is not None
            if not is_file:
                f_out = sys.stdout.buffer
            else:
                # A stale checkpoint or metadata file of an earlier run must not outlive this one.
                if truncate_to is None:
                    ckpt_path.unlink(missing_ok=True)
                meta_path.unlink(missing_ok=True)
                if truncate_to is not None:
                    f_out = open(output, "r+b")  # noqa: SIM115
                    f_out.truncate(truncate_to)
                    f_out.seek(truncate_to)
                else:
                    output.parent.mkdir(parents=True, exist_ok=True)
                    f_out = open(output, "wb")  # noqa: SIM115
            if truncate_to is None:
                h = writer.header() if worker is None or worker.write_header else b""
                f_out.write(h)
                pos = _Position(0, len(h), 0, 0)
            out = f_out
            text_writer = writer

            def emit(rec: Any, text: str, values: dict[str, Any]) -> int:
                data = text_writer.record(rec, text, values)
                out.write(data)
                return len(data)

        def checkpoint(
            *, complete: bool = False, input_exhausted: bool = False, assembled: bool = False
        ) -> bool:
            """Write a checkpoint; ``False`` when an interrupted write keeps the last one."""
            if cache is not None:
                cache.flush()  # before the checkpoint, so resumed runs find these entries
            if not is_file:
                return True
            _check_input_unchanged(
                input_path, settings, content=complete and worker is None and sink is None
            )
            records_done, out_pos, errors, input_errors, input_rows, in_off, in_lines = pos.value
            state: dict[str, Any] = {
                "checkpoint_version": CHECKPOINT_VERSION,
                "settings": settings,
                "records": records_done,
            }
            if sink is not None:
                if sink.broken:
                    return False
                sink.commit(out_pos)
                state["output_bytes"] = sink.part_bytes
                state["output_rows"] = out_pos
                state["parts"] = sink.parts
                state["assembled"] = assembled
            else:
                out.flush()
                os.fsync(out.fileno())
                state["output_bytes"] = out_pos
            state["errors"] = errors
            state["input_errors"] = bad.count if complete else input_errors
            if arrow_in:
                state["input_rows"] = input_rows
            elif seekable and records_done > 0:
                state["input_offset"] = in_off
                state["input_lines"] = in_lines
            state.update(
                limit=args.limit,
                complete=complete,
                input_exhausted=input_exhausted,
                updated=_utc_now(),
            )
            _write_json_atomic(ckpt_path, state)
            return True

        iter_args: dict[str, Any] = {
            "num_threads": args.threads or None,
            "batch_size": args.batch_size,
            "output": "pron" if fields == ["pron"] else "result",
            "on_error": "return",
        }
        stream = (
            _cached_source(analyzer, counted, cache, max(args.batch_size, 1) * 8, **iter_args)
            if cache is not None
            else _plain_source(analyzer, counted, **iter_args)
        )
        stop = _StopRequest()
        if worker is not None:
            worker.attach(stop)
        t0 = time.monotonic()

        # The loop is in a function of its own so that an interrupt always reaches the
        # handlers below: in CPython 3.13+ the backward jump of a loop whose body ends in an
        # `if` lies outside the frame's exception table, and a KeyboardInterrupt raised there
        # skips the except / with of that frame.
        def run_records() -> int | None:  # noqa: PLR0912
            since_ckpt = 0
            last_report = t0
            for (rec, bad_before, in_off, in_lines), text, raw_result, cached, key in stream:
                error = 0
                n_out = 0
                if cached is not None:
                    n_out = emit(rec, text, cached)
                else:
                    result = _with_user_dict(analyzer, user_dict, text, raw_result)
                    if isinstance(result, AnalysisError):
                        error = 1
                        detail = str(result)
                        if spans:
                            end_offset = rec.row + 1 if arrow_in else in_off + base_offset
                            location = _source_location(spans, end_offset, columnar=arrow_in)
                            detail = f"{location}: {detail}"
                        if args.on_error == "fail":
                            checkpoint()
                            _err(f"record {pos.value[0] + 1}: {detail}")
                            return 1
                        if args.on_error == "record":
                            n_out = emit(rec, text, {"error": detail})
                    else:
                        values = _field_values(result, fields, settings["output"])
                        if cache is not None and key is not None:
                            cache.put(key, values)
                        n_out = emit(rec, text, values)
                in_rows = rec.row + 1 if arrow_in else 0
                pos.advance(n_out, error, bad_before, (in_rows, in_off, in_lines))
                since_ckpt += 1
                if since_ckpt >= args.checkpoint_every:
                    checkpoint()
                    since_ckpt = 0
                if args.progress:
                    now = time.monotonic()
                    if now - last_report >= args.progress:
                        n, _, errors = pos.value[:3]
                        if worker is not None:
                            worker.progress(pos.value)
                        else:
                            rate = (n - skip) / (now - t0)
                            _info(f"{n:,} records ({rate:,.0f}/s, {errors} errors)")
                        last_report = now
                if stop.signum is not None:
                    break
            return None

        try:
            with _deferred_signals(stop):
                rc = run_records()
        except KeyboardInterrupt as exc:
            stream.close()
            saved = checkpoint()
            _info(_stopped_message("interrupted", pos.value[0], saved, ckpt_path))
            return 143 if isinstance(exc, _Terminated) else 130
        if rc is not None:
            return rc
        if stop.signum is not None:
            stream.close()
            saved = checkpoint()
            _info(_stopped_message("stopped", pos.value[0], saved, ckpt_path))
            return 143 if stop.signum == signal.SIGTERM else 130
        done, _, errors = pos.value[:3]
        if finishing:
            assert resumed is not None
            input_exhausted = resumed.get("input_exhausted") is True
        else:
            input_exhausted = args.limit is None or done < args.limit
        checkpoint(complete=True, input_exhausted=input_exhausted)
        if is_file:
            if sink is not None and worker is None:
                sink.assemble(
                    output,
                    out_fmt,
                    args.row_group_size,
                    before_replace=lambda: _check_input_unchanged(
                        input_path, settings, content=True
                    ),
                )
                checkpoint(complete=True, input_exhausted=input_exhausted, assembled=True)
            elif sink is None:
                out.close()
            if args.meta:
                _write_json_atomic(
                    meta_path,
                    {
                        "pymecari_preprocess_meta": META_VERSION,
                        "output": str(output.resolve()),
                        "records": done,
                        "errors": errors,
                        "input_errors": bad.count,
                        "limit": args.limit,
                        "input_exhausted": input_exhausted,
                        "settings": settings,
                        **(
                            {"memory_plan": args.memory_plan}
                            if hasattr(args, "memory_plan")
                            else {}
                        ),
                        "finished": _utc_now(),
                    },
                )
            if not args.keep_checkpoint:
                if sink is not None:
                    _arrow_io.remove_parts(output)
                ckpt_path.unlink(missing_ok=True)
        elapsed = time.monotonic() - t0
        rate = (done - skip) / elapsed if elapsed > 0 else 0.0
        bad_note = f", {bad.count:,} malformed input records skipped" if bad.count else ""
        _info(
            f"done: {done:,} records, {errors} errors{bad_note}, {elapsed:.1f} s "
            f"({rate:,.0f} records/s)"
        )
        if cache is not None:
            _info(f"cache: {cache.hits:,} hits, {cache.misses:,} misses ({cache.path})")
        return 0
    except (_InputError, _arrow_io.ArrowInputError) as exc:
        _err(f"{input_path}: {exc}")
        return 2
    except sqlite3.Error as exc:
        _err(f"--cache {args.cache}: {exc}. Retry without --cache or choose a new cache file.")
        return 1
    except _decompression_errors() as exc:
        _err(f"{input_path}: damaged compressed input: {exc}")
        return 2
    except _arrow_io.ArrowError as exc:
        _err(str(exc))
        return 1
    except _InputChanged as exc:
        _err(str(exc))
        return 1
    except OSError as exc:
        if is_file:
            _err(
                f"{exc}; the last checkpoint ({ckpt_path}) is intact: fix the problem and "
                "rerun with --resume to continue"
            )
        else:
            _err(str(exc))
        return 1
    finally:
        if stream is not None:
            stream.close()
        if f_out is not None and f_out is not sys.stdout.buffer:
            with contextlib.suppress(OSError):
                f_out.close()
        if sink is not None:
            sink.abort()
        stack.close()
        if cache is not None:
            with contextlib.suppress(sqlite3.Error):
                cache.close()
        analyzer.close()


def _stopped_message(what: str, records: int, saved: bool, ckpt_path: Path) -> str:
    if saved:
        return f"{what} after {records:,} records; rerun with --resume to continue"
    return (
        f"{what} while the output was written; the last checkpoint ({ckpt_path}) is "
        "kept: rerun with --resume to continue from it"
    )


def _utc_now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


# --------------------------------------------------------------------------- other commands


def _reading_options(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--profile",
        action="append",
        choices=profiles.AVAILABLE_GROUPS,
        help="apply a group, repeat to combine",
    )
    parser.add_argument("--explain", action="store_true", help="include rule provenance")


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
        started = time.monotonic()
        count = 0
        if args.profile and user_dict is not None:
            _err("choose --profile or --user-dict. Use readings merge to combine dictionaries")
            return 2
        for count, r in enumerate(
            analyzer.analyze_iter(texts, num_threads=args.threads or None), 1
        ):
            rules = profiles.profile([r.text], groups=args.profile) if args.profile else user_dict
            matches = rules.find(r.text) if rules is not None else None
            if matches:
                r = analyzer._analyze_with(r.text, r, matches=matches)  # noqa: PLW2901
            obj = (
                r.to_dict()
                if fields == ["full"]
                else {"text": r.text, **_field_values(r, fields, {"prosody_style": "piper-plus"})}
            )
            if args.explain:
                obj["provenance"] = {
                    "model": args.model,
                    "overrides": [asdict(x) for x in matches or []],
                    "rules": [asdict(x) for x in rules.explain(r.text)]
                    if isinstance(rules, ContextDictionary)
                    else [],
                }
            if args.table:
                print("\t".join(json.dumps(value, ensure_ascii=False) for value in obj.values()))
            else:
                sys.stdout.write(json.dumps(obj, ensure_ascii=False) + "\n")
            if args.progress and count % 1000 == 0:
                _info(f"{count} rows")
        if args.progress:
            _info(f"{count} rows in {time.monotonic() - started:.3f}s")
    return 0


def _corpus_input_format(path: Path, requested: str) -> str:
    """Resolve the official corpus input mode from an explicit mode or suffix."""
    if requested == "corpus" and path.suffix.lower() == ".ltsv":
        return "ltsv"
    if requested != "detect":
        return requested
    suffix = path.suffix.lower() if str(path) != "-" else ""
    if suffix == ".ltsv":
        return "ltsv"
    return "corpus" if suffix == ".mcorpus" else "plain"


def _iter_corpus_units(stream: IO[str], limit: int | None) -> Iterator[tuple[int, str | None]]:
    """Read one plain or mcorpus sentence per nonempty physical line."""
    number = 0
    size = -1 if limit is None else limit + 2
    while line := stream.readline(size):
        number += 1
        text = line.rstrip("\r\n")
        if limit is not None and len(text) > limit:
            while line and not line.endswith(("\n", "\r")):
                line = stream.readline(65536)
            yield number, None
        elif text:
            yield number, text


_EOS_OVERLAP = len("\teos:true")
_LTSV_EOS = re.compile(r"(?:^|\t)eos:(?i:true|yes|y|t|1)(?=\t|$)", re.ASCII)


def _ltsv_line(stream: IO[str], line: str, limit: int | None) -> tuple[str | None, bool]:
    """Drain oversized lines in chunks, retaining EOS fields across chunk boundaries."""
    text = line.rstrip("\r\n")
    if limit is None or len(text) <= limit:
        return text, bool(_LTSV_EOS.search(text))
    eos = False
    while not line.endswith(("\r", "\n")) and (line := stream.readline(65536)):
        # Only a tab terminates a field mid-line. Preserve a partial field
        # including its preceding tab, without inventing a new line start.
        eos |= bool(_LTSV_EOS.search(text + "!"))
        text = (text if len(text) <= _EOS_OVERLAP else "!" + text[-_EOS_OVERLAP:]) + line.rstrip(
            "\r\n"
        )
    return None, eos or bool(_LTSV_EOS.search(text))


def _iter_ltsv_units(stream: IO[str], limit: int | None) -> Iterator[tuple[int, str | None]]:
    """Bound the entire sentence including internal newlines, even without EOS."""
    start = 1
    number = size = 0
    lines: list[str] = []
    too_long = False
    read_size = -1 if limit is None else limit + 2
    while line := stream.readline(read_size):
        number += 1
        text, eos = _ltsv_line(stream, line, limit)
        if not lines and not too_long:
            start = number
        if text != "" and not too_long:
            size += len(text or "") + int(bool(lines))
            if text is None or (limit is not None and size > limit):
                too_long = True
                lines.clear()
            else:
                lines.append(text)
        if (eos or text == "") and (lines or too_long):
            yield start, None if too_long else "\n".join(lines)
            lines.clear()
            size = 0
            too_long = False
    if lines or too_long:
        yield start, None if too_long else "\n".join(lines)


@contextlib.contextmanager
def _corpus_output(path: Path) -> Iterator[IO[str]]:
    """Publish a complete file exclusively, even if two converters race."""
    if str(path) == "-":
        yield sys.stdout
        return
    if os.path.lexists(path):
        raise FileExistsError(f"output already exists: {path}")
    with tempfile.TemporaryDirectory(dir=path.parent, prefix=".pymecari-") as directory:
        staged = Path(directory) / "output"
        with staged.open("x", encoding="utf-8", newline="") as output:
            yield output
        # Windows rename already refuses existing destinations. POSIX rename replaces.
        if os.name == "nt":
            staged.rename(path)
        else:
            os.link(staged, path)


def _cmd_corpus(args: argparse.Namespace) -> int:
    """Process plain or mcorpus sentences and preserve native output delimiters."""
    input_path, output_path = Path(args.input), Path(args.output)
    mode = _corpus_input_format(input_path, args.input_format)
    if mode == "ltsv" and args.output_format not in ("mcorpus", "ltsv"):
        _err("LTSV input requires mcorpus or ltsv output.")
        return 2
    if mode == "plain" and (args.apply_markup_constraints or args.ignore_markup_pitch_accent):
        _err("markup options require corpus input")
        return 2
    if args.output != "-" and any(
        _same_file(output_path, Path(path))
        for path in (args.input, args.model_path)
        if path and path != "-"
    ):
        _err("output conflicts with the input or model file")
        return 2
    try:
        with _corpus_output(output_path) as output, contextlib.ExitStack() as stack:
            stream = (
                sys.stdin
                if args.input == "-"
                else stack.enter_context(input_path.open("r", encoding="utf-8"))
            )
            analyzer = stack.enter_context(
                Analyzer(args.model, model_path=args.model_path, offline=args.offline)
            )
            units = (
                _iter_ltsv_units(stream, args.max_text_chars)
                if mode == "ltsv"
                else _iter_corpus_units(stream, args.max_text_chars)
            )
            for index, text in units:
                try:
                    if text is None:
                        raise ValueError("text exceeds --max-text-chars")
                    result = analyzer.analyze_options(
                        text,
                        input_format=cast(Literal["plain", "corpus", "ltsv"], mode),
                        output_format=args.output_format,
                        normalize_input=args.normalize_input,
                        predict_accents=args.predict_accents,
                        apply_markup_constraints=args.apply_markup_constraints,
                        ignore_markup_pitch_accent=args.ignore_markup_pitch_accent,
                    )
                except (AnalysisError, ValueError) as exc:
                    if args.on_error == "skip":
                        _info(f"skipped line {index}: {exc}")
                        continue
                    raise _InputError(f"line {index}: {exc}") from exc
                if isinstance(result, str):
                    output.write(
                        result if args.output_format in ("ltsv", "mcorpus") else result + "\n"
                    )
                else:
                    output.write(json.dumps(result.to_dict(), ensure_ascii=False) + "\n")
    except (OSError, UnicodeError, _InputError) as exc:
        _err(str(exc))
        return 2
    return 0


def _cmd_diagnostics(args: argparse.Namespace) -> int:
    """Print one bounded upstream diagnostics JSON object per input line."""
    texts: Sequence[str] | Iterator[str] = args.text or (line.rstrip("\r\n") for line in sys.stdin)
    try:
        with Analyzer(args.model, model_path=args.model_path, offline=args.offline) as analyzer:
            for text in texts:
                report = analyzer.diagnostics(text, max_output_bytes=args.max_output_bytes)
                sys.stdout.write(json.dumps(report, ensure_ascii=False) + "\n")
    except (PymecariError, ValueError, TypeError) as exc:
        _err(str(exc))
        return 2
    return 0


def _cmd_nbest(args: argparse.Namespace) -> int:
    """Print opt-in native N-best candidates as JSON lines."""
    texts: Sequence[str] | Iterator[str] = args.text or (line.rstrip("\r\n") for line in sys.stdin)
    try:
        with Analyzer(args.model, model_path=args.model_path, offline=args.offline) as analyzer:
            for text in texts:
                kwargs = {"k": args.k}
                if args.max_output_bytes:
                    kwargs["max_output_bytes"] = args.max_output_bytes
                candidates = analyzer.analyze_nbest(text, **kwargs)
                sys.stdout.write(
                    json.dumps(
                        {
                            "text": text,
                            "candidates": [candidate.to_dict() for candidate in candidates],
                        },
                        ensure_ascii=False,
                    )
                    + "\n"
                )
    except (PymecariError, ValueError, TypeError) as exc:
        _err(str(exc))
        return 2
    return 0


def _cmd_ambiguity(args: argparse.Namespace) -> int:
    """Print raw N-best disagreement spans as JSON lines."""
    texts: Sequence[str] | Iterator[str] = args.text or (line.rstrip("\r\n") for line in sys.stdin)
    try:
        with Analyzer(args.model, model_path=args.model_path, offline=args.offline) as analyzer:
            for text in texts:
                kwargs = {"k": args.k}
                if args.max_output_bytes:
                    kwargs["max_output_bytes"] = args.max_output_bytes
                report = analyzer.analyze_ambiguity(text, **kwargs)
                sys.stdout.write(json.dumps(report.to_dict(), ensure_ascii=False) + "\n")
    except (PymecariError, ValueError, TypeError) as exc:
        _err(str(exc))
        return 2
    return 0


def _tenji_result_dict(result: TenjiResult) -> dict[str, Any]:
    """Serialize a Tenji result while keeping byte and code-point offsets explicit."""

    return {
        "input": result.input,
        "output": result.output,
        "stage": result.stage,
        "supported_prefix_bytes": result.supported_prefix_bytes,
        "diagnostics": result.diagnostics,
        "edits": [
            {
                "source_byte_start": span.source_byte_start,
                "source_byte_end": span.source_byte_end,
                "destination_byte_start": span.destination_byte_start,
                "destination_byte_end": span.destination_byte_end,
                "source_codepoint_start": span.source_codepoint_start,
                "source_codepoint_end": span.source_codepoint_end,
                "destination_codepoint_start": span.destination_codepoint_start,
                "destination_codepoint_end": span.destination_codepoint_end,
                "changed": span.changed,
            }
            for span in result.edits
        ],
    }


def _cmd_tenji(args: argparse.Namespace) -> int:  # noqa: PLR0912, PLR0915
    texts: Sequence[str] | Iterator[str] = args.text or (line.rstrip("\r\n") for line in sys.stdin)
    operation = args.operation
    custom = bool(args.profile or args.user_dict or args.overrides or args.explain)
    if custom and (operation != "japanese-to-tenji" or (args.profile and args.user_dict)):
        _err("use japanese-to-tenji with one of --profile and --user-dict")
        return 2
    line_number = 0
    override_lines: IO[str] | None = None
    converter: TenjiConverter | None = None
    convert: Callable[[str], TenjiResult]
    try:
        dictionary, _ = _load_user_dict(args.user_dict)
        if args.overrides:
            override_lines = args.overrides.open(encoding="utf-8-sig")
        if operation == "kana-to-tenji":
            convert = kana_to_tenji
        elif operation == "tenji-to-hiragana":
            convert = tenji_to_hiragana
        else:
            converter = TenjiConverter(
                mecari_model_path=args.model_path,
                whitespace_model_path=args.whitespace_model_path,
                pron_aligner_model_path=args.pron_aligner_model_path,
                use_pron_aligner=args.use_pron_aligner,
                offline=args.offline,
                max_decompressed_bytes=args.max_decompressed_bytes,
            )
            convert = (
                converter.japanese_to_kana_for_tenji
                if operation == "japanese-to-kana"
                else converter.japanese_to_tenji
            )
        for text in texts:
            line_number += 1
            if len(text) > args.max_text_chars:
                raise AnalysisError(
                    f"text has {len(text):,} characters, exceeding "
                    f"--max-text-chars {args.max_text_chars:,}"
                )
            if custom and converter is not None:
                rules = (
                    profiles.profile([text], groups=args.profile) if args.profile else dictionary
                )
                raw = json.loads(next(override_lines, "")) if override_lines is not None else []
                if not isinstance(raw, list):
                    raise ValueError("expected an array of partial overrides per line")
                overrides = [ReadingOverride(**item) for item in raw]
                matches = rules.find(text) if rules else []
                matches = [
                    m
                    for m in matches
                    if not any(o.start < m.end and m.start < o.end for o in overrides)
                ]
                edited = converter.japanese_to_tenji_with_overrides(text, [*matches, *overrides])
                payload = asdict(edited)
                payload["output"] = edited.output
                if args.explain:
                    payload["dictionary"] = [asdict(m) for m in matches]
                    payload["explicit"] = raw
                print(_dumps(payload))
            else:
                result = convert(text)
                sys.stdout.write(_dumps(_tenji_result_dict(result)) + "\n")
        if override_lines is not None and next(override_lines, None) is not None:
            raise ValueError("more override lines than inputs")
    except (ValueError, TypeError, OSError) as exc:
        _err(
            f"tenji line {line_number}: {exc}. Check line counts, kana and aligned character ranges"
        )
        return 2
    finally:
        if override_lines is not None:
            override_lines.close()
        if converter is not None:
            converter.close()
    return 0


def _cmd_download(args: argparse.Namespace) -> int:
    names = args.models or list(models.MODELS)
    for name in names:
        path = models.download_model(name, progress=not args.quiet)
        _info(f"{name}: {path}")
    return 0


def _cmd_info(args: argparse.Namespace) -> int:
    from . import __version__, _memory, _native  # noqa: PLC0415

    info: dict[str, Any] = {
        "pymecari": __version__,
        "python": sys.version.split()[0],
        "cache_dir": str(models.cache_dir()),
        "usable_cpus": usable_cpu_count(),
        "cpu": _cpu.cpu_report(),
        "memory": _memory.memory_report(),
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
    from .training_kit import is_supported_platform  # noqa: PLC0415

    info["training_platform_supported"] = is_supported_platform()
    sys.stdout.write(json.dumps(info, ensure_ascii=False, indent=2) + "\n")
    return 0


# --------------------------------------------------------------------------- main


def _err(msg: str) -> None:
    _diagnostics.error(msg)


def _info(msg: str) -> None:
    sys.stderr.write(f"pymecari: {msg}\n")


def _add_model_args(p: argparse.ArgumentParser) -> None:
    p.add_argument(
        "--user-dict",
        default=None,
        metavar="FILE",
        help="UTF-8 user dictionary (TSV, CSV or *.context.json for contextual rules)",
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


def _positive_int(value: str) -> int:
    try:
        n = int(value)
    except ValueError:
        raise argparse.ArgumentTypeError(f"not an integer: {value!r}") from None
    if n < 1:
        raise argparse.ArgumentTypeError(f"must be positive: {value!r}")
    return n


def _workers_arg(value: str) -> int | str:
    return "auto" if value == "auto" else _positive_int(value)


def _memory_arg(value: str) -> int:
    from ._memory import parse_bytes  # noqa: PLC0415

    try:
        return parse_bytes(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(str(exc)) from exc


def build_parser() -> argparse.ArgumentParser:  # noqa: PLR0915
    ap = argparse.ArgumentParser(
        prog="pymecari",
        description="Unofficial command line tool for Google Mecari (via pymecari).",
    )
    sub = ap.add_subparsers(dest="command", required=True)

    _cache_cli.register(
        sub.add_parser("cache", help="inspect, export, import or remove cached models")
    )
    p = sub.add_parser("preprocess", help="analyze a large file in order, with resume")
    p.add_argument(
        "input",
        help="input file (txt: one text per line; jsonl; csv; tsv; parquet; arrow) or -",
    )
    p.add_argument(
        "--input-file",
        action="append",
        default=[],
        metavar="PATH|GLOB",
        help="additional input file(s), in argument order; globs are sorted (requires --workers)",
    )
    p.add_argument("-o", "--output", required=True, help="output file or - for stdout")
    p.add_argument(
        "--format",
        choices=("auto", *INPUT_FORMATS),
        default="auto",
        help="input format (default: from the file name, else txt)",
    )
    p.add_argument(
        "--output-format",
        choices=OUTPUT_FORMATS,
        default=None,
        help="output format (default: from the output file name, else the input format for "
        "csv / tsv / parquet / arrow input, else jsonl)",
    )
    p.add_argument(
        "--compression",
        choices=COMPRESSIONS,
        default="auto",
        help="compression of text input (default: detected; zstd needs Python 3.14+ "
        "or the zstandard package)",
    )
    p.add_argument(
        "--row-group-size",
        type=int,
        default=DEFAULT_ROW_GROUP_SIZE,
        metavar="N",
        help=f"rows per Parquet row group / Arrow record batch (default: {DEFAULT_ROW_GROUP_SIZE})",
    )
    p.add_argument(
        "--text-field",
        default="text",
        help="JSONL key or CSV/TSV/Parquet/Arrow column with the text",
    )
    p.add_argument(
        "--fields",
        default="pron",
        help=f"comma-separated output fields: {', '.join(FIELDS)} (default: pron)",
    )
    p.add_argument("--prosody-style", default="piper-plus", choices=("piper-plus", "espnet"))
    p.add_argument(
        "--whitespace-model-path",
        default=None,
        help="Tenji whitespace model path when --fields includes a Tenji field",
    )
    p.add_argument(
        "--pron-aligner-model-path",
        default=None,
        help="optional Tenji pronunciation aligner model path",
    )
    p.add_argument(
        "--use-pron-aligner",
        action="store_true",
        help="load the pronunciation aligner for Tenji fields",
    )
    p.add_argument(
        "--max-decompressed-bytes",
        type=_memory_arg,
        default=0,
        metavar="BYTES|MiB|GiB",
        help="maximum Tenji model decompression size (0 uses the native default)",
    )
    p.add_argument("--batch-size", type=int, default=DEFAULT_BATCH_SIZE)
    p.add_argument(
        "--max-text-chars",
        type=int,
        default=None,
        help="stop before inference when decoded text exceeds N characters (default: unlimited)",
    )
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
    p.add_argument(
        "--retry-errors",
        action="store_true",
        help="only process rows with a nonempty error from a prior --on-error "
        "record output; requires --replace-fields --on-error record",
    )
    p.add_argument(
        "--on-input-error",
        choices=("fail", "skip"),
        default="fail",
        help="malformed input records (bad JSON, missing text field, wrong column count): "
        "stop, or drop them and count them",
    )
    p.add_argument(
        "--replace-fields",
        action="store_true",
        help="allow input keys / columns named like an output field (pron, moras, ...) "
        "and replace them (refused by default)",
    )
    p.add_argument("--limit", type=int, default=None, help="process at most N records")
    p.add_argument(
        "--memory-limit",
        type=_memory_arg,
        default=None,
        metavar="BYTES|MiB|GiB",
        help="advisory total preprocessing memory budget (e.g. 2GiB), not an OS limit; "
        "caps auto workers and batch size using estimates; long records/wide columns may exceed it",
    )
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
    p.add_argument(
        "--workers",
        type=_workers_arg,
        default=None,
        metavar="N|auto",
        help="split the input into shards processed by N worker processes, then merge "
        "(same output as one process); TXT/JSONL/CSV/TSV, Parquet and Arrow IPC files; "
        "auto: usable CPU and available memory budgets (see pymecari info)",
    )
    p.add_argument(
        "--shards",
        type=_positive_int,
        default=None,
        metavar="N",
        help="with --workers: requested shard count (text: workers; columnar: up to workers x 4)",
    )
    _add_model_args(p)
    p.set_defaults(func=_cmd_preprocess)

    p = sub.add_parser("analyze", help="analyze texts (arguments or stdin) to JSON lines")
    p.add_argument("text", nargs="*")
    p.add_argument("--fields", default="full", help="'full' (default) or fields as in preprocess")
    _add_model_args(p)
    _reading_options(p)
    p.add_argument("--progress", action="store_true")
    p.add_argument("--table", action="store_true", help="tab-separated JSON cells")
    p.add_argument("--config", type=Path, help="JSON settings override CLI options")
    p.set_defaults(func=_cmd_analyze)

    p = sub.add_parser(
        "corpus",
        help="process plain or mcorpus lines with explicit options",
    )
    p.add_argument("input", help="input file or - for stdin")
    p.add_argument("-o", "--output", default="-", help="output file or - for stdout")
    p.add_argument(
        "--input-format",
        choices=("plain", "corpus", "ltsv", "detect"),
        default="detect",
        help="plain lines, mcorpus sentences, or LTSV corpus blocks. Detect uses suffix",
    )
    p.add_argument(
        "--output-format",
        choices=("json", "compact", "pron", "mcorpus", "ltsv"),
        default="ltsv",
    )
    p.add_argument("--normalize-input", action=argparse.BooleanOptionalAction, default=True)
    p.add_argument("--predict-accents", action=argparse.BooleanOptionalAction, default=True)
    p.add_argument("--apply-markup-constraints", action="store_true")
    p.add_argument("--ignore-markup-pitch-accent", action="store_true")
    p.add_argument("--on-error", choices=("fail", "skip"), default="fail")
    p.add_argument(
        "--max-text-chars",
        type=_positive_int,
        default=1 << 20,
        help="maximum characters per sentence including internal LTSV newlines (default 1048576)",
    )
    _add_model_args(p)
    p.set_defaults(func=_cmd_corpus)

    p = sub.add_parser(
        "diagnostics",
        help="print bounded upstream analyzer diagnostics as JSON lines",
    )
    p.add_argument("text", nargs="*")
    p.add_argument(
        "--max-output-bytes",
        type=_memory_arg,
        default=0,
        metavar="BYTES|MiB|GiB",
        help="diagnostics JSON limit (default: 1MiB, maximum: 16MiB)",
    )
    _add_model_args(p)
    p.set_defaults(func=_cmd_diagnostics)

    p = sub.add_parser(
        "nbest",
        help="print opt-in native N-best reading candidates as JSON lines",
    )
    p.add_argument("text", nargs="*", help="text arguments; read UTF-8 lines from stdin if omitted")
    p.add_argument("-k", type=_positive_int, default=5, help="maximum candidate count (1-64)")
    p.add_argument(
        "--max-output-bytes",
        type=_memory_arg,
        default=0,
        metavar="BYTES|MiB|GiB",
        help="candidate JSON limit (default: native limit)",
    )
    _add_model_args(p)
    p.set_defaults(func=_cmd_nbest)

    p = sub.add_parser(
        "ambiguity",
        help="print raw N-best disagreement spans as JSON lines",
    )
    p.add_argument("text", nargs="*", help="text arguments; read UTF-8 lines from stdin if omitted")
    p.add_argument(
        "-k",
        type=_positive_int,
        default=5,
        help="candidate count used for disagreement detection (1-64)",
    )
    p.add_argument(
        "--max-output-bytes",
        type=_memory_arg,
        default=0,
        metavar="BYTES|MiB|GiB",
        help="candidate JSON limit (default: native limit)",
    )
    _add_model_args(p)
    p.set_defaults(func=_cmd_ambiguity)

    p = sub.add_parser(
        "tenji",
        help="convert Japanese text, kana, or Unicode braille using Google Tenji",
    )
    p.add_argument(
        "operation",
        choices=(
            "japanese-to-kana",
            "japanese-to-tenji",
            "kana-to-tenji",
            "tenji-to-hiragana",
        ),
        help="conversion to perform",
    )
    p.add_argument("text", nargs="*", help="text arguments; read UTF-8 lines from stdin if omitted")
    p.add_argument(
        "--model-path",
        default=None,
        help="mecari_tenji.bin path for Japanese input (otherwise use the model cache)",
    )
    p.add_argument(
        "--whitespace-model-path",
        default=None,
        help="ja_tenji_whitespace.bin path (otherwise use the model cache)",
    )
    p.add_argument(
        "--pron-aligner-model-path",
        default=None,
        help="optional mecari_pron_aligner.bin path for detailed alignment",
    )
    p.add_argument(
        "--use-pron-aligner",
        action="store_true",
        help="load the cached pronunciation aligner for Japanese conversion",
    )
    p.add_argument(
        "--offline",
        action="store_const",
        const=True,
        default=None,
        help="never download Tenji models (same as PYMECARI_OFFLINE=1)",
    )
    p.add_argument(
        "--max-decompressed-bytes",
        type=_memory_arg,
        default=0,
        metavar="BYTES|MiB|GiB",
        help="maximum native model decompression size (0 uses the library default)",
    )
    p.add_argument(
        "--max-text-chars",
        type=_positive_int,
        default=1_000_000,
        help="reject an input line longer than N characters (default: 1,000,000)",
    )
    _reading_options(p)
    p.add_argument("--user-dict")
    p.add_argument(
        "--overrides", type=Path, help="one JSON array of partial overrides per input line"
    )
    p.set_defaults(func=_cmd_tenji)

    p = sub.add_parser("download", help="download models into the cache")
    p.add_argument(
        "models",
        nargs="*",
        help="model names (default: every model in pymecari.MODELS, tenji included)",
    )
    p.add_argument("-q", "--quiet", action="store_true")
    p.set_defaults(func=_cmd_download)

    from . import _review_cli, _training  # noqa: PLC0415 - CLI only

    _review_cli.register(
        sub.add_parser("readings", help="manage profiles, corrections and trained models")
    )

    from . import _review_index_cli  # noqa: PLC0415 - CLI only

    _review_index_cli.register(
        sub.add_parser(
            "review-dataset",
            help="build and page a SQLite sidecar for opt-in dataset review",
        )
    )

    _training.register(
        sub.add_parser("train", help="validate or train a local pronunciation model")
    )
    p = sub.add_parser("doctor", help="check native library and verified models offline")
    p.add_argument("-m", "--model", action="append", help="repeat to check several models")
    p.set_defaults(func=_diagnostics.doctor)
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


def _configure(args: argparse.Namespace) -> bool:
    if getattr(args, "config", None):
        try:
            options = json.loads(args.config.read_text(encoding="utf-8-sig"))
            allowed = {
                "model",
                "user_dict",
                "profile",
                "fields",
                "offline",
                "threads",
                "explain",
                "table",
                "progress",
            }
            if not isinstance(options, dict) or set(options) - allowed:
                raise ValueError("unexpected config keys")
            for key, value in options.items():
                if key == "profile":
                    if not isinstance(value, list) or not all(
                        g in profiles.AVAILABLE_GROUPS for g in value
                    ):
                        raise ValueError("unknown profile group")
                elif key == "threads":
                    if type(value) is not int:
                        raise ValueError("threads must be an integer")
                elif key in {"model", "user_dict", "fields"}:
                    if not isinstance(value, str):
                        raise ValueError(f"expected string for {key}")
                elif type(value) is not bool:
                    raise ValueError(f"expected boolean for {key}")
                # A false default must still honor --offline and PYMECARI_OFFLINE.
                if key != "offline" or value:
                    setattr(args, key, value)
        except (ValueError, OSError) as exc:
            _err(f"--config: {exc}")
            return False
    return True


def main(argv: Sequence[str] | None = None) -> int:  # noqa: PLR0911
    parser = build_parser()
    args = parser.parse_args(argv)
    if not _configure(args):
        return 2
    for name in ("threads", "batch_size", "checkpoint_every", "row_group_size", "max_text_chars"):
        value = getattr(args, name, None)
        if value is not None and value < (0 if name == "threads" else 1):
            _err(f"--{name.replace('_', '-')} must be positive")
            return 2
    func: Callable[[argparse.Namespace], int] = args.func
    try:
        if args.command in {"preprocess", "train"}:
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
