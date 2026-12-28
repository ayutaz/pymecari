"""Parquet / Arrow IPC input and output for ``pymecari preprocess``.

pyarrow is optional (``pip install "pymecari[parquet]"``) and imported only when
one of these formats is used, never when pymecari is imported.

Input row buffers are bounded by record batches (Parquet: row groups); footer and
checkpoint metadata can still grow with the group/part count. A resumed run starts
at an input row: Parquet
row groups before it are skipped from the footer metadata without being read.

Output is staged in ``<output>.parts/`` as Arrow IPC stream files, one per
checkpoint (``part-000000.arrows``, ...; written as ``*.tmp`` and renamed when
complete). A checkpoint lists the committed parts with their row counts and sizes,
so ``--resume`` continues after the last committed part without reading the output
again. When the run completes, the parts are assembled into ``<output>`` (written as
``<output>.tmp`` and renamed) in row groups (Parquet) / record batches (Arrow) of
exactly ``row_group_size`` rows, so the file does not depend on where a run was
interrupted: a resumed run writes the same bytes as an uninterrupted one.
"""

from __future__ import annotations

import contextlib
import os
import re
import shutil
import sys
from collections.abc import Callable, Iterator, Sequence
from pathlib import Path
from typing import Any, cast

from .errors import PymecariError

__all__ = [
    "ARROW_FORMATS",
    "ArrowError",
    "ArrowInput",
    "ArrowInputError",
    "ArrowSink",
    "Row",
    "generated_types",
    "jsonl_checker",
    "jsonl_schema",
    "parts_dir",
    "pyarrow",
    "pyarrow_version",
    "remove_parts",
    "schema_from_bytes",
    "schema_to_bytes",
    "text_schema",
]

ARROW_FORMATS = ("parquet", "arrow")
#: Rows per record batch read from the input (larger batches are sliced).
READ_BATCH_ROWS = 2048
#: Output rows buffered before they are written to the current part file.
FLUSH_ROWS = 4096
#: JSONL records the Arrow schema of JSONL input is inferred from (Arrow output).
JSONL_SCHEMA_SAMPLE = 1000
_PART_RE = re.compile(r"part-(\d{6})\.arrows(\.tmp)?")
_INSTALL_HINT = 'pip install "pymecari[parquet]"'
_WINDOWS_JUNCTION_TAG = 0xA0000003  # stat.IO_REPARSE_TAG_MOUNT_POINT (also on Python 3.11)


class ArrowError(PymecariError):
    """pyarrow is missing or an Arrow file cannot be used (a usage error)."""


class ArrowInputError(ArrowError):
    """The input cannot be read or converted (bad schema, values of another type)."""


def pyarrow() -> Any:
    """The ``pyarrow`` module, with ``pyarrow.parquet`` loaded (raises :class:`ArrowError`)."""
    try:
        import pyarrow as pa  # noqa: PLC0415
        import pyarrow.parquet  # noqa: PLC0415
    except ImportError as exc:
        raise ArrowError(
            f"Parquet and Arrow files need pyarrow, which is not installed ({exc}): {_INSTALL_HINT}"
        ) from exc
    return pa


def prepare_worker_arrow() -> None:
    """Load Arrow's optional conversion dependencies before native inference.

    On Windows the first Python sequence conversion can load pandas and
    timezone extensions. Initialize in a consistent order for both readers and writers.
    Let Arrow handle the absence of pandas just as it does for real rows.
    """
    pa = pyarrow()
    pa.array([0], type=pa.int64())


def pyarrow_version() -> str:
    return str(pyarrow().__version__)


# --------------------------------------------------------------------------- types


