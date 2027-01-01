"""The :class:`Analyzer` class."""

from __future__ import annotations

import contextlib
import ctypes
import hashlib
import itertools
import json
import mmap
import os
import re
import sys
import threading
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from concurrent.futures import Future, ThreadPoolExecutor
from concurrent.futures import TimeoutError as _FutureTimeout
from functools import lru_cache
from pathlib import Path
from typing import Any, Literal, Protocol, cast

from . import _cpu, _markup, _native, models
from ._context import ContextDictionary
from ._convert import build_result, build_result_compact, select_parts, select_tokens
from .candidates import (
    AmbiguityReport,
    AmbiguitySpan,
    AnalysisCandidate,
    normalize_candidates,
)
from .errors import AnalysisError, ModelNotFoundError, PymecariError
from .types import AccentPhrase, AnalysisResult, ModelInfo, ReadingOverride

__all__ = ["Analyzer"]

_SURROGATE = re.compile(r"[\ud800-\udfff]")
_MAX_NBEST = 64


def _byte_to_codepoint(text: str, offset: Any) -> int | None:
    """Convert a UTF-8 byte boundary to a Python string offset."""
    if isinstance(offset, bool) or not isinstance(offset, int) or offset < 0:
        return None
    raw = text.encode("utf-8")
    if offset > len(raw):
        return None
    try:
        return len(raw[:offset].decode("utf-8"))
    except UnicodeDecodeError:
        return None


def _candidate_token_records(
    text: str, candidate: AnalysisCandidate, candidate_index: int
) -> tuple[tuple[int, int, str, str, int], ...]:
    """Read compact or nested token spans without guessing offsets."""
    values: list[Mapping[str, Any]] = list(candidate.tokens)
    if not values and isinstance(candidate.analysis, Mapping):
        nested = candidate.analysis.get("tokens")
        if isinstance(nested, list) and all(isinstance(item, Mapping) for item in nested):
            values = list(nested)
    records: list[tuple[int, int, str, str, int]] = []
    for token in values:
        start = token.get("start")
        end = token.get("end")
        if not (isinstance(start, int) and isinstance(end, int)):
            start = _byte_to_codepoint(text, token.get("orig_byte_begin"))
            end = _byte_to_codepoint(text, token.get("orig_byte_end"))
        surface = token.get("surface")
        if not isinstance(surface, str) or not isinstance(start, int) or not isinstance(end, int):
            continue
        pron = token.get("pron")
        if not isinstance(pron, str):
            parts = token.get("pron_parts")
            if isinstance(parts, list) and all(isinstance(part, Mapping) for part in parts):
                pron = "".join(part["pron"] for part in parts if isinstance(part.get("pron"), str))
        if not isinstance(pron, str) or not 0 <= start < end <= len(text) or not surface:
            continue
        records.append((start, end, surface, pron, candidate_index))
    return tuple(records)


def _stream_chunks(
    it: Iterator[object], size: int, on_error: str
) -> Iterator[list[str] | AnalysisError]:
    """Split at invalid rows so one UTF-8 error cannot abort a native batch."""
    chunk: list[str] = []
    index = 0
    while True:
        try:
            text = next(it)
        except StopIteration:
            if chunk:
                yield chunk
            return
        except Exception:
            if chunk:
                yield chunk
            raise
        if not isinstance(text, str):
            if chunk:
                yield chunk
            raise TypeError(f"texts[{index}] must be str, not {type(text).__name__}")
        if _SURROGATE.search(text):
            if chunk:
                yield chunk
                chunk = []
            error = AnalysisError(
                f"text is not valid Unicode (cannot be encoded as UTF-8) at texts[{index}]"
            )
            if on_error == "raise":
                raise error
            yield error
        else:
            chunk.append(text)
            if len(chunk) == size:
                yield chunk
                chunk = []
        index += 1


class _Engine(Protocol):
    """What :class:`Analyzer` needs from an engine (NativeEngine or a test fake)."""

    def info(self) -> dict[str, Any]: ...
    def analyze(self, text: str) -> dict[str, Any]: ...
    def analyze_ex(self, text: str, input_format: int, output_format: int, flags: int) -> bytes: ...
    def diagnostics(self, text: str, *, max_output_bytes: int = 0) -> dict[str, Any]: ...
    def close(self) -> None: ...


class _BatchEngine(_Engine, Protocol):
    """An engine with the ABI minor >= 1 functions (NativeEngine with a new library)."""

    def analyze_raw(self, text: str, output_format: int) -> bytes: ...
    def analyze_many(
        self,
        texts: Sequence[str],
        output_format: int,
        *,
        num_threads: int,
        cancel: ctypes.c_int32 | None = None,
    ) -> tuple[list[int], list[bytes]]: ...


class _MarkupEngine(_BatchEngine, Protocol):
    """An engine with the ABI minor >= 3 markup functions."""

    def analyze_markup_raw(
        self, markup: str, output_format: int, *, ignore_accent: bool = False
    ) -> bytes: ...


@lru_cache(maxsize=65536)
def _cached_split_moras(pron: str) -> tuple[str, ...]:
    return tuple(_native.split_moras(pron))


_HIRA_START, _HIRA_END, _KATA_SHIFT = 0x3041, 0x3096, 0x60


def _to_katakana(text: str) -> str:
    return "".join(
        chr(ord(c) + _KATA_SHIFT) if _HIRA_START <= ord(c) <= _HIRA_END else c for c in text
    )


def _model_name_from_path(path: Path) -> str:
    name = path.name
    for suffix in (".bin.xz", ".bin"):
        if name.endswith(suffix):
            name = name[: -len(suffix)]
            break
    return name.removeprefix("mecari_")


def _cgroup_cpu_limit() -> int | None:
    """CPU quota of this process's cgroup (v2 ``cpu.max`` or v1 CFS quota, the smallest
    along its path), rounded up; None if unlimited/unknown."""
    return _cpu.cgroup_cpu_limit()


def usable_cpu_count() -> int:
    """CPUs this process may use: ``PYMECARI_NUM_THREADS`` if set, else the CPU
    affinity mask (``os.process_cpu_count`` / ``sched_getaffinity``: Slurm, taskset,
    cpusets) capped by the cgroup CPU quota (``docker --cpus``; cgroup v2 or v1)."""
    env = _cpu.env_num_threads()
    if env is not None:
        return env
    cpus = _cpu.affinity_cpu_count()
    limit = _cgroup_cpu_limit()
    if limit is not None and cpus:
        cpus = min(cpus, limit)
    return max(1, cpus or 1)


def _default_num_threads(n_items: int) -> int:
    return max(1, min(_cpu.MAX_DEFAULT_THREADS, usable_cpu_count(), n_items))


def _check_num_threads(num_threads: object) -> None:
    if isinstance(num_threads, bool) or not isinstance(num_threads, int) or num_threads < 1:
        raise ValueError(f"num_threads must be a positive int, got {num_threads!r}")


_Output = Literal["result", "pron"]
_SelectedField = Literal[
    "pron", "moras", "accent", "phonemes", "prosody", "normalized", "tokens", "full"
]

_SELECTED_FIELDS = frozenset(
    {"pron", "moras", "accent", "phonemes", "prosody", "normalized", "tokens", "full"}
)


