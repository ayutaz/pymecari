"""Analyzer behaviour with a fake engine (no native library needed)."""

from __future__ import annotations

import json
import threading
import time
from collections.abc import Callable
from typing import Any

import pytest

import pymecari
from pymecari import AnalysisCandidate, AnalysisResult, PymecariError
from pymecari import analyzer as analyzer_mod


def test_analyze_returns_structured_result(make_analyzer: Callable[..., Any]) -> None:
    with make_analyzer() as a:
        r = a.analyze("東京に行きました。")
        assert isinstance(r, AnalysisResult)
        assert r.pron == "とーきょーにいきました"
        assert r.model.name == "prons_pitch"
        assert r.model.pron_type == "prons"
        assert r.has_pitch_accent
        assert [p.accent_type for p in r.accent_phrases] == [0, 3]
        assert a.model_info.has_pitch_accent


def test_shortcuts(make_analyzer: Callable[..., Any]) -> None:
    a = make_analyzer()
    assert a.reading("東京に行きました。") == "とーきょーにいきました"
    assert a.pronunciation("東京に行きました。") == "とーきょーにいきました"
    assert [p.pron for p in a.accent("東京に行きました。")] == ["とーきょーに", "いきました"]
    assert a.g2p("東京に行きました。", kana=True) == [
        "ト",
        "ー",
        "キョ",
        "ー",
        "ニ",
        "イ",
        "キ",
        "マ",
        "シ",
        "タ",
    ]


def test_g2p_uses_phonemes_module(make_analyzer: Callable[..., Any]) -> None:
    phonemes = pytest.importorskip("pymecari.phonemes")
    a = make_analyzer()
    result = a.analyze("東京に行きました。")
    assert a.g2p("東京に行きました。") == list(phonemes.to_phonemes(result))


def test_readings_model(make_analyzer: Callable[..., Any]) -> None:
    a = make_analyzer("readings")
    r = a.analyze("今日は東京へ行く")
    assert not r.has_pitch_accent
    assert r.accent_phrases == ()
    assert a.accent("今日は東京へ行く") == []
    assert a.model_info.pron_type == "readings"


def test_to_dict_and_json_roundtrip(make_analyzer: Callable[..., Any]) -> None:
    r = make_analyzer().analyze(" ㈱ＡＢ  12月 ")
    d = r.to_dict()
    assert json.loads(r.to_json()) == json.loads(json.dumps(d))
    assert d["tokens"][0]["pron_parts"][0]["accent_type"] is None
    assert d["model"]["name"] == "prons_pitch"
    assert "㈱" in r.to_json()  # ensure_ascii=False by default
    assert "\\u" in r.to_json(ensure_ascii=True)
    with pytest.raises(AttributeError):
        r.text = "x"  # type: ignore[misc]


def test_type_errors(make_analyzer: Callable[..., Any]) -> None:
    a = make_analyzer()
    with pytest.raises(TypeError):
        a.analyze(b"bytes")
    with pytest.raises(TypeError):
        a.analyze_batch(["ok", 1])


def test_analyze_options_uses_explicit_native_contract(make_analyzer: Callable[..., Any]) -> None:
    a = make_analyzer()
    calls: list[tuple[str, int, int, int]] = []

    def analyze_ex(text: str, input_format: int, output_format: int, flags: int) -> bytes:
        calls.append((text, input_format, output_format, flags))
        return json.dumps(a.fake_engine.analyze(text), ensure_ascii=False).encode()

    a.fake_engine.analyze_ex = analyze_ex  # type: ignore[attr-defined]
    result = a.analyze_options(
        "東京",
        output_format="json",
        normalize_input=False,
        predict_accents=False,
    )
    assert isinstance(result, AnalysisResult)
    assert calls == [("東京", 0, 0, 0)]
    with pytest.raises(ValueError, match="input_format"):
        a.analyze_options("東京", input_format="detect")


def test_diagnostics_is_explicit_and_bounded(make_analyzer: Callable[..., Any]) -> None:
    a = make_analyzer()
    calls: list[tuple[str, int]] = []

    def diagnostics(text: str, *, max_output_bytes: int = 0) -> dict[str, Any]:
        calls.append((text, max_output_bytes))
        return {
            "normalized_text": text,
            "has_normalization_changes": False,
            "sections": [{"title": "test", "messages": ["message"]}],
        }

    a.fake_engine.diagnostics = diagnostics  # type: ignore[attr-defined]
    assert a.diagnostics("東京", max_output_bytes=4096)["sections"][0]["title"] == "test"
    assert calls == [("東京", 4096)]
    with pytest.raises(ValueError, match="max_output_bytes"):
        a.diagnostics("東京", max_output_bytes=-1)