def generated_types() -> dict[str, Any]:
    """Arrow types of the generated output fields (keys as in the output)."""
    pa = pyarrow()
    s, i32, b = pa.string(), pa.int32(), pa.bool_()
    strings = pa.list_(s)
    part = pa.struct(
        [
            ("pron", s),
            ("moras", strings),
            ("is_special", b),
            ("is_foreign_script", b),
            ("has_accent", b),
            ("phrase_start", b),
            ("accent_type", i32),
        ]
    )
    offsets = [
        "start",
        "end",
        "byte_start",
        "byte_end",
        "norm_start",
        "norm_end",
        "norm_byte_start",
        "norm_byte_end",
    ]
    token = pa.struct(
        [
            ("surface", s),
            ("normalized_surface", s),
            ("leading_whitespace", s),
            *[(name, i32) for name in offsets],
            ("is_semiotic", b),
            ("semiotic_type", s),
            ("pron", s),
            ("pron_parts", pa.list_(part)),
        ]
    )
    phrase = pa.struct([("pron", s), ("accent_type", i32), ("mora_count", i32)])
    edit = pa.struct(
        [
            ("source_byte_start", i32),
            ("source_byte_end", i32),
            ("destination_byte_start", i32),
            ("destination_byte_end", i32),
            ("source_codepoint_start", i32),
            ("source_codepoint_end", i32),
            ("destination_codepoint_start", i32),
            ("destination_codepoint_end", i32),
            ("changed", b),
        ]
    )
    return {
        "pron": s,
        "moras": strings,
        "accent_phrases": pa.list_(phrase),
        "phonemes": strings,
        "prosody": strings,
        "normalized_text": s,
        "tokens": pa.list_(token),
        "tenji_kana": s,
        "tenji": s,
        "tenji_kana_edits": pa.list_(edit),
        "tenji_edits": pa.list_(edit),
        "tenji_hiragana": s,
        "tenji_hiragana_edits": pa.list_(edit),
        "error": s,
    }


def text_schema(names: Sequence[str]) -> Any:
    """Schema of text input columns (TXT: ``text``; CSV / TSV: the header), all strings."""
    pa = pyarrow()
    return pa.schema([(name, pa.string()) for name in names])


def schema_to_bytes(schema: Any) -> bytes:
    """Serialize an Arrow schema without any record batches.

    The worker launcher uses this small IPC schema message to freeze the input
    schema before splitting text input.  Keeping the payload as bytes makes it
    safe to pass through ``multiprocessing`` on every supported platform.
    """
    pa = pyarrow()
    sink = pa.BufferOutputStream()
    writer = pa.ipc.new_stream(sink, schema)
    writer.close()
    return cast(bytes, sink.getvalue().to_pybytes())


def schema_from_bytes(data: bytes) -> Any:
    """Read a schema produced by :func:`schema_to_bytes`."""
    pa = pyarrow()
    try:
        return pa.ipc.open_stream(pa.py_buffer(data)).schema
    except (pa.ArrowException, TypeError, ValueError) as exc:
        raise ArrowInputError(f"invalid serialized Arrow schema: {exc}") from exc


def _map_type(t: Any, fn: Callable[[Any], Any]) -> Any:
    """``t`` with ``fn`` applied to every leaf type (lists and structs are rebuilt)."""
    pa = pyarrow()
    if pa.types.is_list(t):
        return pa.list_(t.value_field.with_type(_map_type(t.value_type, fn)))
    if pa.types.is_large_list(t):
        return pa.large_list(t.value_field.with_type(_map_type(t.value_type, fn)))
    if pa.types.is_struct(t):
        return pa.struct([f.with_type(_map_type(f.type, fn)) for f in t])
    return fn(t)


def _without_dictionaries(schema: Any) -> Any:
    """``schema`` with dictionary types replaced by their value types.

    The Arrow IPC file format allows one dictionary per column, while input batches
    (and row groups) each carry their own.
    """
    pa = pyarrow()

    def plain(t: Any) -> Any:
        return t.value_type if pa.types.is_dictionary(t) else t

    fields = [f.with_type(_map_type(f.type, plain)) for f in schema]
    return pa.schema(fields, metadata=schema.metadata)