def _normalize_selected_fields(fields: str | Iterable[str]) -> tuple[_SelectedField, ...]:
    """Validate and normalize the public selected-output field list."""
    if isinstance(fields, str):
        values = tuple(part.strip() for part in fields.split(",") if part.strip())
    else:
        values = tuple(fields)
    if not values:
        raise ValueError("fields must contain at least one field")
    if any(not isinstance(value, str) for value in values):
        raise TypeError("fields must contain only strings")
    if "full" in values and len(values) != 1:
        raise ValueError("'full' cannot be combined with another field")
    unknown = sorted(set(values) - _SELECTED_FIELDS)
    if unknown:
        raise ValueError(f"unknown field(s): {', '.join(unknown)}")
    return cast(tuple[_SelectedField, ...], tuple(dict.fromkeys(values)))


def _select_result_fields(
    result: AnalysisResult,
    fields: tuple[_SelectedField, ...],
    *,
    prosody_style: Literal["piper-plus", "espnet"],
) -> dict[str, Any]:
    """Project an analysis without changing the established result object."""
    if fields == ("full",):
        return result.to_dict()
    output: dict[str, Any] = {}
    for field in fields:
        if field == "pron":
            output["pron"] = result.pron
        elif field == "moras":
            output["moras"] = list(result.moras)
        elif field == "accent":
            output["accent_phrases"] = [
                {"pron": p.pron, "accent_type": p.accent_type, "mora_count": p.mora_count}
                for p in result.accent_phrases
            ]
        elif field == "phonemes":
            from .phonemes import to_phonemes  # noqa: PLC0415

            output["phonemes"] = list(to_phonemes(result))
        elif field == "prosody":
            from .phonemes import to_prosody_symbols  # noqa: PLC0415

            output["prosody"] = list(to_prosody_symbols(result, style=prosody_style))
        elif field == "normalized":
            output["normalized_text"] = result.normalized_text
        elif field == "tokens":
            output["tokens"] = [token.to_dict() for token in result.tokens]
    return output


#: Texts per native batch call in analyze_iter() when batch_size is None.
DEFAULT_BATCH_SIZE = 1024


def _set_cancel_flag(engine: Any, cancel: ctypes.c_int32) -> None:
    setter = getattr(engine, "set_cancel_flag", None)
    if callable(setter):
        setter(cancel, 1)
    else:
        # Compatibility with test fakes and pre-v0.5 native builds.
        cancel.value = 1