@pytest.mark.parametrize("limit", [-1, (16 << 20) + 1, 2**64, 2**64 + 1])
def test_bounded_json_rejects_invalid_limits_before_dispatch(
    make_analyzer: Callable[..., Any], limit: int
) -> None:
    with make_analyzer() as a:
        for method in (a.diagnostics, a.analyze_nbest):
            with pytest.raises(ValueError, match="max_output_bytes"):
                method("東京", max_output_bytes=limit)


def test_candidate_byte_spans_share_utf8_cursor() -> None:
    tokens = (
        {"surface": "𠮷", "pron": "よし", "orig_byte_begin": 0, "orig_byte_end": 4},
        {"surface": "野", "pron": "の", "orig_byte_begin": 4, "orig_byte_end": 7},
        {"surface": "野", "pron": "の", "orig_byte_begin": 5, "orig_byte_end": 7},
    )
    candidate = AnalysisCandidate(rank=1, pron="よしの", tokens=tokens)
    assert analyzer_mod._candidate_token_records("𠮷野", candidate, 0) == (
        (0, 1, "𠮷", "よし", 0),
        (1, 2, "野", "の", 0),
    )


def test_nbest_and_ambiguity_are_opt_in(make_analyzer: Callable[..., Any]) -> None:
    a = make_analyzer()

    def analyze_nbest(text: str, k: int = 5) -> dict[str, Any]:
        assert text == "東京"
        assert k == 3
        return {
            "normalized_text": text,
            "candidates": [
                {
                    "rank": 1,
                    "pron": "とうきょう",
                    "score": -1.0,
                    "tokens": [{"start": 0, "end": 2, "surface": "東京", "pron": "とうきょう"}],
                },
                {
                    "rank": 2,
                    "pron": "ひがしきょう",
                    "score": -2.0,
                    "tokens": [{"start": 0, "end": 2, "surface": "東京", "pron": "ひがしきょう"}],
                },
            ],
        }

    a.fake_engine.analyze_nbest = analyze_nbest  # type: ignore[attr-defined]
    candidates = a.analyze_nbest("東京", k=3)
    assert [candidate.pron for candidate in candidates] == ["とうきょう", "ひがしきょう"]
    assert candidates[0].score == -1.0
    report = a.analyze_ambiguity("東京", k=3)
    assert report.spans[0].to_dict() == {
        "start": 0,
        "end": 2,
        "surface": "東京",
        "readings": ["とうきょう", "ひがしきょう"],
        "reason": "candidate_disagreement",
        "byte_start": 0,
        "byte_end": 6,
    }


def test_nbest_requires_native_candidate_api(make_analyzer: Callable[..., Any]) -> None:
    with pytest.raises(PymecariError, match="candidate API"):
        make_analyzer().analyze_nbest("東京")


def test_ambiguity_does_not_report_segmentation_only_difference(
    make_analyzer: Callable[..., Any],
) -> None:
    a = make_analyzer()

    def analyze_nbest(text: str, k: int = 5) -> dict[str, Any]:
        return {
            "normalized_text": text,
            "candidates": [
                {
                    "rank": 1,
                    "pron": "abc",
                    "tokens": [{"start": 0, "end": 2, "surface": "東京", "pron": "abc"}],
                },
                {
                    "rank": 2,
                    "pron": "abc",
                    "tokens": [
                        {"start": 0, "end": 1, "surface": "東", "pron": "a"},
                        {"start": 1, "end": 2, "surface": "京", "pron": "bc"},
                    ],
                },
            ],
        }

    a.fake_engine.analyze_nbest = analyze_nbest  # type: ignore[attr-defined]
    assert a.analyze_ambiguity("東京", k=2).spans == ()


def test_ambiguity_joins_common_boundary_candidates(
    make_analyzer: Callable[..., Any],
) -> None:
    a = make_analyzer()

    def analyze_nbest(text: str, k: int = 5) -> dict[str, Any]:
        return {
            "normalized_text": text,
            "candidates": [
                {
                    "rank": 1,
                    "pron": "もくか",
                    "tokens": [
                        {"start": 0, "end": 1, "surface": "目", "pron": "もく"},
                        {"start": 1, "end": 2, "surface": "下", "pron": "か"},
                    ],
                },
                {
                    "rank": 2,
                    "pron": "もっか",
                    "tokens": [{"start": 0, "end": 2, "surface": "目下", "pron": "もっか"}],
                },
            ],
        }

    a.fake_engine.analyze_nbest = analyze_nbest  # type: ignore[attr-defined]
    report = a.analyze_ambiguity("目下", k=2)
    assert [(span.start, span.end, span.readings) for span in report.spans] == [
        (0, 2, ("もくか", "もっか"))
    ]


