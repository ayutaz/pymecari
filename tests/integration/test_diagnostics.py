"""Real-model coverage for the explicit bounded diagnostics API."""

from __future__ import annotations

import pytest

from pymecari import _native
from pymecari.errors import AnalysisError


def test_diagnostics_all_models(get_analyzer) -> None:  # type: ignore[no-untyped-def]
    if not _native.has_diagnostics_api():
        pytest.skip("native library without diagnostics API (ABI minor < 7)")
    for name in ("readings", "readings_pitch", "prons", "prons_pitch", "tenji"):
        analyzer = get_analyzer(name)
        report = analyzer.diagnostics("東京の23区", max_output_bytes=1 << 20)
        assert report["normalized_text"]
        assert isinstance(report["has_normalization_changes"], bool)
        assert isinstance(report["sections"], list)
        for section in report["sections"]:
            assert set(section) == {"title", "messages"}
            assert isinstance(section["title"], str)
            assert all(isinstance(message, str) for message in section["messages"])
        assert "scores" not in report
        assert "probabilities" not in report
        assert "nbest" not in report


def test_diagnostics_rejects_limits(get_analyzer) -> None:  # type: ignore[no-untyped-def]
    if not _native.has_diagnostics_api():
        pytest.skip("native library without diagnostics API (ABI minor < 7)")
    analyzer = get_analyzer("prons")
    with pytest.raises(AnalysisError, match=r"RESOURCE_EXHAUSTED|exceeds"):
        analyzer.diagnostics("東京", max_output_bytes=1)
    with pytest.raises(AnalysisError, match=r"4 MiB|exceeds"):
        analyzer.diagnostics("x" * (4 * 1024 * 1024 + 1))