class Analyzer:
    """Mecari analyzer bound to one model.

    ``model`` is a model name (``"readings"``, ``"readings_pitch"``, ``"prons"``,
    ``"prons_pitch"``, ``"tenji"``; ``"mecari_prons_pitch[.bin.xz]"`` also works).
    The model is downloaded on first use unless ``offline`` (or
    ``PYMECARI_OFFLINE=1``). ``model_path`` loads a local ``.bin.xz``/``.bin``
    file instead (no download, no checksum).

    Thread-safe: :meth:`analyze` may be called from many threads at once, and
    :meth:`analyze_batch` uses a thread pool (the native call releases the GIL).
    Use as a context manager or call :meth:`close` to free the model memory.
    """

    def __init__(
        self,
        model: str = "prons_pitch",
        *,
        model_path: str | os.PathLike[str] | None = None,
        offline: bool | None = None,
        max_decompressed_bytes: int = 0,
    ) -> None:
        self._engine: _Engine | None = None
        engine: _native.NativeEngine | None = None
        if model_path is None:
            spec = models.resolve_model(model)
            if spec.kind != "analyzer":
                raise ValueError(
                    f"{spec.name!r} is an auxiliary model, not an analysis model"
                    + (" (use pymecari.PronAligner)" if spec.kind == "pron_aligner" else "")
                )
            name, sha256 = spec.name, spec.sha256
            if _use_mmap():
                loaded = _engine_from_bin(spec, offline, max_decompressed_bytes)
                if loaded is not None:
                    engine, path = loaded
            if engine is None:
                path = models.ensure_model(spec, offline=offline)
        else:
            path = Path(model_path)
            if not path.is_file():
                raise ModelNotFoundError(f"model file not found: {path}")
            name, sha256 = _model_name_from_path(path), None
            if _use_mmap() and path.stat().st_size > 0 and not _is_xz_file(path):
                engine = _native.NativeEngine(
                    _map_file(path), max_decompressed_bytes=max_decompressed_bytes, no_copy=True
                )
        if engine is None:
            data = path.read_bytes()
            engine = _native.NativeEngine(data, max_decompressed_bytes=max_decompressed_bytes)
            del data
        self._init_from_engine(engine, name=name, sha256=sha256, path=str(path))

    @classmethod
    def _from_engine(
        cls,
        engine: _Engine,
        *,
        name: str = "custom",
        sha256: str | None = None,
        path: str | None = None,
        split_moras: Callable[[str], Sequence[str]] | None = None,
    ) -> Analyzer:
        """Build an analyzer around an existing engine (used by tests)."""
        self = cls.__new__(cls)
        self._engine = None
        self._init_from_engine(engine, name=name, sha256=sha256, path=path, split_moras=split_moras)
        return self

    def _init_from_engine(
        self,
        engine: _Engine,
        *,
        name: str,
        sha256: str | None,
        path: str | None,
        split_moras: Callable[[str], Sequence[str]] | None = None,
    ) -> None:
        self._engine = engine
        self._split_moras: Callable[[str], Sequence[str]] = split_moras or _cached_split_moras
        # Native output formats + batch API (ABI v1 minor >= 1). Test fakes and
        # older libraries use the JSON path.
        self._fast = bool(getattr(engine, "has_batch_api", False)) and split_moras is None
        self._parts = self._fast and bool(getattr(engine, "has_parts_api", False))
        info = engine.info()
        self._model_info = ModelInfo(
            name=name,
            release=models.MODEL_RELEASE,
            sha256=sha256,
            path=path,
            pron_type=str(info.get("pron_type", "unknown")),
            has_pitch_accent=bool(info.get("has_pitch_accent", False)),
        )

    # -- lifetime -----------------------------------------------------------------

    @property
    def model_info(self) -> ModelInfo:
        return self._model_info

    @property
    def closed(self) -> bool:
        return self._engine is None

    def close(self) -> None:
        """Release the model (idempotent). In-flight analyses finish first."""
        engine, self._engine = self._engine, None
        if engine is not None:
            engine.close()

    def __enter__(self) -> Analyzer:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    def __del__(self) -> None:
        try:  # noqa: SIM105 - contextlib may be gone at interpreter shutdown
            self.close()
        except Exception:  # pragma: no cover - interpreter shutdown
            pass

    def __repr__(self) -> str:
        state = "closed" if self.closed else "open"
        return f"Analyzer(model={self._model_info.name!r}, {state})"

    # -- analysis -----------------------------------------------------------------

    def analyze(self, text: str) -> AnalysisResult:
        """Analyze ``text`` (any length; newlines are fine)."""
        if not isinstance(text, str):
            raise TypeError(f"text must be str, not {type(text).__name__}")
        engine = self._engine
        if engine is None:
            raise PymecariError("the analyzer is closed")
        if self._fast:
            raw_bytes = cast(_BatchEngine, engine).analyze_raw(text, _native.OUTPUT_COMPACT_JSON)
            return build_result_compact(json.loads(raw_bytes), text, self._model_info)
        raw = engine.analyze(text)
        return build_result(raw, text, self._model_info, self._split_moras)

    def _validate_selection(
        self, fields: str | Iterable[str], prosody_style: str
    ) -> tuple[_SelectedField, ...]:
        selected = _normalize_selected_fields(fields)
        if prosody_style not in {"piper-plus", "espnet"}:
            raise ValueError("prosody_style must be 'piper-plus' or 'espnet'")
        if "prosody" in selected and not self.model_info.has_pitch_accent:
            raise ValueError("prosody needs a *_pitch model")
        return selected

    def _projection_format(self, selected: tuple[_SelectedField, ...]) -> int | None:
        if self._fast and selected == ("tokens",):
            return _native.OUTPUT_COMPACT_JSON
        if (
            self._parts
            and selected != ("pron",)
            and set(selected) <= {"pron", "moras", "normalized", "accent"}
        ):
            return _native.OUTPUT_PARTS_JSON
        return None

    def analyze_fields(
        self,
        text: str,
        fields: str | Iterable[str] = ("pron",),
        *,
        prosody_style: Literal["piper-plus", "espnet"] = "piper-plus",
    ) -> dict[str, Any]:
        """Analyze ``text`` and return only the requested output fields.

        ``fields`` accepts comma-separated names or an iterable containing
        ``pron``, ``moras``, ``accent``, ``phonemes``, ``prosody``,
        ``normalized``, ``tokens`` or ``full``. A pron-only request uses the
        native pronunciation output path and avoids constructing a structured
        result. Minor 10 libraries can omit token metadata for selections
        of pron, moras, normalized and accent. Other requests project the
        established :class:`AnalysisResult` values without changing them.
        """
        selected = self._validate_selection(fields, prosody_style)
        if selected == ("pron",):
            return {"pron": self.reading(text)}
        fmt = self._projection_format(selected)
        if fmt is not None:
            if not isinstance(text, str):
                raise TypeError(f"text must be str, not {type(text).__name__}")
            engine = self._engine
            if engine is None:
                raise PymecariError("the analyzer is closed")
            raw = json.loads(cast(_BatchEngine, engine).analyze_raw(text, fmt))
            return select_tokens(raw) if selected == ("tokens",) else select_parts(raw, selected)
        return _select_result_fields(self.analyze(text), selected, prosody_style=prosody_style)

    def analyze_batch_fields(
        self,
        texts: Iterable[str],
        fields: str | Iterable[str] = ("pron",),
        *,
        num_threads: int | None = None,
        prosody_style: Literal["piper-plus", "espnet"] = "piper-plus",
    ) -> list[dict[str, Any]]:
        """Analyze many texts with :meth:`analyze_fields`, preserving input order."""
        selected = self._validate_selection(fields, prosody_style)
        if selected == ("pron",):
            return [{"pron": value} for value in self.reading_batch(texts, num_threads=num_threads)]
        if self._projection_format(selected) is not None:
            items = list(texts)
            threads = _default_num_threads(len(items)) if num_threads is None else num_threads
            return list(
                self._iter_projected(
                    items, selected, threads, _pipeline_batch_size(len(items)), "raise"
                )
            )
        return [
            _select_result_fields(result, selected, prosody_style=prosody_style)
            for result in self.analyze_batch(texts, num_threads=num_threads)
        ]

    def analyze_iter_fields(  # noqa: PLR0913
        self,
        texts: Iterable[str],
        fields: str | Iterable[str] = ("pron",),
        *,
        num_threads: int | None = None,
        batch_size: int | None = None,
        on_error: Literal["raise", "return"] = "raise",
        prosody_style: Literal["piper-plus", "espnet"] = "piper-plus",
    ) -> Iterator[dict[str, Any] | AnalysisError]:
        """Stream selected fields in input order with bounded native batches."""
        selected = self._validate_selection(fields, prosody_style)
        if self._projection_format(selected) is not None:
            yield from self._iter_projected(texts, selected, num_threads, batch_size, on_error)
            return
        output: _Output = "pron" if selected == ("pron",) else "result"
        for result in self.analyze_iter(
            texts,
            num_threads=num_threads,
            batch_size=batch_size,
            output=output,
            on_error=on_error,
        ):
            if isinstance(result, AnalysisError):
                yield result
            elif output == "pron":
                yield {"pron": result}
            else:
                yield _select_result_fields(result, selected, prosody_style=prosody_style)

    def diagnostics(self, text: str, *, max_output_bytes: int = 0) -> dict[str, Any]:
        """Return an explicit, bounded upstream diagnostics report.

        The report contains normalization metadata and upstream diagnostic
        messages only. It does not claim to expose lattice scores, probabilities,
        or N-best candidates. A native library with ABI minor 7 or newer is
        required; ordinary :meth:`analyze` calls do not pay the diagnostics cost.
        """
        if not isinstance(text, str):
            raise TypeError(f"text must be str, not {type(text).__name__}")
        if isinstance(max_output_bytes, bool) or not isinstance(max_output_bytes, int):
            raise TypeError("max_output_bytes must be an integer")
        if max_output_bytes < 0:
            raise ValueError("max_output_bytes must be >= 0")
        engine = self._engine
        if engine is None:
            raise PymecariError("the analyzer is closed")
        if not hasattr(engine, "diagnostics") or (
            isinstance(engine, _native.NativeEngine) and not _native.has_diagnostics_api()
        ):
            raise PymecariError(
                "diagnostics needs a native library with C ABI v1 minor >= 7 "
                "(mecari_engine_analyze_diagnostics)"
            )
        return engine.diagnostics(text, max_output_bytes=max_output_bytes)

    def analyze_nbest(
        self, text: str, *, k: int = 5, max_output_bytes: int = 0
    ) -> tuple[AnalysisCandidate, ...]:
        """Return up to ``k`` native reading candidates for ``text``.

        This is an opt-in path.  It requires a native library that exposes the
        bounded candidate API.  Candidate scores, when present, are raw path
        scores and are not calibrated probabilities.  The normal top-1 path is
        unchanged and does not pay this cost.
        """
        if not isinstance(text, str):
            raise TypeError(f"text must be str, not {type(text).__name__}")
        if isinstance(k, bool) or not isinstance(k, int) or k < 1 or k > _MAX_NBEST:
            raise ValueError(f"k must be an integer from 1 through {_MAX_NBEST}")
        if isinstance(max_output_bytes, bool) or not isinstance(max_output_bytes, int):
            raise TypeError("max_output_bytes must be an integer")
        if max_output_bytes < 0:
            raise ValueError("max_output_bytes must be >= 0")
        engine = self._engine
        if engine is None:
            raise PymecariError("the analyzer is closed")
        method = getattr(engine, "analyze_nbest", None)
        if not callable(method):
            raise PymecariError("N-best analysis needs a native library with the candidate API")
        try:
            payload = method(text, k, max_output_bytes=max_output_bytes)
        except TypeError:
            try:
                payload = method(text, k)
            except TypeError:
                payload = method(text, k=k)
        if isinstance(payload, (bytes, bytearray, memoryview)):
            try:
                payload = json.loads(bytes(payload))
            except (UnicodeDecodeError, json.JSONDecodeError) as exc:
                raise AnalysisError("native candidate output was not valid JSON") from exc
        try:
            candidates = normalize_candidates(payload)
        except (TypeError, ValueError) as exc:
            raise AnalysisError(f"invalid native candidate output: {exc}") from exc
        if len(candidates) > k:
            candidates = candidates[:k]
        return candidates

    # The longer name is useful to callers that want to make the candidate
    # nature explicit, while retaining the concise API requested by the plan.
    analyze_candidates = analyze_nbest

    def analyze_nbest_batch(
        self,
        texts: Iterable[str],
        *,
        k: int = 5,
        num_threads: int | None = None,
        max_output_bytes: int = 0,
    ) -> list[tuple[AnalysisCandidate, ...]]:
        """Return N-best candidates in input order for a bounded batch."""
        items = list(texts)
        if not items:
            return []
        threads = _default_num_threads(len(items)) if num_threads is None else num_threads
        if isinstance(threads, bool) or not isinstance(threads, int) or threads < 1:
            raise ValueError("num_threads must be a positive integer")
        if threads == 1 or len(items) == 1:
            return [
                self.analyze_nbest(text, k=k, max_output_bytes=max_output_bytes) for text in items
            ]
        with ThreadPoolExecutor(max_workers=min(threads, len(items))) as pool:
            return list(
                pool.map(
                    lambda text: self.analyze_nbest(text, k=k, max_output_bytes=max_output_bytes),
                    items,
                )
            )

    def analyze_nbest_iter(
        self,
        texts: Iterable[str],
        *,
        k: int = 5,
        num_threads: int | None = None,
        batch_size: int | None = None,
        max_output_bytes: int = 0,
    ) -> Iterator[tuple[AnalysisCandidate, ...]]:
        """Yield N-best candidates in input order with bounded batches."""
        size = _pipeline_batch_size(1) if batch_size is None else batch_size
        if isinstance(size, bool) or not isinstance(size, int) or size < 1:
            raise ValueError("batch_size must be a positive integer")
        iterator = iter(texts)
        while batch := list(itertools.islice(iterator, size)):
            yield from self.analyze_nbest_batch(
                batch,
                k=k,
                num_threads=num_threads,
                max_output_bytes=max_output_bytes,
            )

    def analyze_ambiguity(
        self, text: str, *, k: int = 5, max_output_bytes: int = 0
    ) -> AmbiguityReport:
        """Report disagreements among native N-best candidates.

        The report carries source-text character offsets.  It does not claim a
        probability or calibrated confidence.  When the native candidates do
        not include any token spans, a disagreement is reported over the whole
        input sentence; differing token coverage is never guessed.
        """
        candidates = self.analyze_nbest(text, k=k, max_output_bytes=max_output_bytes)
        normalized = next(
            (candidate.normalized_text for candidate in candidates if candidate.normalized_text),
            text,
        )
        spans: list[AmbiguitySpan] = []
        candidate_prons = {candidate.pron for candidate in candidates}
        # A different segmentation with the same complete pronunciation is
        # not a pronunciation ambiguity and must not produce a false span.
        if len(candidate_prons) <= 1:
            return AmbiguityReport(
                text=text,
                normalized_text=normalized,
                spans=(),
                candidate_count=len(candidates),
                truncated=any(candidate.complete is False for candidate in candidates),
                calibrated=False,
                reason=None,
            )
        records = [
            record
            for index, candidate in enumerate(candidates)
            for record in _candidate_token_records(text, candidate, index)
        ]
        conflicts: list[tuple[int, int, set[str]]] = []
        active: list[tuple[int, int, str, str, int]] = []
        for current in sorted(records, key=lambda item: (item[0], item[1], item[4])):
            left_start, left_end, _, left_pron, left_candidate = current
            active = [record for record in active if record[1] > left_start]
            for right in active:
                right_start, right_end, _, right_pron, right_candidate = right
                if left_candidate == right_candidate or left_pron == right_pron:
                    continue
                start, end = max(left_start, right_start), min(left_end, right_end)
                if start < end:
                    conflicts.append((start, end, {left_pron, right_pron}))
            active.append(current)
        # Merge only genuinely overlapping conflict intervals; do not turn
        # different token coverage into a fabricated whole-sentence span.
        conflicts.sort(key=lambda item: (item[0], item[1]))
        for start, end, readings in conflicts:
            if spans and start < spans[-1].end:
                previous = spans[-1]
                spans[-1] = AmbiguitySpan(
                    previous.start,
                    max(previous.end, end),
                    text[previous.start : max(previous.end, end)],
                    tuple(sorted(set(previous.readings) | readings)),
                    previous.reason,
                    previous.byte_start,
                    len(text[: max(previous.end, end)].encode("utf-8")),
                )
            else:
                spans.append(
                    AmbiguitySpan(
                        start,
                        end,
                        text[start:end],
                        tuple(sorted(readings)),
                        byte_start=len(text[:start].encode("utf-8")),
                        byte_end=len(text[:end].encode("utf-8")),
                    )
                )
        if not spans and not records:
            fallback_readings = tuple(dict.fromkeys(c.pron for c in candidates if c.pron))
            if len(fallback_readings) > 1 and text:
                spans.append(
                    AmbiguitySpan(
                        0,
                        len(text),
                        text,
                        fallback_readings,
                        byte_start=0,
                        byte_end=len(text.encode("utf-8")),
                    )
                )
        return AmbiguityReport(
            text=text,
            normalized_text=normalized,
            spans=tuple(spans),
            candidate_count=len(candidates),
            truncated=any(c.complete is False for c in candidates),
            calibrated=False,
            reason="raw native candidate disagreement" if spans else None,
        )

    def analyze_ambiguity_batch(
        self,
        texts: Iterable[str],
        *,
        k: int = 5,
        num_threads: int | None = None,
        max_output_bytes: int = 0,
    ) -> list[AmbiguityReport]:
        """Return ambiguity reports in input order."""
        items = list(texts)
        if not items:
            return []
        threads = _default_num_threads(len(items)) if num_threads is None else num_threads
        if threads == 1 or len(items) == 1:
            return [
                self.analyze_ambiguity(text, k=k, max_output_bytes=max_output_bytes)
                for text in items
            ]
        with ThreadPoolExecutor(max_workers=min(threads, len(items))) as pool:
            return list(
                pool.map(
                    lambda text: self.analyze_ambiguity(
                        text, k=k, max_output_bytes=max_output_bytes
                    ),
                    items,
                )
            )

    def analyze_options(  # noqa: PLR0912, PLR0913
        self,
        text: str,
        *,
        input_format: Literal["plain", "corpus", "ltsv", "detect"] = "plain",
        output_format: Literal[
            "json", "compact", "compact_json", "pron", "mcorpus", "ltsv"
        ] = "compact",
        normalize_input: bool = True,
        predict_accents: bool = True,
        apply_markup_constraints: bool = False,
        ignore_markup_pitch_accent: bool = False,
    ) -> AnalysisResult | str:
        """Analyze one line with the upstream CLI's explicit options.

        ``input_format="corpus"`` accepts one mcorpus sentence. ``ltsv``
        accepts exactly one sentence for mcorpus or LTSV output.
        ``detect``
        requires a filename and is intentionally rejected by this in-memory
        API. JSON and compact JSON return :class:`AnalysisResult`; ``pron``,
        ``mcorpus`` and ``ltsv`` return their UTF-8 text serialization.
        The native option API requires C ABI v1 minor 6 or newer.
        """
        if not isinstance(text, str):
            raise TypeError(f"text must be str, not {type(text).__name__}")
        if input_format not in {"plain", "corpus", "ltsv"}:
            raise ValueError("input_format must be 'plain', 'corpus' or 'ltsv'")
        if output_format == "compact_json":
            output_format = "compact"
        if output_format not in {"json", "compact", "pron", "mcorpus", "ltsv"}:
            raise ValueError("unknown output_format")
        if input_format == "ltsv" and output_format not in {"ltsv", "mcorpus"}:
            raise ValueError("LTSV input requires mcorpus or ltsv output")
        for name, value in (
            ("normalize_input", normalize_input),
            ("predict_accents", predict_accents),
            ("apply_markup_constraints", apply_markup_constraints),
            ("ignore_markup_pitch_accent", ignore_markup_pitch_accent),
        ):
            if not isinstance(value, bool):
                raise TypeError(f"{name} must be bool")
        if input_format == "plain" and (apply_markup_constraints or ignore_markup_pitch_accent):
            raise ValueError("markup options require input_format='corpus'")
        engine = self._engine
        if engine is None:
            raise PymecariError("the analyzer is closed")
        if not hasattr(engine, "analyze_ex") or (
            isinstance(engine, _native.NativeEngine) and not _native.has_analyze_ex_api()
        ):
            raise PymecariError(
                "analyze_options needs a native library with C ABI v1 minor >= 6 "
                "(mecari_engine_analyze_ex)"
            )
        input_kind = {
            "plain": _native.INPUT_PLAIN,
            "corpus": _native.INPUT_CORPUS,
            "ltsv": _native.INPUT_LTSV,
        }[input_format]
        output_kinds = {
            "json": _native.OUTPUT_JSON,
            "compact": _native.OUTPUT_COMPACT_JSON,
            "pron": _native.OUTPUT_PRON,
            "mcorpus": _native.OUTPUT_MCORPUS,
            "ltsv": _native.OUTPUT_LTSV,
        }
        flags = 0
        if normalize_input:
            flags |= _native.ANALYZE_NORMALIZE_INPUT
        if predict_accents:
            flags |= _native.ANALYZE_PREDICT_ACCENTS
        if apply_markup_constraints:
            flags |= _native.ANALYZE_APPLY_MARKUP_CONSTRAINTS
        if ignore_markup_pitch_accent:
            flags |= _native.ANALYZE_IGNORE_MARKUP_PITCH_ACCENT
        raw = engine.analyze_ex(text, input_kind, output_kinds[output_format], flags)
        if output_format == "pron" or output_format in {"mcorpus", "ltsv"}:
            return raw.decode("utf-8")
        payload: dict[str, Any] | list[Any] = json.loads(raw)
        if output_format == "compact":
            if not isinstance(payload, list):
                raise AnalysisError("native compact JSON output was not an array")
            source = _markup.text_of_compact(payload) if input_format == "corpus" else text
            return build_result_compact(payload, source, self._model_info)
        if not isinstance(payload, dict):
            raise AnalysisError("native JSON output was not an object")
        return build_result(payload, text, self._model_info, self._split_moras)

    def analyze_with(
        self,
        text: str,
        overrides: Iterable[ReadingOverride | tuple[Any, ...]] = (),
        *,
        dictionary: _markup.UserDictionary | ContextDictionary | None = None,
    ) -> AnalysisResult:
        """Analyze ``text`` with pronunciations forced on some spans.

        ``overrides`` are :class:`ReadingOverride` (or ``(start, end, pron[,
        accent_type])`` tuples) with ``str`` offsets into ``text``; ``dictionary``
        adds matches from a UserDictionary or ContextDictionary (an explicit override wins
        where both cover the same characters). Every other token keeps the
        pronunciation of the ordinary analysis, and accents (pitch models) are
        predicted again around the forced spans. Without any override this is
        :meth:`analyze`.

        A span inside a token splits it: the rest of that token is analyzed on its
        own. The text must not contain line breaks when there are overrides
        (analyze each line separately). Needs a native library with C ABI v1
        minor >= 3. Raises :class:`ValueError` for invalid or overlapping spans.
        """
        if not isinstance(text, str):
            raise TypeError(f"text must be str, not {type(text).__name__}")
        return self._analyze_with(text, self.analyze(text), overrides, dictionary)

    def _analyze_with(
        self,
        text: str,
        base: AnalysisResult,
        overrides: Iterable[ReadingOverride | tuple[Any, ...]] = (),
        dictionary: _markup.UserDictionary | ContextDictionary | None = None,
        *,
        matches: list[ReadingOverride] | None = None,
    ) -> AnalysisResult:
        """:meth:`analyze_with` from an existing ``analyze(text)`` result.

        ``base`` must be this analyzer's ordinary analysis of ``text`` (the CLI
        passes the result it already has, so a sentence with dictionary matches
        is not analyzed twice). ``matches`` are ``dictionary.find(text)`` when the
        caller has them already.
        """
        built = self._constrained_markup(text, base, overrides, dictionary, matches=matches)
        if built is None:
            return base
        markup, index = built
        engine = cast(_MarkupEngine, self._engine)
        raw = json.loads(engine.analyze_markup_raw(markup, _native.OUTPUT_COMPACT_JSON))
        if raw[0] != base.normalized_text:
            raise AnalysisError(
                "internal error: the constrained analysis normalized the text differently"
            )
        remapped = _markup.remap_compact(raw, text, index)
        return build_result_compact(remapped, text, self._model_info)

    def foreign_to_kana(self, text: str) -> list[tuple[str, str | None]]:
        """Kana for each space- or tab-delimited word of ``text`` (mostly Latin script).

        Upstream's foreign_to_kana model, embedded in every released analysis
        model but ``tenji`` (e.g. ``"emperor"`` -> ``"えんぺらー"``). Returns
        ``(word, kana)`` pairs in order; ``kana`` is ``None`` when the model finds
        no conversion. The analysis already uses this model for foreign words;
        this calls it on its own. Needs a native library with C ABI v1 minor >= 4.
        """
        if not isinstance(text, str):
            raise TypeError(f"text must be str, not {type(text).__name__}")
        engine = self._engine
        if engine is None:
            raise PymecariError("the analyzer is closed")
        if not _native.has_aux_api() or not hasattr(engine, "foreign_to_kana"):
            raise PymecariError("foreign_to_kana needs a native library with C ABI v1 minor >= 4")
        words = engine.foreign_to_kana(text)
        return [(str(w["surface"]), None if w["pron"] is None else str(w["pron"])) for w in words]

    def to_markup(
        self,
        text: str,
        overrides: Iterable[ReadingOverride | tuple[Any, ...]] = (),
        *,
        dictionary: _markup.UserDictionary | ContextDictionary | None = None,
    ) -> str:
        """The mcorpus markup line :meth:`analyze_with` analyzes for these arguments.

        Every token is annotated (overrides with the given pronunciation, the
        rest with the pronunciation of the ordinary analysis); it can be given
        to :meth:`analyze_markup` or to the official CLI
        (``--input_format=corpus --apply_markup_constraints``).
        """
        if not isinstance(text, str):
            raise TypeError(f"text must be str, not {type(text).__name__}")
        base = self.analyze(text)
        built = self._constrained_markup(text, base, overrides, dictionary, require_spans=False)
        assert built is not None
        return built[0]

    def _constrained_markup(  # noqa: PLR0913
        self,
        text: str,
        base: AnalysisResult,
        overrides: Iterable[ReadingOverride | tuple[Any, ...]],
        dictionary: _markup.UserDictionary | ContextDictionary | None,
        *,
        require_spans: bool = True,
        matches: list[ReadingOverride] | None = None,
    ) -> tuple[str, list[int]] | None:
        spans = _markup.normalize_overrides(text, overrides)
        if matches is None and dictionary is not None:
            matches = dictionary.find(text)
        if matches:
            if spans:
                taken = [(o.start, o.end) for o in spans]
                found = _markup.normalize_overrides(text, matches)
                spans.extend(
                    o for o in found if not any(o.start < e and s < o.end for s, e in taken)
                )
                spans.sort(key=lambda o: (o.start, o.end))
            else:
                # find() returns valid, sorted, non-overlapping overrides.
                spans = _markup.normalize_overrides(text, matches)
        if not spans and require_spans:
            return None
        if "\n" in text or "\r" in text:
            # Normalization keeps line breaks, the markup cannot contain them.
            raise ValueError(
                "overrides need a single-line text (normalization keeps line breaks, "
                "which the constrained analysis cannot represent); analyze each line separately"
            )
        if self._engine is None:
            raise PymecariError("the analyzer is closed")
        if not self._fast or not _native.has_markup_api():
            raise PymecariError(
                "constrained analysis needs a native library with C ABI v1 minor >= 3 "
                "(mecari_engine_analyze_markup)"
            )
        units = _markup.build_units(
            text,
            base.tokens,
            spans,
            self.analyze,
            pitch=self._model_info.has_pitch_accent,
            split_moras=self._split_moras,
        )
        units = _markup.make_consistent(text, units, _native.normalize)
        return _markup.build_markup(text, units, _native.normalize)

    def analyze_markup(self, markup: str, *, ignore_accent: bool = False) -> AnalysisResult:
        """Analyze one line of Mecari's mcorpus markup with its annotations as constraints.

        Low-level: see ``mecari_engine_analyze_markup`` in ``mecari_capi.h`` and
        upstream ``mecari/mcorpus/README.md``. The annotated spans keep their
        pronunciations (and accents, unless ``ignore_accent``); the rest of the
        text is analyzed around them. :meth:`analyze_with` builds such markup
        from ``str`` offsets. ``result.text`` is the text of the markup
        (annotations and escapes removed, whitespace before an annotated span
        reduced to one space); offsets refer to it. ``ignore_accent`` drops the
        accent annotations (``--ignore_markup_pitch_accent``).
        """
        if not isinstance(markup, str):
            raise TypeError(f"markup must be str, not {type(markup).__name__}")
        engine = self._engine
        if engine is None:
            raise PymecariError("the analyzer is closed")
        if not self._fast or not _native.has_markup_api():
            raise PymecariError(
                "analyze_markup needs a native library with C ABI v1 minor >= 3 "
                "(mecari_engine_analyze_markup)"
            )
        raw = json.loads(
            cast(_MarkupEngine, engine).analyze_markup_raw(
                markup, _native.OUTPUT_COMPACT_JSON, ignore_accent=ignore_accent
            )
        )
        return build_result_compact(raw, _markup.text_of_compact(raw), self._model_info)

    def analyze_batch(
        self, texts: Iterable[str], *, num_threads: int | None = None
    ) -> list[AnalysisResult]:
        """Analyze many texts in parallel; results are in input order.

        ``num_threads=None`` uses the number of usable CPUs (at most 32; see
        :func:`usable_cpu_count`); ``1`` runs in the calling thread. The whole
        input and every result are kept in memory: for large inputs use
        :meth:`analyze_iter`.

        On a free-threaded CPython running without the GIL, the texts are
        analyzed by :meth:`analyze` on ``num_threads`` Python threads, which also
        build the results in parallel; otherwise on native threads, with the
        results built by the calling thread. The results are the same.
        """
        results = self._batch_results(texts, num_threads)
        return results if isinstance(results, list) else list(results)

    def analyze_iter_with(
        self,
        texts: Iterable[str],
        *,
        dictionary: ContextDictionary | _markup.UserDictionary,
        num_threads: int | None = None,
        batch_size: int | None = None,
    ) -> Iterator[AnalysisResult]:
        """Apply a dictionary in bounded batches, deduplicating within each batch.

        Keep the dictionary unchanged while consuming the iterator. Invalid
        input fails the current batch. No later batches are read in advance.
        """
        from itertools import islice  # noqa: PLC0415

        threads, size = self._stream_options(num_threads, batch_size, "raise")
        stream = iter(texts)
        while items := list(islice(stream, size)):
            yield from self.analyze_batch_with(items, dictionary=dictionary, num_threads=threads)

    def analyze_batch_with(
        self,
        texts: Iterable[str],
        *,
        dictionary: ContextDictionary | _markup.UserDictionary,
        num_threads: int | None = None,
    ) -> list[AnalysisResult]:
        """Batch unique sentences, then constrain only matches and restore input order.

        As with analyze_batch, keep input and results in memory. Duplicate
        sentences share their immutable result. Keep the dictionary unchanged
        until the call returns.
        """
        items = list(texts)
        for index, text in enumerate(items):
            if not isinstance(text, str):
                raise TypeError(f"texts[{index}] must be str, not {type(text).__name__}")
        unique = list(dict.fromkeys(items))
        original = self.analyze_batch(unique, num_threads=num_threads)
        results = {}
        for text, base in zip(unique, original, strict=True):
            matches = dictionary.find(text)
            results[text] = self._analyze_with(text, base, matches=matches) if matches else base
        return [results[text] for text in items]

    def _batch_results(
        self, texts: Iterable[str], num_threads: int | None
    ) -> list[AnalysisResult] | Iterator[AnalysisResult]:
        """Validate the entire input before invoking any parallel batch backend."""
        items = list(texts)
        for i, t in enumerate(items):
            if not isinstance(t, str):
                raise TypeError(f"texts[{i}] must be str, not {type(t).__name__}")
        if num_threads is None:
            num_threads = _default_num_threads(len(items))
        else:
            _check_num_threads(num_threads)
        num_threads = min(num_threads, max(1, len(items)))
        if self._fast and num_threads > 1 and _gil_disabled():
            # Free-threaded CPython: building the results is the limit of the native
            # batch (one Python thread builds them all). analyze() from Python
            # threads builds them in parallel (docs/BENCHMARKS.md, free-threaded section).
            return self._batch_python_threads(items, num_threads)
        if self._fast:
            size = _pipeline_batch_size(len(items))
            return self._iter_native(iter(items), num_threads, size, "result", "raise")
        if num_threads == 1:
            return [self.analyze(t) for t in items]
        with ThreadPoolExecutor(max_workers=num_threads, thread_name_prefix="pymecari") as pool:
            return list(pool.map(self.analyze, items))

    def _batch_python_threads(self, items: list[str], num_threads: int) -> list[AnalysisResult]:
        """analyze() of ``items`` on ``num_threads`` Python threads, in input order."""
        analyze = self.analyze
        size = max(1, min(64, len(items) // (num_threads * 4)))

        def run(chunk: list[str]) -> list[AnalysisResult]:
            return [analyze(t) for t in chunk]

        out: list[AnalysisResult] = []
        with ThreadPoolExecutor(max_workers=num_threads, thread_name_prefix="pymecari") as pool:
            futures = [pool.submit(run, items[i : i + size]) for i in range(0, len(items), size)]
            try:
                for fut in futures:
                    out.extend(_wait(fut))
            except BaseException:
                for fut in futures:
                    fut.cancel()
                raise
        return out

    def analyze_iter(
        self,
        texts: Iterable[str],
        *,
        num_threads: int | None = None,
        batch_size: int | None = None,
        output: _Output = "result",
        on_error: Literal["raise", "return"] = "raise",
    ) -> Iterator[Any]:
        """Analyze a stream of texts; yield results lazily, in input order.

        Memory stays bounded by ``batch_size`` (texts per native call, default
        1024): at most two batches are in flight (one being analyzed on
        ``num_threads`` native threads while the previous one is turned into
        Python objects), whatever the input length. ``texts`` may be any
        iterable, e.g. a generator reading a file.

        ``output="result"`` yields :class:`AnalysisResult`; ``"pron"`` yields
        only the reading/pronunciation string (much cheaper).

        ``on_error="raise"`` raises the error of the first failing text (after
        yielding the results before it); ``"return"`` yields the
        :class:`AnalysisError` in its place and goes on. Closing the generator
        early (``break``) or an exception (e.g. ``KeyboardInterrupt``) cancels
        the work that has not started.
        """
        if output not in ("result", "pron"):
            raise ValueError(f"output must be 'result' or 'pron', got {output!r}")
        num_threads, batch_size = self._stream_options(num_threads, batch_size, on_error)
        if self._fast:
            return self._iter_native(iter(texts), num_threads, batch_size, output, on_error)
        return self._iter_fallback(iter(texts), num_threads, batch_size, output, on_error)

    @staticmethod
    def _stream_options(
        num_threads: int | None, batch_size: int | None, on_error: str
    ) -> tuple[int, int]:
        if on_error not in ("raise", "return"):
            raise ValueError(f"on_error must be 'raise' or 'return', got {on_error!r}")
        if num_threads is None:
            num_threads = _default_num_threads(1 << 30)
        else:
            _check_num_threads(num_threads)
        if batch_size is None:
            batch_size = DEFAULT_BATCH_SIZE
        elif isinstance(batch_size, bool) or not isinstance(batch_size, int) or batch_size < 1:
            raise ValueError(f"batch_size must be a positive int, got {batch_size!r}")
        return num_threads, batch_size

    def _iter_projected(
        self,
        texts: Iterable[str],
        selected: tuple[_SelectedField, ...],
        num_threads: int | None,
        batch_size: int | None,
        on_error: str,
    ) -> Iterator[Any]:
        threads, size = self._stream_options(num_threads, batch_size, on_error)
        return self._iter_native(iter(texts), threads, size, "result", on_error, selected=selected)

    def _iter_fallback(
        self, it: Iterator[str], num_threads: int, batch_size: int, output: _Output, on_error: str
    ) -> Iterator[Any]:
        """analyze_iter() without the native batch API (older library / test fakes)."""

        def analyze(text: str) -> AnalysisResult | AnalysisError:
            try:
                return self.analyze(text)
            except AnalysisError as exc:
                if on_error == "raise":
                    raise
                return exc

        with ThreadPoolExecutor(max_workers=num_threads, thread_name_prefix="pymecari") as pool:
            for chunk in _stream_chunks(it, batch_size, on_error):
                if isinstance(chunk, AnalysisError):
                    yield chunk
                    continue
                # The CLI's return mode buffers a complete chunk before checkpointing.
                results: Iterable[AnalysisResult | AnalysisError]
                if on_error == "return":
                    results = [analyze(text) for text in chunk]
                else:
                    results = map(analyze, chunk) if num_threads == 1 else pool.map(analyze, chunk)
                for r in results:
                    yield r.pron if output == "pron" and isinstance(r, AnalysisResult) else r

    def _iter_native(  # noqa: PLR0912, PLR0913
        self,
        it: Iterator[str],
        num_threads: int,
        batch_size: int,
        output: _Output,
        on_error: str,
        *,
        selected: tuple[_SelectedField, ...] = (),
    ) -> Iterator[Any]:
        engine = self._engine
        if engine is None:
            raise PymecariError("the analyzer is closed")
        fmt = _native.OUTPUT_PRON if output == "pron" else _native.OUTPUT_COMPACT_JSON
        if selected and selected != ("tokens",):
            fmt = _native.OUTPUT_PARTS_JSON
        info = self._model_info
        cancel = ctypes.c_int32(0)
        chunks = _stream_chunks(it, batch_size, on_error)

        def run(chunk: list[str]) -> tuple[list[int], list[bytes]]:
            return cast(_BatchEngine, engine).analyze_many(
                chunk, fmt, num_threads=num_threads, cancel=cancel
            )

        # One Python worker thread calls the library (the GIL is released for the
        # whole native batch); this thread builds results of the previous batch.
        pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="pymecari-batch")
        pending: Future[tuple[list[int], list[bytes]]] | None = None
        try:
            chunk = next(chunks, None)
            while chunk is not None:
                if isinstance(chunk, AnalysisError):
                    yield chunk
                    chunk = next(chunks, None)
                    continue
                texts_c = chunk
                fut = pending if pending is not None else pool.submit(run, texts_c)
                # A failure while prefetching must not overtake the current batch.
                failure = None
                try:
                    chunk = next(chunks, None)
                except Exception as exc:
                    failure = exc
                    chunk = None
                pending = pool.submit(run, chunk) if isinstance(chunk, list) else None
                statuses, items = _wait(fut)
                for t, st, raw in zip(texts_c, statuses, items, strict=True):
                    if st != 0:
                        err = _item_error(st, raw)
                        if on_error == "raise":
                            raise err
                        yield err
                    elif output == "pron":
                        yield raw.decode("utf-8")
                    elif selected == ("tokens",):
                        yield select_tokens(json.loads(raw))
                    elif selected:
                        yield select_parts(json.loads(raw), selected)
                    else:
                        yield build_result_compact(json.loads(raw), t, info)
                if failure is not None:
                    raise failure
        finally:
            _set_cancel_flag(engine, cancel)
            if pending is not None:
                pending.cancel()
            pool.shutdown(wait=True)

    # -- shortcuts ------------------------------------------------------------------

    def reading_batch(self, texts: Iterable[str], *, num_threads: int | None = None) -> list[str]:
        """:meth:`reading` of many texts (in input order), without building full results."""
        items = list(texts)
        n = num_threads if num_threads is not None else _default_num_threads(len(items))
        size = _pipeline_batch_size(len(items))
        return list(self.analyze_iter(items, num_threads=n, batch_size=size, output="pron"))

    def pronunciation_batch(
        self, texts: Iterable[str], *, num_threads: int | None = None
    ) -> list[str]:
        """Same as :meth:`reading_batch`; meaningful with a ``prons`` model."""
        return self.reading_batch(texts, num_threads=num_threads)

    def accent_batch(
        self, texts: Iterable[str], *, num_threads: int | None = None
    ) -> list[list[AccentPhrase]]:
        """:meth:`accent` of many texts (in input order)."""
        return [list(r.accent_phrases) for r in self.analyze_batch(texts, num_threads=num_threads)]

    def g2p_batch(
        self, texts: Iterable[str], *, kana: bool = False, num_threads: int | None = None
    ) -> list[list[str]]:
        """:meth:`g2p` of many texts (in input order)."""
        return list(self._phones(self._batch_results(texts, num_threads), kana))

    @staticmethod
    def _phones(results: Iterable[AnalysisResult], kana: bool) -> Iterator[list[str]]:
        from .phonemes import to_phonemes  # noqa: PLC0415

        try:
            for result in results:
                yield [_to_katakana(m) for m in result.moras] if kana else to_phonemes(result)
        finally:
            close = getattr(results, "close", None)
            if close is not None:
                close()

    def g2p_iter(
        self,
        texts: Iterable[str],
        *,
        kana: bool = False,
        num_threads: int | None = None,
        batch_size: int | None = None,
    ) -> Iterator[list[str]]:
        """Yield phones or katakana moras in order, buffering at most two input batches.

        Like analyze_iter, this consumes the input lazily and raises at the
        first failing text. Keep the analyzer open while consuming the stream.
        """
        return self._phones(
            self.analyze_iter(texts, num_threads=num_threads, batch_size=batch_size), kana
        )

    def reading(self, text: str) -> str:
        """Hiragana reading/pronunciation of ``text`` (depends on the model type)."""
        if self._fast:
            if not isinstance(text, str):
                raise TypeError(f"text must be str, not {type(text).__name__}")
            engine = self._engine
            if engine is None:
                raise PymecariError("the analyzer is closed")
            return cast(_BatchEngine, engine).analyze_raw(text, _native.OUTPUT_PRON).decode("utf-8")
        return self.analyze(text).pron

    def pronunciation(self, text: str) -> str:
        """Same as :meth:`reading`; meaningful with a ``prons`` model."""
        return self.reading(text)

    def accent(self, text: str) -> list[AccentPhrase]:
        """Accent phrases of ``text`` (empty for models without pitch accent)."""
        return list(self.analyze(text).accent_phrases)

    def g2p(self, text: str, *, kana: bool = False) -> list[str]:
        """Phonemes of ``text`` (:func:`pymecari.phonemes.to_phonemes`).

        With ``kana=True``, returns katakana moras instead.
        """
        result = self.analyze(text)
        if kana:
            return [_to_katakana(m) for m in result.moras]
        from .phonemes import to_phonemes  # noqa: PLC0415 - optional, keeps import light

        return list(to_phonemes(result))


_XZ_MAGIC = b"\xfd7zXZ\x00"


def _mmap_enabled() -> bool:
    """Memory-mapped model loading, unless ``PYMECARI_MMAP`` is 0/false/no/off."""
    value = os.environ.get("PYMECARI_MMAP", "").strip().lower()
    return value not in ("0", "false", "no", "off")


def _use_mmap() -> bool:
    if not _mmap_enabled():
        return False
    try:
        return _native.has_no_copy_create()
    except PymecariError:  # library missing: the normal path reports it
        return False


def _is_xz_file(path: Path) -> bool:
    with open(path, "rb") as f:
        return f.read(len(_XZ_MAGIC)) == _XZ_MAGIC


def _map_file(path: Path) -> mmap.mmap:
    """Copy-on-write mapping of a whole file (never written; pages stay shared)."""
    with open(path, "rb") as f:
        return mmap.mmap(f.fileno(), 0, access=mmap.ACCESS_COPY)


def _engine_from_bin(
    spec: models.ModelSpec, offline: bool | None, max_decompressed_bytes: int
) -> tuple[_native.NativeEngine, Path] | None:
    """Engine over a memory-mapped, SHA-256-checked uncompressed model; None to fall back."""
    path = models.ensure_model_bin(spec, offline=offline)
    if path is None:
        return None
    try:
        mapped = _map_file(path)
    except (OSError, ValueError):
        return None
    if hashlib.sha256(mapped).hexdigest() != spec.bin_sha256:
        mapped.close()
        with contextlib.suppress(OSError):
            path.unlink()  # recreated from the .bin.xz next time
        return None
    engine = _native.NativeEngine(
        mapped, max_decompressed_bytes=max_decompressed_bytes, no_copy=True
    )
    return engine, path


def _pipeline_batch_size(n_items: int) -> int:
    """Batch size for a list of n texts: at least ~4 batches, so that native analysis of
    one batch overlaps with building the Python results of the previous one."""
    return max(64, min(DEFAULT_BATCH_SIZE, -(-n_items // 4)))


def _gil_disabled() -> bool:
    """True on a free-threaded CPython running without the GIL (checked per call:
    importing an extension that needs the GIL turns it back on)."""
    is_enabled = getattr(sys, "_is_gil_enabled", None)
    return is_enabled is not None and not is_enabled()


def _wait(fut: Future[Any]) -> Any:
    """Future.result() that stays interruptible (Ctrl+C) on every OS."""
    while True:
        try:
            return fut.result(timeout=0.2)
        except _FutureTimeout:
            continue


def _item_error(status: int, raw: bytes) -> AnalysisError:
    message = raw.decode("utf-8", errors="replace") or "(no message)"
    name = _native._STATUS_NAMES.get(status, f"status {status}")
    return AnalysisError(f"analysis failed [{name}]: {message}", status=status)


# --------------------------------------------------------------------------- shared analyzers

_shared: dict[str, Analyzer] = {}
_shared_lock = threading.Lock()
_shared_pid = os.getpid()


def _reset_shared_after_fork() -> None:
    """Discard process-owned shared analyzers in a fork child.

    A shared Analyzer contains a native handle and Python locks.  Neither is
    safe to reuse after a POSIX fork, especially when another thread held one
    of the locks at the instant of the fork.  Replacing the registry and its
    lock without acquiring the inherited lock lets the child lazily construct
    a fresh Analyzer on its first request.  NativeEngine's PID guard prevents
    an inherited handle from being destroyed by the child when the old object
    is released.
    """
    global _shared, _shared_lock, _shared_pid  # noqa: PLW0603
    _shared = {}
    _shared_lock = threading.Lock()
    _shared_pid = os.getpid()


if hasattr(os, "register_at_fork"):
    os.register_at_fork(after_in_child=_reset_shared_after_fork)


def _ensure_shared_process() -> None:
    """Reset the shared registry if the process changed without a fork hook."""
    if os.getpid() != _shared_pid:
        # Do not acquire the inherited lock here.  This fallback covers
        # runtimes that do not provide os.register_at_fork and also makes the
        # invariant explicit for embedding environments.
        _reset_shared_after_fork()


def get_shared_analyzer(model: str) -> Analyzer:
    """Process-wide analyzer per model, created lazily (thread-safe)."""
    _ensure_shared_process()
    name = models.resolve_model(model).name
    analyzer = _shared.get(name)
    if analyzer is not None and not analyzer.closed:
        return analyzer
    with _shared_lock:
        analyzer = _shared.get(name)
        if analyzer is None or analyzer.closed:
            analyzer = Analyzer(name)
            _shared[name] = analyzer
        return analyzer


def close_shared_analyzers() -> None:
    """Close every shared analyzer (frees model memory)."""
    _ensure_shared_process()
    with _shared_lock:
        items = list(_shared.values())
        _shared.clear()
    for analyzer in items:
        analyzer.close()