def test_close_is_idempotent_and_blocks_further_use(make_analyzer: Callable[..., Any]) -> None:
    a = make_analyzer()
    engine = a.fake_engine
    a.close()
    a.close()
    assert a.closed
    assert engine.closed
    assert "closed" in repr(a)
    with pytest.raises(PymecariError):
        a.analyze("x")


def test_context_manager_closes(make_analyzer: Callable[..., Any]) -> None:
    with make_analyzer() as a:
        pass
    assert a.closed


def test_analyze_batch_preserves_order_and_uses_threads(
    make_analyzer: Callable[..., Any],
) -> None:
    rng_delays = {f"文{i}": (i * 7919 % 13) / 1000 for i in range(40)}

    def delay(text: str) -> None:
        time.sleep(rng_delays.get(text, 0))

    a = make_analyzer(delay=delay)
    texts = list(rng_delays)
    results = a.analyze_batch(texts, num_threads=8)
    assert [r.text for r in results] == texts
    assert len(a.fake_engine.threads) > 1
    seq = a.analyze_batch(iter(texts), num_threads=1)
    assert [r.to_dict() for r in seq] == [r.to_dict() for r in results]


def test_analyze_batch_edge_cases(make_analyzer: Callable[..., Any]) -> None:
    a = make_analyzer()
    assert a.analyze_batch([]) == []
    assert [r.text for r in a.analyze_batch(["あ"])] == ["あ"]
    assert len(a.analyze_batch(["あ", "い"], num_threads=None)) == 2
    for bad in (0, -1, 1.5, True):
        with pytest.raises(ValueError, match="num_threads"):
            a.analyze_batch(["a"], num_threads=bad)


def test_analyze_batch_propagates_errors(make_analyzer: Callable[..., Any]) -> None:
    def delay(text: str) -> None:
        if text == "bad":
            raise pymecari.AnalysisError("boom")

    a = make_analyzer(delay=delay)
    with pytest.raises(pymecari.AnalysisError, match="boom"):
        a.analyze_batch(["a", "bad", "c"], num_threads=3)


def test_model_name_from_path() -> None:
    from pathlib import Path

    assert analyzer_mod._model_name_from_path(Path("mecari_prons.bin.xz")) == "prons"
    assert analyzer_mod._model_name_from_path(Path("/x/custom.bin")) == "custom"
    assert analyzer_mod._model_name_from_path(Path("weird")) == "weird"


def test_missing_model_path_raises(tmp_path: Any) -> None:
    with pytest.raises(pymecari.ModelNotFoundError):
        pymecari.Analyzer(model_path=tmp_path / "nope.bin.xz")


def test_unknown_model_name_raises() -> None:
    with pytest.raises(ValueError, match="unknown model"):
        pymecari.Analyzer("no_such_model")


def test_shared_analyzer_is_created_once(
    monkeypatch: pytest.MonkeyPatch, make_analyzer: Callable[..., Any]
) -> None:
    created: list[str] = []
    gate = threading.Event()

    def fake_analyzer(name: str) -> Any:
        created.append(name)
        gate.wait(0.05)
        return make_analyzer()

    monkeypatch.setattr(analyzer_mod, "Analyzer", fake_analyzer)
    monkeypatch.setattr(analyzer_mod, "_shared", {})
    got: list[Any] = []
    threads = [
        threading.Thread(target=lambda: got.append(analyzer_mod.get_shared_analyzer("prons_pitch")))
        for _ in range(8)
    ]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert created == ["prons_pitch"]
    assert len({id(a) for a in got}) == 1
    # aliases resolve to the same shared analyzer
    assert analyzer_mod.get_shared_analyzer("mecari_prons_pitch.bin.xz") is got[0]
    # module-level functions use it
    assert pymecari.pronunciation is not None
    analyzer_mod.close_shared_analyzers()
    assert got[0].closed