def _valid_utf8(value: Any) -> Any:
    """``value`` with lone surrogates (invalid UTF-8 read from text input) as U+FFFD."""
    if isinstance(value, str):
        try:
            return value.encode("utf-8", "surrogateescape").decode("utf-8", "replace")
        except UnicodeEncodeError:  # a surrogate that is not an escaped byte ("\ud800" in JSON)
            return value.encode("utf-8", "replace").decode("utf-8")
    if isinstance(value, list):
        return [_valid_utf8(v) for v in value]
    if isinstance(value, dict):
        return {k: _valid_utf8(v) for k, v in value.items()}
    return value


# --------------------------------------------------------------------------- JSONL schema


def jsonl_schema(sample: Sequence[dict[str, Any]], text_field: str) -> Any:
    """Arrow schema of JSONL records, inferred from ``sample`` (the first records).

    Columns are the keys in order of first appearance. A column that is ``null`` in
    every sampled record becomes a string column.
    """
    pa = pyarrow()
    names: dict[str, None] = {}
    for obj in sample:
        for key in obj:
            names.setdefault(key)
    names.setdefault(text_field)

    def denull(t: Any) -> Any:
        return pa.string() if pa.types.is_null(t) else t

    fields = []
    for name in names:
        values = [obj.get(name) for obj in sample]
        try:
            try:
                arr = pa.array(values)
            except UnicodeEncodeError:
                arr = pa.array(_valid_utf8(values))
        except (ValueError, TypeError, OverflowError) as exc:
            raise ArrowInputError(
                f"JSONL key {name!r} has values of different types in the first "
                f"{len(sample)} records ({exc}); Arrow columns have one type. Write JSONL "
                "or CSV output, or convert the file to Parquet with a fixed schema first"
            ) from exc
        fields.append(pa.field(name, _map_type(arr.type, denull)))
    return pa.schema(fields)


def jsonl_checker(schema: Any, sample_size: int) -> Callable[[dict[str, Any]], str | None]:
    """A check of one JSONL record against ``schema`` (keys and top-level value types).

    Returns an error message, or ``None`` when the record fits. Values inside lists
    and objects are checked when the output is written.
    """
    pa = pyarrow()

    kinds: list[tuple[Callable[[Any], bool], Callable[[Any], bool], str]] = [
        (pa.types.is_string, lambda v: isinstance(v, str), "a string"),
        (pa.types.is_large_string, lambda v: isinstance(v, str), "a string"),
        (pa.types.is_boolean, lambda v: isinstance(v, bool), "a boolean"),
        (
            pa.types.is_integer,
            lambda v: isinstance(v, int) and not isinstance(v, bool),
            "an integer",
        ),
        (
            pa.types.is_floating,
            lambda v: isinstance(v, int | float) and not isinstance(v, bool),
            "a number",
        ),
        (pa.types.is_list, lambda v: isinstance(v, list), "an array"),
        (pa.types.is_large_list, lambda v: isinstance(v, list), "an array"),
        (pa.types.is_struct, lambda v: isinstance(v, dict), "an object"),
    ]

    def kind(t: Any) -> tuple[Callable[[Any], bool], str]:
        for test, ok, name in kinds:
            if test(t):
                return ok, name
        return (lambda v: True), str(t)

    checks = {f.name: kind(f.type) for f in schema}

    def check(obj: dict[str, Any]) -> str | None:
        for key, value in obj.items():
            entry = checks.get(key)
            if entry is None:
                return (
                    f"key {key!r} is not in the Arrow schema inferred from the first "
                    f"{sample_size} records"
                )
            ok, expected = entry
            if value is not None and not ok(value):
                return (
                    f"key {key!r} is {type(value).__name__}, not {expected} as in the "
                    f"first {sample_size} records"
                )
        return None

    return check


# --------------------------------------------------------------------------- input


