"""Upstream's pronunciation aligner (``mecari_pron_aligner.bin``).

Character-level alignment of a word and its reading or pronunciation (e.g. for
ruby on each kanji), and reading-to-pronunciation conversion guided by the
spelling (``武井`` / ``たけい`` stays ``たけい``, ``女王`` / ``じょおう`` becomes
``じょおー``). See upstream ``mecari/pron_converter/README.md``.

Needs a native library with C ABI v1 minor >= 4. The model (556,696 bytes) is a
separate file of the model release; it is downloaded on first use (SHA-256
checked) unless offline, like the analysis models.
"""

from __future__ import annotations

import os
from pathlib import Path

from . import _native, models
from .errors import ModelNotFoundError
from .types import PronAlignment

__all__ = ["PronAligner"]


class PronAligner:
    """Pronunciation aligner bound to ``mecari_pron_aligner.bin``.

    ``model_path`` loads a local file instead of the cache (no download, no
    checksum). Thread-safe; use as a context manager or call :meth:`close`.
    """

    def __init__(
        self,
        *,
        model_path: str | os.PathLike[str] | None = None,
        offline: bool | None = None,
    ) -> None:
        if model_path is None:
            path = models.ensure_model("pron_aligner", offline=offline)
        else:
            path = Path(model_path)
            if not path.is_file():
                raise ModelNotFoundError(f"model file not found: {path}")
        self._path = str(path)
        self._aligner = _native.NativePronAligner(path.read_bytes())

    def align(self, surface: str, pron: str, *, robust: bool = False) -> PronAlignment:
        """Align ``surface`` (e.g. ``東京``) with its reading or pronunciation.

        ``robust=True`` also predicts characters the data does not know from
        their neighbours (upstream ``GetRobustPronAlignment``). When no
        alignment is found, ``cost`` is ``None`` and ``pairs`` is the whole input
        as one pair. A part that starts with ``ー`` marks a doubtful
        pronunciation (``武井`` / ``たけー`` gives ``("井", "ー")``).
        """
        _check_str(surface, "surface")
        _check_str(pron, "pron")
        raw = self._aligner.align(surface, pron, robust=robust)
        return PronAlignment(
            surface=surface,
            pron=pron,
            pairs=tuple((str(s), str(p)) for s, p in raw["alignment"]),
            cost=None if raw["cost"] is None else int(raw["cost"]),
        )

    def to_pron(self, surface: str, reading: str, *, for_tenji: bool = False) -> str:
        """Pronunciation of ``reading`` (hiragana), using the spelling ``surface``.

        ``for_tenji=True`` uses upstream's rules for braille (``kForTenji``).
        """
        _check_str(surface, "surface")
        _check_str(reading, "reading")
        return self._aligner.to_pron(surface, reading, for_tenji=for_tenji)

    @property
    def path(self) -> str:
        return self._path

    @property
    def closed(self) -> bool:
        return self._aligner.closed

    def close(self) -> None:
        """Release the native aligner (idempotent)."""
        self._aligner.close()

    def __enter__(self) -> PronAligner:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    def __repr__(self) -> str:
        state = "closed" if self.closed else "open"
        return f"PronAligner({self._path!r}, {state})"


def _check_str(value: object, name: str) -> None:
    if not isinstance(value, str):
        raise TypeError(f"{name} must be str, not {type(value).__name__}")