def test_module_level_functions(
    monkeypatch: pytest.MonkeyPatch, make_analyzer: Callable[..., Any]
) -> None:
    shared = {"prons_pitch": make_analyzer(), "prons": make_analyzer(), "readings": make_analyzer()}
    monkeypatch.setattr(analyzer_mod, "_shared", shared)
    assert pymecari.pronunciation("東京に行きました。") == "とーきょーにいきました"
    assert pymecari.reading("東京に行きました。") == "とーきょーにいきました"
    assert [p.accent_type for p in pymecari.accent("東京に行きました。")] == [0, 3]
    assert pymecari.analyze("東京に行きました。").model.name == "prons_pitch"
    assert pymecari.g2p("東京", kana=True) == ["東", "京"]


def test_public_api_surface() -> None:
    for name in pymecari.__all__:
        assert hasattr(pymecari, name), name
    assert isinstance(pymecari.__version__, str)
    assert issubclass(pymecari.ModelNotFoundError, pymecari.ModelError)
    assert issubclass(pymecari.ModelNotFoundError, FileNotFoundError)
    for cls in (
        pymecari.NativeLibraryError,
        pymecari.ModelError,
        pymecari.ModelDownloadError,
        pymecari.ModelIntegrityError,
        pymecari.ModelLoadError,
        pymecari.AnalysisError,
    ):
        assert issubclass(cls, pymecari.PymecariError)
    err = pymecari.ModelLoadError("bad", status=3)
    assert err.status == 3
    assert str(err) == "bad"


# ------------------------------------------------- analyze_iter / batch shortcuts
# (fake engine: no native batch API, so the fallback path is used)


def test_analyze_iter_fallback_order_and_outputs(make_analyzer: Callable[..., Any]) -> None:
    a = make_analyzer()
    texts = [f"東京に行きました。{i}" for i in range(23)]
    want = [a.analyze(t) for t in texts]
    got = list(a.analyze_iter(iter(texts), num_threads=3, batch_size=5))
    assert got == want
    assert list(a.analyze_iter(texts, batch_size=4, output="pron")) == [r.pron for r in want]
    assert a.reading_batch(texts, num_threads=2) == [r.pron for r in want]
    assert a.pronunciation_batch(texts) == [r.pron for r in want]
    assert a.accent_batch(texts[:3]) == [a.accent(t) for t in texts[:3]]
    assert a.g2p_batch(texts[:3], kana=True) == [a.g2p(t, kana=True) for t in texts[:3]]


def test_selected_fields_use_light_pron_path_and_keep_shapes(
    make_analyzer: Callable[..., Any],
) -> None:
    a = make_analyzer()
    text = "東京に行きました。"
    full = a.analyze(text).to_dict()
    assert a.analyze_fields(text) == {"pron": full["pron"]}
    assert a.analyze_fields(text, "pron,moras") == {
        "pron": full["pron"],
        "moras": list(a.analyze(text).moras),
    }
    assert a.analyze_fields(text, ["normalized"]) == {"normalized_text": full["normalized_text"]}
    assert a.analyze_fields(text, "full") == full
    assert [r["pron"] for r in a.analyze_batch_fields([text, text])] == [
        full["pron"],
        full["pron"],
    ]
    assert list(a.analyze_iter_fields([text, text], "pron", batch_size=1)) == [
        {"pron": full["pron"]},
        {"pron": full["pron"]},
    ]


def test_selected_fields_validate_and_return_errors(
    make_analyzer: Callable[..., Any],
) -> None:
    a = make_analyzer()
    with pytest.raises(ValueError, match="unknown field"):
        a.analyze_fields("東京", "bogus")
    with pytest.raises(ValueError, match="full"):
        a.analyze_fields("東京", "full,pron")
    with pytest.raises(ValueError, match="at least one"):
        a.analyze_fields("東京", [])
    with pytest.raises(ValueError, match="prosody_style"):
        a.analyze_fields("東京", "prosody", prosody_style="bad")


def test_prosody_checks_model_before_inference_or_iteration(
    make_analyzer: Callable[..., Any],
) -> None:
    def unexpected(*_: Any) -> None:
        pytest.fail("invalid field selection reached the engine or consumed input")

    with make_analyzer("readings", delay=unexpected) as a:
        with pytest.raises(ValueError, match="prosody needs"):
            a.analyze_fields("東京", "prosody")
        with pytest.raises(ValueError, match="prosody needs"):
            a.analyze_batch_fields(map(unexpected, ["東京"]), "pron,prosody")
        with pytest.raises(ValueError, match="prosody needs"):
            list(a.analyze_iter_fields(map(unexpected, ["東京"]), ["prosody"], on_error="return"))


