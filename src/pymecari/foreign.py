"""Standalone foreign-script to Japanese kana conversion.

This API uses Mecari's separately distributed ``mecari_foreign_to_kana.bin``
model. It does not modify ordinary :class:`Analyzer` behavior or implicitly
load the model during package import.
"""

from __future__ import annotations

from collections.abc import Iterable, Iterator
from pathlib import Path

from . import _native, models
from .errors import ModelNotFoundError, PymecariError

__all__ = ["ForeignToKanaConverter"]


class ForeignToKanaConverter:
    """Convert whitespace-delimited foreign words to hiragana.

    A word with no complete path in the official model is returned as
    ``(surface, None)``. This is the upstream ``WordResult`` contract and does
    not claim a guessed pronunciation.
    """

    def __init__(
        self,
        model_path: str | Path | None = None,
        *,
        offline: bool | None = None,
        max_decompressed_bytes: int = 0,
    ) -> None:
        if max_decompressed_bytes < 0:
            raise ValueError("max_decompressed_bytes must be >= 0")
        path = (
            Path(model_path)
            if model_path is not None
            else models.ensure_model("foreign_to_kana", offline=offline)
        )
        if not path.is_file():
            raise ModelNotFoundError(f"model file not found: {path}")
        limit = max_decompressed_bytes or (512 << 20)
        try:
            with path.open("rb") as stream:
                prefix = stream.read(6)
                input_limit = max(limit, 512 << 20) if prefix == b"\xfd7zXZ\x00" else limit
                data = bytearray(prefix)
                if len(data) > input_limit:
                    raise ModelNotFoundError(f"model exceeds the {input_limit}-byte input limit")
                while True:
                    chunk = stream.read(min(1 << 20, input_limit - len(data) + 1))
                    if not chunk:
                        break
                    data.extend(chunk)
                    if len(data) > input_limit:
                        raise ModelNotFoundError(
                            f"model exceeds the {input_limit}-byte input limit"
                        )
        except OSError as exc:
            raise ModelNotFoundError(f"cannot read model file {path}: {exc}") from exc
        self._native = _native.NativeForeignToKanaAdapter(
            bytes(data), max_decompressed_bytes=max_decompressed_bytes
        )

    @property
    def closed(self) -> bool:
        return self._native.closed

    def convert(self, text: str) -> list[tuple[str, str | None]]:
        """Convert all whitespace-delimited words, preserving upstream order."""
        if not isinstance(text, str):
            raise TypeError(f"text must be str, not {type(text).__name__}")
        if self.closed:
            raise PymecariError("the foreign_to_kana converter is closed")
        return [
            (str(item["surface"]), None if item["pron"] is None else str(item["pron"]))
            for item in self._native.convert(text)
        ]

    def convert_batch(self, texts: Iterable[str]) -> list[list[tuple[str, str | None]]]:
        return [self.convert(text) for text in texts]

    def iter_convert(self, texts: Iterable[str]) -> Iterator[list[tuple[str, str | None]]]:
        for text in texts:
            yield self.convert(text)

    def close(self) -> None:
        self._native.close()

    def __enter__(self) -> ForeignToKanaConverter:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()