class _Batch:
    """An input record batch; its rows as Python dicts are made on first use."""

    __slots__ = ("_rows", "batch")

    def __init__(self, batch: Any) -> None:
        self.batch = batch
        self._rows: list[dict[str, Any]] | None = None

    def rows(self) -> list[dict[str, Any]]:
        if self._rows is None:
            try:
                self._rows = self.batch.to_pylist()
            except (ValueError, TypeError, OverflowError) as exc:  # ArrowInvalid, ...
                raise ArrowInputError(
                    f"cannot convert input values for JSONL / CSV output: {exc}"
                ) from exc
        return self._rows


class Row:
    """One input row: ``index`` in its batch and ``row`` (0-based) in the input."""

    __slots__ = ("holder", "index", "row")

    def __init__(self, holder: _Batch, index: int, row: int) -> None:
        self.holder = holder
        self.index = index
        self.row = row

    def as_dict(self) -> dict[str, Any]:
        return self.holder.rows()[self.index]


def _is_ipc_file(path: Path) -> bool:
    with open(path, "rb") as f:
        return f.read(6) == b"ARROW1"


class ArrowInput:
    """A Parquet or Arrow IPC (file or stream) input, read in record batches."""

    def __init__(self, path: Path, fmt: str, text_field: str, *, use_threads: bool = True) -> None:
        pa = pyarrow()
        self.text_field = text_field
        self._use_threads = use_threads
        self._closers: list[Callable[[], None]] = []
        self._parquet: Any = None
        self._ipc_file: Any = None
        self._ipc_stream: Any = None
        stdin = str(path) == "-"
        if fmt == "parquet":
            if stdin:
                raise ArrowInputError("Parquet input must be a file, not stdin")
            import pyarrow.parquet as pq  # noqa: PLC0415

            try:
                self._parquet = pq.ParquetFile(str(path))
            except (pa.ArrowException, ValueError) as exc:
                raise ArrowInputError(f"not a readable Parquet file: {exc}") from exc
            self._closers.append(self._parquet.close)
            self.schema = self._parquet.schema_arrow
        else:
            try:
                if stdin:
                    self._ipc_stream = pa.ipc.open_stream(sys.stdin.buffer)
                    self.schema = self._ipc_stream.schema
                else:
                    source = pa.OSFile(str(path), "rb")
                    self._closers.append(source.close)
                    if _is_ipc_file(path):
                        self._ipc_file = pa.ipc.open_file(source)
                        self.schema = self._ipc_file.schema
                    else:
                        self._ipc_stream = pa.ipc.open_stream(source)
                        self.schema = self._ipc_stream.schema
            except (pa.ArrowException, ValueError) as exc:
                self.close()
                raise ArrowInputError(f"not a readable Arrow IPC file or stream: {exc}") from exc
        try:
            self._check_schema(pa)
        except ArrowInputError:
            self.close()
            raise

    def _check_schema(self, pa: Any) -> None:
        names = list(self.schema.names)
        dup = sorted({n for n in names if names.count(n) > 1})
        if dup:
            raise ArrowInputError(f"duplicate column names {dup}")
        if self.text_field not in names:
            raise ArrowInputError(f"column {self.text_field!r} not in the columns {names}")
        self.text_index = names.index(self.text_field)
        t = self.schema.field(self.text_index).type
        if pa.types.is_dictionary(t):
            t = t.value_type
        is_view = getattr(pa.types, "is_string_view", lambda _: False)
        if not (pa.types.is_string(t) or pa.types.is_large_string(t) or is_view(t)):
            raise ArrowInputError(f"column {self.text_field!r} has type {t}, not a string type")
        self.names = names

    def close(self) -> None:
        for close in reversed(self._closers):
            with contextlib.suppress(Exception):  # a reader that failed to open
                close()
        self._closers.clear()

    def boundaries(self, n: int) -> list[int]:
        """At most ``n`` contiguous shards at row-group / IPC file batch boundaries.

        Parquet uses only footer metadata. IPC files inspect one batch at a time;
        streams lack a random-access index and cannot be sharded this way.
        """
        if self._parquet is not None:
            meta = self._parquet.metadata
            sizes = [meta.row_group(i).num_rows for i in range(meta.num_row_groups)]
        elif self._ipc_file is not None:
            reader = self._ipc_file
            try:
                sizes = [reader.get_batch(i).num_rows for i in range(reader.num_record_batches)]
            except pyarrow().ArrowException as exc:
                raise ArrowInputError(f"cannot read IPC batch boundaries: {exc}") from exc
        else:
            raise ArrowInputError(
                "--workers needs an Arrow IPC file, not an IPC stream; "
                "convert to an IPC file or Parquet, or run without --workers"
            )
        total = sum(sizes)
        cuts = [0]
        row = 0
        target = 1
        for size in sizes:
            row += size
            if target < n and row * n >= total * target:
                if cuts[-1] < row < total:
                    cuts.append(row)
                while target < n and row * n >= total * target:
                    target += 1
        cuts.append(total)
        return cuts

    def _all_batches(self, start: int, end: int | None = None) -> Iterator[tuple[Any, int]]:
        """Record batches from row ``start`` on, with the input row of their first row."""
        if self._parquet is not None:
            meta = self._parquet.metadata
            first = 0
            group = 0
            while group < meta.num_row_groups and first + meta.row_group(group).num_rows <= start:
                first += meta.row_group(group).num_rows
                group += 1
            if group < meta.num_row_groups:
                groups = []
                row = first
                while group < meta.num_row_groups and (end is None or row < end):
                    groups.append(group)
                    row += meta.row_group(group).num_rows
                    group += 1
                batches = self._parquet.iter_batches(
                    batch_size=READ_BATCH_ROWS, row_groups=groups, use_threads=self._use_threads
                )
                yield from self._from(batches, first, start, end)
            elif start > first:
                raise ArrowInputError(f"the input has {first:,} rows, the checkpoint {start:,}")
            return
        if self._ipc_file is not None:
            reader = self._ipc_file
            batches = (reader.get_batch(i) for i in range(reader.num_record_batches))
        else:
            batches = iter(self._ipc_stream)
        yield from self._from(batches, 0, start, end)

    @staticmethod
    def _from(
        batches: Iterator[Any], first: int, start: int, end: int | None = None
    ) -> Iterator[tuple[Any, int]]:
        row = first
        for batch in batches:
            n = batch.num_rows
            if row + n <= start:
                row += n
                continue
            offset = max(0, start - row)
            while offset < n:
                size = READ_BATCH_ROWS if end is None else min(READ_BATCH_ROWS, end - row - offset)
                if size <= 0:
                    return
                piece = batch.slice(offset, size)
                yield piece, row + offset
                offset += piece.num_rows
            row += n
            if end is not None and row >= end:
                return
        if row < start:
            raise ArrowInputError(f"the input has {row:,} rows, the checkpoint {start:,}")

    def records(
        self, start: int, bad: Callable[[str, str], None], end: int | None = None
    ) -> Iterator[tuple[Row, str]]:
        """``(row, text)`` from input row ``start`` on; a null text is a malformed record."""
        try:
            yield from self._records(start, bad, end)
        except pyarrow().ArrowException as exc:
            raise ArrowInputError(f"cannot read input batches: {exc}") from exc

    def _records(
        self, start: int, bad: Callable[[str, str], None], end: int | None
    ) -> Iterator[tuple[Row, str]]:
        for batch, first in self._all_batches(start, end):
            holder = _Batch(batch)
            texts = batch.column(self.text_index).to_pylist()
            for i, text in enumerate(texts):
                if text is None:
                    bad(f"row {first + i + 1}", f"field {self.text_field!r} is null")
                    continue
                yield Row(holder, i, first + i), text