def test_analyze_iter_validates_arguments(make_analyzer: Callable[..., Any]) -> None:
    a = make_analyzer()
    for bad in (0, -2, True, "4"):
        with pytest.raises(ValueError, match="batch_size"):
            a.analyze_iter(["a"], batch_size=bad)
        with pytest.raises(ValueError, match="num_threads"):
            a.analyze_iter(["a"], num_threads=bad)
    with pytest.raises(ValueError, match="output"):
        a.analyze_iter(["a"], output="dict")
    with pytest.raises(ValueError, match="on_error"):
        a.analyze_iter(["a"], on_error="skip")
    assert list(a.analyze_iter([])) == []
    with pytest.raises(TypeError):
        list(a.analyze_iter(["ok", 3]))


def test_usable_cpu_count_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PYMECARI_NUM_THREADS", "3")
    assert analyzer_mod.usable_cpu_count() == 3
    assert analyzer_mod._default_num_threads(100) == 3
    assert analyzer_mod._default_num_threads(2) == 2
    for bad in ("0", "-1", "x", ""):
        monkeypatch.setenv("PYMECARI_NUM_THREADS", bad)
        assert analyzer_mod.usable_cpu_count() >= 1


def test_cgroup_cpu_limit_parsing(monkeypatch: pytest.MonkeyPatch, tmp_path: Any) -> None:
    from pymecari import _cpu

    root = tmp_path / "cgroup"
    root.mkdir()
    proc = tmp_path / "cgroup.proc"
    proc.write_text("0::/\n", encoding="ascii")
    for content, expected in (
        ("max 100000\n", None),
        ("250000 100000\n", 3),
        ("50000 100000\n", 1),
        ("garbage", None),
    ):
        (root / "cpu.max").write_text(content, encoding="ascii")
        assert _cpu.cgroup_cpu_limit(root, proc) == expected
    # usable_cpu_count() caps the affinity mask with it
    monkeypatch.delenv("PYMECARI_NUM_THREADS", raising=False)
    monkeypatch.setattr(analyzer_mod, "_cgroup_cpu_limit", lambda: 1)
    assert analyzer_mod.usable_cpu_count() == 1


@pytest.mark.parametrize("kana", [False, True])
def test_stream_g2p(make_analyzer: Callable[..., Any], kana: bool) -> None:
    a = make_analyzer()
    texts = ["東京", "京都へ。", "", "東京"] * 7
    expected = [a.g2p(t, kana=kana) for t in texts]
    assert a.g2p_batch(iter(texts), kana=kana, num_threads=2) == expected
    it = iter(texts)
    stream = a.g2p_iter(it, kana=kana, batch_size=3, num_threads=2)
    assert next(stream) == expected[0]
    assert list(stream) == expected[1:]
    assert list(a.g2p_iter([])) == []
    with pytest.raises(TypeError, match=r"texts\[3\]"):
        a.g2p_batch([*texts[:3], None], num_threads=2)
    with pytest.raises(ValueError, match="batch_size"):
        list(a.g2p_iter(texts, batch_size=0))


def test_g2p_close_propagates_with_retained_inner_stream(make_analyzer, monkeypatch):
    a = make_analyzer()
    closed = []

    def results():
        try:
            yield a.analyze("東京")
            yield a.analyze("大阪")
        finally:
            closed.append(True)

    inner = results()
    monkeypatch.setattr(a, "analyze_iter", lambda *args, **kwargs: inner)
    stream = a.g2p_iter(["東京", "大阪"])
    assert next(stream) == a.g2p("東京")
    stream.close()
    assert closed == [True]


def test_ambiguity_uses_whole_token_groups_and_separate_adjacent_spans(make_analyzer):
    def candidate(rank, segments):
        tokens = tuple(
            {"start": lo, "end": hi, "surface": text[lo:hi], "pron": pron}
            for lo, hi, pron in segments
        )
        return AnalysisCandidate(rank, "".join(t["pron"] for t in tokens), tokens=tokens)

    text = "🌸東京橋下"
    candidates = (
        candidate(1, [(1, 3, "とーきょー"), (3, 4, "はし"), (4, 5, "した")]),
        candidate(2, [(1, 2, "とー"), (2, 3, "きょー"), (3, 4, "ばし"), (4, 5, "か")]),
    )
    report = make_analyzer()._ambiguity_from_candidates(text, candidates)
    assert [(s.surface, s.byte_start, s.byte_end) for s in report.spans] == [
        ("橋", 10, 13),
        ("下", 13, 16),
    ]
