"""Optional Arrow RecordBatch helpers.

The :mod:`pymecari` package does not import PyArrow at import time.  The
functions in this module accept one bounded :class:`pyarrow.RecordBatch` and
return a new batch with analysis columns appended.  Keeping the batch boundary
explicit lets callers use ``Dataset.map`` or a streaming IPC reader without
materialising a complete dataset in Python.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from typing import Any

from .errors import PymecariError

__all__ = ["add_analysis_columns", "add_pronunciation"]

_FIELDS = frozenset({"pron", "normalized_text", "accent_phrases", "phonemes", "prosody", "tokens"})


def _arrow() -> Any:
    try:
        import pyarrow as pa  # noqa: PLC0415
    except ImportError as exc:
        raise PymecariError(
            "Arrow helpers need pyarrow, which is not installed. "
            'Install it with `pip install "pymecari[parquet]"`.'
        ) from exc
    return pa


def _values(results: Iterable[Any], field: str) -> list[Any]:
    from .phonemes import to_phonemes, to_prosody_symbols  # noqa: PLC0415

    out: list[Any] = []
    for result in results:
        if field == "pron":
            value = result.pron
        elif field == "normalized_text":
            value = result.normalized_text
        elif field == "accent_phrases":
            value = [phrase.to_dict() for phrase in result.accent_phrases]
        elif field == "phonemes":
            value = list(to_phonemes(result))
        elif field == "prosody":
            value = list(to_prosody_symbols(result))
        elif field == "tokens":
            value = [token.to_dict() for token in result.tokens]
        else:  # guarded by add_analysis_columns
            raise AssertionError(field)
        out.append(value)
    return out


def add_analysis_columns(  # noqa: PLR0912
    batch: Any,
    analyzer: Any,
    *,
    fields: Sequence[str] = ("pron",),
    text_field: str = "text",
    num_threads: int | None = None,
) -> Any:
    """Append selected analysis columns to one Arrow ``RecordBatch``.

    ``None`` values in ``text_field`` stay ``None`` and are excluded from
    inference.  Results keep the input order.  The function copies only the
    selected output columns into Arrow arrays, so a caller can release the
    input batch after the function returns.

    ``pyarrow`` is optional and imported only when this function is called.
    Supported fields are ``pron``, ``normalized_text``, ``accent_phrases``,
    ``phonemes``, ``prosody`` and ``tokens``.  Existing columns with the same
    names are rejected to avoid silently replacing user data.
    """
    pa = _arrow()
    if not isinstance(batch, pa.RecordBatch):
        raise TypeError(f"batch must be a pyarrow.RecordBatch, not {type(batch).__name__}")
    selected = tuple(fields)
    if not selected:
        raise ValueError("fields must contain at least one analysis field")
    unknown = sorted(set(selected) - _FIELDS)
    if unknown:
        raise ValueError(f"unknown analysis fields: {unknown}")
    if len(set(selected)) != len(selected):
        raise ValueError("fields must not contain duplicates")
    names = list(batch.schema.names)
    if names.count(text_field) != 1:
        raise ValueError(f"expected one {text_field!r} column")
    duplicate = sorted(set(selected) & set(names))
    if duplicate:
        raise ValueError(f"analysis columns already exist: {duplicate}")
    values = batch.column(text_field)
    is_view = getattr(pa.types, "is_string_view", lambda _: False)
    if not (
        pa.types.is_string(values.type)
        or pa.types.is_large_string(values.type)
        or is_view(values.type)
    ):
        raise TypeError(f"column {text_field!r} must be a string column, not {values.type}")

    texts = values.to_pylist()
    positions = [i for i, text in enumerate(texts) if text is not None]
    if positions:
        results = analyzer.analyze_batch((texts[i] for i in positions), num_threads=num_threads)
        if len(results) != len(positions):
            raise PymecariError(
                f"analyzer returned {len(results)} results for {len(positions)} texts"
            )
    else:
        results = []
    generated: dict[str, list[Any]] = {field: [] for field in selected}
    for result in results:
        for field in selected:
            generated[field].append(_values((result,), field)[0])
    for field in selected:
        full: list[Any] = [None] * len(texts)
        for index, value in zip(positions, generated[field], strict=True):
            full[index] = value
        batch = batch.append_column(field, pa.array(full))
    return batch


def add_pronunciation(
    batch: Any, analyzer: Any, *, text_field: str = "text", num_threads: int | None = None
) -> Any:
    """Compatibility shortcut for ``add_analysis_columns(fields=("pron",))``."""
    return add_analysis_columns(
        batch, analyzer, fields=("pron",), text_field=text_field, num_threads=num_threads
    )
