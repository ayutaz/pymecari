"""Japanese braille conversion helpers.

The official Tenji converter reports ICU edit records in UTF-8 byte
coordinates.  Python callers normally work in Unicode code-point coordinates,
so this module keeps both coordinate systems in every :class:`EditSpan`.

The native module is deliberately imported only when a conversion is requested
(``import pymecari`` must never load a shared library or contact the network).
The small model-free conversions are exposed here as functions.  Model-backed
conversion is represented by :class:`TenjiConverter`; the native adapter is
injected by the package's binding layer so its model ownership and lifecycle
remain in one place.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

from . import _native, models
from .errors import AnalysisError, ModelNotFoundError, NativeLibraryError, PymecariError
from .types import ReadingOverride

__all__ = [
    "EditSpan",
    "TenjiConverter",
    "TenjiReadingResult",
    "TenjiResult",
    "japanese_to_tenji_with_reading",
    "kana_to_tenji",
    "tenji_to_hiragana",
]

TenjiStage = Literal["kana_to_tenji", "tenji_to_hiragana", "japanese_to_kana", "japanese_to_tenji"]


@dataclass(frozen=True, slots=True)
class EditSpan:
    """One complete, contiguous source-to-destination edit span.

    ``*_byte_*`` values are UTF-8 byte offsets and ``*_codepoint_*`` values
    are Python ``str`` offsets.  Both ranges are half-open.  A span may map
    many source code points to many destination code points; it is not a
    character-level one-to-one alignment.
    """

    source_byte_start: int
    source_byte_end: int
    destination_byte_start: int
    destination_byte_end: int
    source_codepoint_start: int
    source_codepoint_end: int
    destination_codepoint_start: int
    destination_codepoint_end: int
    changed: bool

    @property
    def source_start(self) -> int:
        """Source start in Python code-point coordinates."""

        return self.source_codepoint_start

    @property
    def source_end(self) -> int:
        """Source end in Python code-point coordinates."""

        return self.source_codepoint_end

    @property
    def source_start_byte(self) -> int:
        """Alias for :attr:`source_byte_start`."""

        return self.source_byte_start

    @property
    def source_end_byte(self) -> int:
        """Alias for :attr:`source_byte_end`."""

        return self.source_byte_end

    @property
    def destination_start(self) -> int:
        """Destination start in Python code-point coordinates."""

        return self.destination_codepoint_start

    @property
    def destination_end(self) -> int:
        """Destination end in Python code-point coordinates."""

        return self.destination_codepoint_end

    @property
    def destination_start_byte(self) -> int:
        """Alias for :attr:`destination_byte_start`."""

        return self.destination_byte_start

    @property
    def destination_end_byte(self) -> int:
        """Alias for :attr:`destination_byte_end`."""

        return self.destination_byte_end

    @property
    def dest_start(self) -> int:
        """Short alias for :attr:`destination_start`."""

        return self.destination_start

    @property
    def dest_end(self) -> int:
        """Short alias for :attr:`destination_end`."""

        return self.destination_end

    @property
    def source_length(self) -> int:
        return self.source_codepoint_end - self.source_codepoint_start

    @property
    def destination_length(self) -> int:
        return self.destination_codepoint_end - self.destination_codepoint_start


@dataclass(frozen=True, slots=True)
class TenjiResult:
    """A Tenji conversion result and its complete edit stream."""

    input: str
    output: str
    stage: TenjiStage
    edits: tuple[EditSpan, ...]
    supported_prefix_bytes: int | None = None
    diagnostics: str | None = None

    @property
    def source(self) -> str:
        """Alias for :attr:`input`, useful when composing conversion stages."""

        return self.input

    @property
    def spans(self) -> tuple[EditSpan, ...]:
        """Alias for :attr:`edits`."""

        return self.edits

    @property
    def alignment(self) -> tuple[EditSpan, ...]:
        """The complete many-to-many edit alignment."""

        return self.edits


@dataclass(frozen=True, slots=True)
class TenjiReadingResult:
    """Braille produced from an explicitly supplied full-text reading.

    ``source`` is the original Japanese text supplied by the caller and
    ``reading`` is the complete Tenji-compatible kana string supplied by the
    caller.  ``conversion`` contains the model-free kana-to-braille result.
    Its edit spans are relative to ``reading`` and never claim positions in
    ``source``.  This deliberately does not attempt to infer a kanji-to-kana
    alignment for a full-text replacement. Partial overrides instead provide
    source_edits for the original-to-edited-kana stage.
    """

    source: str
    reading: str
    conversion: TenjiResult
    source_edits: tuple[EditSpan, ...] | None = None

    @property
    def output(self) -> str:
        """Unicode Japanese braille output."""

        return self.conversion.output

    @property
    def edits(self) -> tuple[EditSpan, ...]:
        """Edits relative to :attr:`reading`, never :attr:`source`."""

        return self.conversion.edits

    @property
    def spans(self) -> tuple[EditSpan, ...]:
        """Alias for :attr:`edits`."""

        return self.edits

    @property
    def alignment(self) -> tuple[EditSpan, ...]:
        """Alias for :attr:`edits`."""

        return self.edits


def _native_module() -> Any:
    # Local import is intentional.  ``_native`` loads the shared library only
    # when its first operation is called, but keeping this import local also
    # makes the no-native error useful for installations without a wheel.
    return _native


def _find_native_callable(*names: str) -> Any:
    native = _native_module()
    for name in names:
        candidate = getattr(native, name, None)
        if callable(candidate):
            return candidate
    names_text = ", ".join(names)
    raise NativeLibraryError(
        f"The installed native library does not provide Tenji conversion ({names_text}). "
        "Install a pymecari build with Tenji support."
    )


def _validate_text(value: object, name: str) -> str:
    if not isinstance(value, str):
        raise TypeError(f"{name} must be str, not {type(value).__name__}")
    # Encoding here gives callers a Python exception before entering ctypes,
    # and rejects lone surrogates that cannot have meaningful UTF-8 offsets.
    try:
        value.encode("utf-8")
    except UnicodeEncodeError as exc:
        raise ValueError(f"{name} must contain valid Unicode scalar values") from exc
    return value


def _boundary_table(value: str) -> dict[int, int]:
    """Map every UTF-8 byte boundary to the corresponding code-point offset."""

    table: dict[int, int] = {0: 0}
    byte_offset = 0
    for index, char in enumerate(value):
        byte_offset += len(char.encode("utf-8"))
        table[byte_offset] = index + 1
    return table


def _integer(value: object, field: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise AnalysisError(f"Tenji edit field {field!r} must be a non-negative integer")
    if value < 0:
        raise AnalysisError(f"Tenji edit field {field!r} must be non-negative")
    return value


def _edit_records(raw: object) -> list[Mapping[str, object]]:
    if not isinstance(raw, Sequence) or isinstance(raw, (str, bytes, bytearray)):
        raise AnalysisError("Tenji edits must be a JSON array")
    result: list[Mapping[str, object]] = []
    for index, record in enumerate(raw):
        if not isinstance(record, Mapping):
            raise AnalysisError(f"Tenji edit {index} must be an object")
        result.append(record)
    return result


def _parse_edits(source: str, destination: str, raw: object) -> tuple[EditSpan, ...]:
    """Validate and convert native byte-coordinate edit records.

    The native stream must cover both strings exactly, in order.  Rejecting a
    gap is important: silently inserting a fabricated unchanged span would
    make an incomplete native alignment look complete to callers.
    """

    source_bytes = len(source.encode("utf-8"))
    destination_bytes = len(destination.encode("utf-8"))
    source_boundaries = _boundary_table(source)
    destination_boundaries = _boundary_table(destination)
    source_cursor = 0
    destination_cursor = 0
    parsed: list[EditSpan] = []
    for index, record in enumerate(_edit_records(raw)):
        source_index = _integer(record.get("source_index"), f"{index}.source_index")
        old_length = _integer(record.get("old_length"), f"{index}.old_length")
        destination_index = _integer(record.get("destination_index"), f"{index}.destination_index")
        new_length = _integer(record.get("new_length"), f"{index}.new_length")
        if source_index != source_cursor or destination_index != destination_cursor:
            raise AnalysisError("Tenji edit stream is not contiguous")
        source_end = source_index + old_length
        destination_end = destination_index + new_length
        if source_end > source_bytes or destination_end > destination_bytes:
            raise AnalysisError("Tenji edit stream exceeds UTF-8 input/output bounds")
        if source_index not in source_boundaries or source_end not in source_boundaries:
            raise AnalysisError("Tenji source edit splits a UTF-8 code point")
        if (
            destination_index not in destination_boundaries
            or destination_end not in destination_boundaries
        ):
            raise AnalysisError("Tenji destination edit splits a UTF-8 code point")
        changed_value = record.get("has_change", record.get("changed"))
        if not isinstance(changed_value, bool):
            raise AnalysisError(f"Tenji edit {index} has no boolean has_change field")
        parsed.append(
            EditSpan(
                source_byte_start=source_index,
                source_byte_end=source_end,
                destination_byte_start=destination_index,
                destination_byte_end=destination_end,
                source_codepoint_start=source_boundaries[source_index],
                source_codepoint_end=source_boundaries[source_end],
                destination_codepoint_start=destination_boundaries[destination_index],
                destination_codepoint_end=destination_boundaries[destination_end],
                changed=changed_value,
            )
        )
        source_cursor = source_end
        destination_cursor = destination_end
    if source_cursor != source_bytes or destination_cursor != destination_bytes:
        raise AnalysisError("Tenji edit stream does not cover the complete conversion")
    return tuple(parsed)


def _coerce_conversion(raw: object, source: str, stage: TenjiStage) -> TenjiResult:
    if not isinstance(raw, Mapping):
        raise AnalysisError("Tenji native conversion must return a JSON object")
    output = raw.get("output")
    edits = raw.get("edits")
    supported_prefix: object = raw.get("supported_prefix_bytes")
    diagnostics: object = raw.get("diagnostics")
    if not isinstance(output, str):
        raise AnalysisError("Tenji native conversion did not return text output")
    output = _validate_text(output, "Tenji output")
    if edits is None:
        raise AnalysisError("Tenji native conversion did not return edit spans")
    parsed = _parse_edits(source, output, edits)
    if supported_prefix is not None:
        supported_prefix = _integer(supported_prefix, "supported_prefix_bytes")
        if supported_prefix > len(source.encode("utf-8")):
            raise AnalysisError("Tenji supported_prefix_bytes exceeds the input")
    if diagnostics is not None and not isinstance(diagnostics, str):
        raise AnalysisError("Tenji diagnostics must be text")
    return TenjiResult(source, output, stage, parsed, supported_prefix, diagnostics)


def kana_to_tenji(kana: str) -> TenjiResult:
    """Convert kana to Unicode Japanese braille without loading a model."""

    source = _validate_text(kana, "kana")
    func = _find_native_callable("kana_to_tenji", "tenji_kana_to_tenji")
    return _coerce_conversion(func(source), source, "kana_to_tenji")


def japanese_to_tenji_with_reading(source: str, reading: str) -> TenjiReadingResult:
    """Convert an explicitly supplied full-text reading to Japanese braille.

    This is a safe escape hatch for a verified reading that the Tenji model
    does not know.  ``reading`` must describe the complete ``source`` text in
    Tenji-compatible kana.  The function performs only the model-free
    ``kana_to_tenji`` conversion.  It does not infer spans, run a normal
    Japanese analysis, or modify the default reading used by
    :class:`TenjiConverter`.

    The returned edit spans are relative to ``reading``.  Consumers that need
    source-text offsets must keep their own reviewed mapping and must not
    reinterpret these spans as offsets in ``source``.
    """

    source_text = _validate_text(source, "source")
    reading_text = _validate_text(reading, "reading")
    return TenjiReadingResult(
        source=source_text,
        reading=reading_text,
        conversion=kana_to_tenji(reading_text),
    )


def tenji_to_hiragana(tenji: str) -> TenjiResult:
    """Convert Unicode Japanese braille to hiragana without loading a model."""

    source = _validate_text(tenji, "tenji")
    func = _find_native_callable("tenji_to_hiragana", "tenji_to_kana")
    return _coerce_conversion(func(source), source, "tenji_to_hiragana")


class TenjiConverter:
    """Model-backed Japanese-to-Tenji adapter.

    The two required model files are resolved by :mod:`pymecari.models` using
    the stable keys ``tenji`` and ``tenji_whitespace``.  The pronunciation
    aligner is optional and is only loaded when ``use_pron_aligner`` is true
    or an explicit path is supplied.
    """

    def __init__(  # noqa: PLR0913
        self,
        *,
        mecari_model_path: str | Path | None = None,
        whitespace_model_path: str | Path | None = None,
        pron_aligner_model_path: str | Path | None = None,
        use_pron_aligner: bool = False,
        offline: bool | None = None,
        max_decompressed_bytes: int = 0,
    ) -> None:
        if max_decompressed_bytes < 0:
            raise ValueError("max_decompressed_bytes must be >= 0")
        mecari = _read_model(
            mecari_model_path,
            "tenji",
            offline=offline,
            max_decompressed_bytes=max_decompressed_bytes,
        )
        whitespace = _read_model(
            whitespace_model_path,
            "tenji_whitespace",
            offline=offline,
            max_decompressed_bytes=max_decompressed_bytes,
        )
        aligner: bytes | None = None
        if use_pron_aligner or pron_aligner_model_path is not None:
            aligner = _read_model(
                pron_aligner_model_path,
                "pron_aligner",
                offline=offline,
                max_decompressed_bytes=max_decompressed_bytes,
            )
        self._native = _native.NativeTenjiAdapter(
            mecari,
            whitespace,
            aligner,
            max_decompressed_bytes=max_decompressed_bytes,
        )
        self._closed = False

    @property
    def closed(self) -> bool:
        return self._closed

    def _call(self, name: str, source: str, stage: TenjiStage) -> TenjiResult:
        if self._closed:
            raise PymecariError("TenjiConverter is closed")
        func = getattr(self._native, name, None)
        if not callable(func):
            raise NativeLibraryError(f"The Tenji adapter does not provide {name}")
        return _coerce_conversion(func(source), source, stage)

    def japanese_to_kana_for_tenji(self, text: str) -> TenjiResult:
        source = _validate_text(text, "text")
        return self._call("japanese_to_kana", source, "japanese_to_kana")

    def japanese_to_tenji_with_overrides(
        self, text: str, overrides: Iterable[ReadingOverride]
    ) -> TenjiReadingResult:
        """Replace whole aligned kana spans, keeping inserted spaces at the edges.

        The first-stage alignment remains in original character and byte positions.
        The returned conversion maps the edited kana to braille independently.
        """
        original = self.japanese_to_kana_for_tenji(text)
        if original.supported_prefix_bytes not in (None, len(text.encode())):
            raise ValueError("partially supported source")
        pieces = []
        edits = []
        cursor = offset = byte_offset = 0

        def emit(first: EditSpan, last: EditSpan, piece: str, changed: bool) -> None:
            nonlocal offset, byte_offset
            size = len(piece.encode())
            edits.append(
                EditSpan(
                    first.source_byte_start,
                    last.source_byte_end,
                    byte_offset,
                    byte_offset + size,
                    first.source_start,
                    last.source_end,
                    offset,
                    offset + len(piece),
                    changed,
                )
            )
            pieces.append(piece)
            offset += len(piece)
            byte_offset += size

        spans = original.edits
        for item in sorted(overrides, key=lambda o: o.start):
            if (
                type(item.start) is not int
                or type(item.end) is not int
                or not 0 <= item.start < item.end <= len(text)
                or item.accent_type is not None
                or not re.fullmatch("[ぁ-ゖー]+(?: [ぁ-ゖー]+)*", item.pron)
            ):
                raise ValueError("expected a valid source range and Tenji kana without accent")
            while cursor < len(spans) and spans[cursor].source_end <= item.start:
                span = spans[cursor]
                emit(
                    span,
                    span,
                    original.output[span.destination_start : span.destination_end],
                    span.changed,
                )
                cursor += 1
            if cursor == len(spans) or spans[cursor].source_start != item.start:
                raise ValueError("overlapping or unaligned override start")
            first = spans[cursor]
            while cursor < len(spans) and spans[cursor].source_start < item.end:
                cursor += 1
            last = spans[cursor - 1]
            if last.source_end != item.end:
                raise ValueError("unaligned override end")
            emit(first, last, item.pron, True)
        for span in spans[cursor:]:
            emit(
                span,
                span,
                original.output[span.destination_start : span.destination_end],
                span.changed,
            )
        reading = "".join(pieces)
        return TenjiReadingResult(text, reading, self.kana_to_tenji(reading), tuple(edits))

    def japanese_to_tenji(self, text: str) -> TenjiResult:
        source = _validate_text(text, "text")
        return self._call("japanese_to_tenji", source, "japanese_to_tenji")

    def kana_to_tenji(self, kana: str) -> TenjiResult:
        source = _validate_text(kana, "kana")
        return self._call("kana_to_tenji", source, "kana_to_tenji")

    def tenji_to_hiragana(self, text: str) -> TenjiResult:
        source = _validate_text(text, "tenji")
        return self._call("tenji_to_hiragana", source, "tenji_to_hiragana")

    def iter_japanese_to_tenji(self, texts: Iterable[str]) -> Iterator[TenjiResult]:
        """Yield conversions one at a time, retaining only one result in memory."""

        for text in texts:
            yield self.japanese_to_tenji(text)

    def iter_japanese_to_kana(self, texts: Iterable[str]) -> Iterator[TenjiResult]:
        """Yield Tenji-compatible kana conversions one at a time."""

        for text in texts:
            yield self.japanese_to_kana_for_tenji(text)

    def japanese_to_tenji_batch(self, texts: Sequence[str]) -> list[TenjiResult]:
        """Convert a finite sequence in input order."""

        return list(self.iter_japanese_to_tenji(texts))

    def japanese_to_kana_batch(self, texts: Sequence[str]) -> list[TenjiResult]:
        """Convert a finite sequence to Tenji-compatible kana in input order."""

        return list(self.iter_japanese_to_kana(texts))

    def close(self) -> None:
        if not self._closed:
            close = getattr(self._native, "close", None)
            if callable(close):
                close()
            self._closed = True

    def __enter__(self) -> TenjiConverter:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()


def _read_model(
    path: str | Path | None,
    name: str,
    *,
    offline: bool | None,
    max_decompressed_bytes: int = 0,
) -> bytes:
    """Read one named model, preserving the models module's offline contract."""

    model_path = Path(path) if path is not None else models.ensure_model(name, offline=offline)
    if not model_path.is_file():
        raise ModelNotFoundError(f"model file not found: {model_path}")
    try:
        # Native code enforces the decompressed XZ/raw model limit, but an
        # unbounded read here would defeat that protection before ctypes is
        # called.  Read through one bounded stream instead of relying on a
        # racy stat()+read_bytes() pair: a file can grow after stat() returns.
        # Compressed input is allowed to exceed the decompressed budget (XZ
        # headers and padding are input bytes), but remains bounded by the
        # library's default 512 MiB input safety ceiling.
        limit = max_decompressed_bytes or (512 << 20)
        compressed_limit = max(limit, 512 << 20)
        with model_path.open("rb") as stream:
            prefix = stream.read(6)
            is_xz = prefix == b"\xfd7zXZ\x00"
            input_limit = compressed_limit if is_xz else limit
            if len(prefix) > input_limit:
                raise ModelNotFoundError(
                    f"model file exceeds the {input_limit}-byte memory budget: {model_path}"
                )
            chunks = bytearray(prefix)
            remaining = input_limit - len(chunks)
            while remaining >= 0:
                chunk = stream.read(min(1 << 20, remaining + 1))
                if not chunk:
                    break
                chunks.extend(chunk)
                remaining -= len(chunk)
                if remaining < 0:
                    raise ModelNotFoundError(
                        f"model file exceeds the {input_limit}-byte memory budget: {model_path}"
                    )
            return bytes(chunks)
    except OSError as exc:
        raise ModelNotFoundError(f"cannot read model file {model_path}: {exc}") from exc