# --------------------------------------------------------------------------- output


def parts_dir(output: Path) -> Path:
    return output.with_name(output.name + ".parts")


def _is_link(path: Path) -> bool:
    """Symlink or Windows directory junction; staging must stay in its own directory."""
    if path.is_symlink():
        return True
    try:
        return bool(getattr(path.lstat(), "st_reparse_tag", 0) == _WINDOWS_JUNCTION_TAG)
    except OSError:
        return False


def _fsync_dir(path: Path) -> None:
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


class ArrowSink:
    """Collects output rows and writes them to part files in ``<output>.parts/``.

    ``add`` buffers a row; buffered rows are written to the current part (an Arrow
    IPC stream, ``*.tmp``) every :data:`FLUSH_ROWS` rows. ``commit`` (at each
    checkpoint) writes the rows counted so far, closes the part and renames it.
    """

    def __init__(
        self,
        *,
        output: Path,
        in_schema: Any,
        keys: Sequence[str],
        replace_fields: bool,
    ) -> None:
        pa = pyarrow()
        self._pa = pa
        names = list(in_schema.names)
        generated = frozenset(keys)
        clash = [c for c in names if c in generated]
        if clash and not replace_fields:
            raise ArrowInputError(
                f"input columns {clash} have the names of output fields; rename them, "
                "or use --replace-fields to replace them"
            )
        dup = sorted({c for c in names if names.count(c) > 1})
        if dup:
            raise ArrowInputError(f"duplicate column names {dup} cannot be Arrow columns")
        self._keep = [i for i, c in enumerate(names) if c not in generated]
        self._keys = list(keys)
        types = generated_types()
        self._in_fields = [in_schema.field(i) for i in self._keep]
        fields = self._in_fields + [pa.field(k, types[k]) for k in self._keys]
        self.schema = pa.schema(fields, metadata=in_schema.metadata)
        self.dir = parts_dir(output)
        if _is_link(self.dir):
            raise ArrowError(f"staging directory is a link or junction: {self.dir}")
        #: Committed parts: ``{"file": name, "rows": n, "bytes": size}``.
        self.parts: list[dict[str, Any]] = []
        self.committed_rows = 0
        self._buf: list[tuple[Any, str, dict[str, Any]]] = []
        self._part_rows = 0
        self._file: Any = None
        self._writer: Any = None
        #: Set while a part file is written: an interruption there leaves it unusable.
        self.broken = False

    @property
    def part_bytes(self) -> int:
        return sum(int(p["bytes"]) for p in self.parts)

    # -- resume

    @staticmethod
    def validate_parts(directory: Path, parts: Any) -> list[dict[str, Any]]:
        """Validate checkpoint part names, counters and sizes without modifying files."""
        if _is_link(directory):
            raise ArrowError(f"staging directory is a link or junction: {directory}")
        if not isinstance(parts, list):
            raise ArrowError("the checkpoint is damaged (parts)")
        for i, part in enumerate(parts):
            ok = (
                isinstance(part, dict)
                and part.get("file") == f"part-{i:06d}.arrows"
                and all(
                    isinstance(part.get(k), int)
                    and not isinstance(part.get(k), bool)
                    and part[k] >= 0
                    for k in ("rows", "bytes")
                )
            )
            if not ok:
                raise ArrowError(f"the checkpoint is damaged (part {i}: {part!r})")
            path = directory / part["file"]
            if path.is_symlink():
                raise ArrowError(f"part file is a symbolic link: {path}")
            try:
                size = path.stat().st_size
            except OSError as exc:
                raise ArrowError(f"part file of the checkpoint is missing: {exc}") from exc
            if size != part["bytes"]:
                raise ArrowError(f"{path} has {size:,} bytes, the checkpoint {part['bytes']:,}")
        return list(parts)

    def resume(self, parts: Any) -> None:
        """Continue after the committed ``parts`` of a checkpoint (checked here)."""
        parts = self.validate_parts(self.dir, parts)
        if parts:
            first = self.dir / parts[0]["file"]
            with self._pa.OSFile(str(first), "rb") as source:
                schema = self._pa.ipc.open_stream(source).schema
            if not schema.equals(self.schema, check_metadata=True):
                raise ArrowError(f"{first} was written with another schema than this run's")
        listed = {p["file"] for p in parts}
        if self.dir.is_dir():
            for path in self.dir.iterdir():  # parts written after the checkpoint
                if _PART_RE.fullmatch(path.name) and path.name not in listed:
                    path.unlink()
        self.parts = list(parts)
        self.committed_rows = sum(int(p["rows"]) for p in parts)

    # -- writing

    def add(self, record: Any, text: str, values: dict[str, Any]) -> int:
        if len(self._buf) >= FLUSH_ROWS:
            self._flush()
        self._buf.append((record, text, values))
        return 1

    def _flush(self) -> None:
        if not self._buf:
            return
        table = self._table(self._buf)
        if self._writer is None:
            self.dir.mkdir(parents=True, exist_ok=True)
            tmp = self.dir / f"part-{len(self.parts):06d}.arrows.tmp"
            self._file = open(tmp, "wb")  # noqa: SIM115
            self._writer = self._pa.ipc.new_stream(self._file, self.schema)
        self.broken = True
        self._writer.write_table(table)
        self._part_rows += len(self._buf)
        self._buf = []
        self.broken = False

    def commit(self, rows: int) -> None:
        """Make the first ``rows`` output rows durable as committed parts."""
        if self.broken:
            raise ArrowError("an interrupted write left the current part unusable")
        extra = self.committed_rows + self._part_rows + len(self._buf) - rows
        if not 0 <= extra <= len(self._buf):
            raise ArrowError(f"output rows out of step ({rows} counted, {extra} extra)")
        if extra:  # added, but not counted before an interruption
            del self._buf[len(self._buf) - extra :]
        self._flush()
        if self._writer is None:
            return
        self.broken = True
        name = f"part-{len(self.parts):06d}.arrows"
        self._writer.close()
        self._file.flush()
        os.fsync(self._file.fileno())
        self._file.close()
        self._writer = self._file = None
        os.replace(self.dir / (name + ".tmp"), self.dir / name)
        _fsync_dir(self.dir)
        size = (self.dir / name).stat().st_size
        self.parts.append({"file": name, "rows": self._part_rows, "bytes": size})
        self.committed_rows += self._part_rows
        self._part_rows = 0
        self.broken = False

    def abort(self) -> None:
        """Close the current part without committing it (left as ``*.tmp``)."""
        writer, f = self._writer, self._file
        self._writer = self._file = None
        if writer is not None:
            with contextlib.suppress(Exception):  # an unusable writer
                writer.close()
        if f is not None:
            with contextlib.suppress(OSError):
                f.close()

    def _table(self, rows: Sequence[tuple[Any, str, dict[str, Any]]]) -> Any:
        pa = self._pa
        first_row = self.committed_rows + self._part_rows
        columns: list[Any] = []
        if rows and isinstance(rows[0][0], Row):
            pieces = []
            i = 0
            while i < len(rows):
                holder = rows[i][0].holder
                j = i
                while j < len(rows) and rows[j][0].holder is holder:
                    j += 1
                idx = [r[0].index for r in rows[i:j]]
                batch = holder.batch.select(self._keep)
                if idx[-1] - idx[0] + 1 == len(idx):
                    pieces.append(batch.slice(idx[0], len(idx)))
                else:
                    pieces.append(batch.take(pa.array(idx, type=pa.int64())))
                i = j
            for c, field in enumerate(self._in_fields):
                columns.append(pa.chunked_array([p.column(c) for p in pieces], type=field.type))
        else:
            for field, col in zip(self._in_fields, self._keep, strict=True):
                values = [_input_value(rec, text, field.name, col) for rec, text, _ in rows]
                columns.append(self._array(values, field.type, field.name, first_row))
        types = self.schema
        for k in self._keys:
            values = [v.get(k) for _, _, v in rows]
            columns.append(self._array(values, types.field(k).type, k, first_row))
        return pa.Table.from_arrays(columns, schema=self.schema)

    def _array(self, values: list[Any], type_: Any, name: str, first_row: int) -> Any:
        pa = self._pa
        try:
            return pa.array(values, type=type_)
        except UnicodeEncodeError:
            values = _valid_utf8(values)
        except (ValueError, TypeError, OverflowError):
            pass
        try:
            return pa.array(values, type=type_)
        except (ValueError, TypeError, OverflowError) as exc:
            for i, value in enumerate(values):
                try:
                    pa.array([value], type=type_)
                except (ValueError, TypeError, OverflowError) as one:
                    raise ArrowInputError(
                        f"output row {first_row + i + 1}: {name!r} = {value!r:.200} cannot be "
                        f"converted to {type_}: {one}"
                    ) from one
            raise ArrowInputError(f"column {name!r} cannot be converted to {type_}: {exc}") from exc

    def assemble(
        self,
        output: Path,
        fmt: str,
        row_group_size: int,
        *,
        before_replace: Callable[[], None] | None = None,
    ) -> None:
        """Write the committed rows to ``output`` in row groups of ``row_group_size`` rows."""
        pa = self._pa
        import pyarrow.parquet as pq  # noqa: PLC0415

        schema = self.schema
        target = schema if fmt == "parquet" else _without_dictionaries(schema)
        cast = not target.equals(schema, check_metadata=True)
        tmp = output.with_name(output.name + ".tmp")
        with open(tmp, "wb") as f:
            writer = pq.ParquetWriter(f, target) if fmt == "parquet" else pa.ipc.new_file(f, target)
            try:
                pending: list[Any] = []
                count = 0

                def emit(n: int) -> None:
                    nonlocal pending, count
                    table = pa.Table.from_batches(pending, schema=schema)
                    # Copied into one exactly sized chunk per column: the bytes then
                    # depend only on the rows, not on how the parts split them.
                    head = pa.Table.from_arrays(
                        [pa.concat_arrays(c.chunks) for c in table.slice(0, n).columns],
                        schema=schema,
                    )
                    if cast:
                        head = head.cast(target)
                    if fmt == "parquet":
                        writer.write_table(head, row_group_size=n)
                    else:
                        for batch in head.to_batches():
                            writer.write_batch(batch)
                    pending = table.slice(n).to_batches()
                    count -= n

                for part in self.parts:
                    with pa.OSFile(str(self.dir / part["file"]), "rb") as source:
                        reader = pa.ipc.open_stream(source)
                        if not reader.schema.equals(schema, check_metadata=True):
                            raise ArrowError(f"{part['file']} has a different schema")
                        rows = 0
                        for batch in reader:
                            rows += batch.num_rows
                            if batch.num_rows == 0:
                                continue
                            pending.append(batch)
                            count += batch.num_rows
                            while count >= row_group_size:
                                emit(row_group_size)
                        if rows != part["rows"]:
                            raise ArrowError(
                                f"{part['file']} has {rows} rows, expected {part['rows']}"
                            )
                if count:
                    emit(count)
            finally:
                writer.close()
            f.flush()
            os.fsync(f.fileno())
        if before_replace is not None:
            before_replace()
        os.replace(tmp, output)
        _fsync_dir(output.parent)


def _input_value(record: Any, text: str, name: str, col: int) -> Any:
    """The value of input column ``name`` (position ``col``) of a TXT / JSONL / CSV record."""
    if isinstance(record, dict):
        return record.get(name)
    if isinstance(record, list):
        return record[col] if col < len(record) else None
    return text


def remove_parts(output: Path) -> None:
    shutil.rmtree(parts_dir(output), ignore_errors=True)
