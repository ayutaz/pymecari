"""String convenience calls use the existing selected-output native path."""

import pytest

import pymecari


@pytest.mark.parametrize(
    ("function", "model"), [("reading", "readings"), ("pronunciation", "prons")]
)
def test_convenience_strings_do_not_build_analysis(monkeypatch, function, model):
    class Analyzer:
        closed = False

        def analyze(self, text):
            raise AssertionError("structured output should not be built")

        def reading(self, text):
            return "reading:" + text

        def pronunciation(self, text):
            return "pronunciation:" + text

    def shared(name):
        assert name == model
        return Analyzer()

    monkeypatch.setattr(pymecari, "get_shared_analyzer", shared)
    assert getattr(pymecari, function)("東京") == function + ":東京"
