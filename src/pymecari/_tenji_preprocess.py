"""Bounded Tenji conversion adapter used by the dataset preprocessing loop."""

from __future__ import annotations

from collections.abc import Iterable, Iterator, Sequence
from dataclasses import dataclass
from pathlib import Path

from .errors import AnalysisError, PymecariError
from .tenji import TenjiConverter, TenjiResult, tenji_to_hiragana


@dataclass(frozen=True, slots=True)
class TenjiAnalysis:
    """Only the requested Tenji results are retained for one input row."""

    source: str
    kana: TenjiResult | None = None
    braille: TenjiResult | None = None
    hiragana: TenjiResult | None = None


class TenjiPreprocessAnalyzer:
    """Analyzer-shaped wrapper for preprocess, with lazy per-field conversion."""

    def __init__(  # noqa: PLR0913
        self,
        *,
        fields: Sequence[str],
        mecari_model_path: str | Path | None = None,
        whitespace_model_path: str | Path | None = None,
        pron_aligner_model_path: str | Path | None = None,
        use_pron_aligner: bool = False,
        offline: bool | None = None,
        max_decompressed_bytes: int = 0,
    ) -> None:
        self._want_kana = "tenji_kana" in fields or "tenji_kana_edits" in fields
        self._want_braille = "tenji" in fields or "tenji_edits" in fields
        self._want_hiragana = "tenji_hiragana" in fields or "tenji_hiragana_edits" in fields
        self._converter = (
            TenjiConverter(
                mecari_model_path=mecari_model_path,
                whitespace_model_path=whitespace_model_path,
                pron_aligner_model_path=pron_aligner_model_path,
                use_pron_aligner=use_pron_aligner,
                offline=offline,
                max_decompressed_bytes=max_decompressed_bytes,
            )
            if self._want_kana or self._want_braille
            else None
        )
        self.model_info = type("TenjiModelInfo", (), {"has_pitch_accent": False})()

    def analyze_iter(
        self, texts: Iterable[str], **_: object
    ) -> Iterator[TenjiAnalysis | AnalysisError]:
        for text in texts:
            try:
                kana = (
                    self._converter.japanese_to_kana_for_tenji(text)
                    if self._want_kana and self._converter is not None
                    else None
                )
                braille = (
                    self._converter.japanese_to_tenji(text)
                    if self._want_braille and self._converter is not None
                    else None
                )
                hiragana = tenji_to_hiragana(text) if self._want_hiragana else None
            except (PymecariError, ValueError, TypeError) as exc:
                # Match Analyzer.analyze_iter(..., on_error="return"): the
                # preprocess loop applies its existing fail/skip/record policy.
                yield AnalysisError(str(exc))
                continue
            yield TenjiAnalysis(text, kana, braille, hiragana)

    def close(self) -> None:
        if self._converter is not None:
            self._converter.close()
