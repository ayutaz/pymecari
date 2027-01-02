"""Tests for the training report and the offline accent comparison."""

from pathlib import Path
from types import SimpleNamespace

import pytest

from pymecari import _accent_eval as ae
from pymecari._training import Sample


def snap(*phrases, pron="はし", correct=True):
    return pron, phrases, dict(pron=True, boundary=True, accent=correct)


def test_nucleus_only_and_missing_accent():
    flat = snap((0, 1, "はし", 0))
    final = snap((0, 1, "はし", 2))
    assert ae.changes(flat, final) == {
        "pronunciation": False,
        "phrases": True,
        "boundary": False,
        "nucleus": True,
        "nucleus_only": True,
        "availability": False,
    }
    missing = ae.changes(flat, snap((0, 1, "はし", None)))
    assert missing["availability"]
    assert not missing["nucleus"]
    assert not missing["nucleus_only"]
    assert not any(ae.changes(flat, flat).values())
    assert not ae.changes(flat, snap((0, 1, "ばし", 1), pron="ばし"))["nucleus"]
    assert not ae.changes(flat, snap((0, 1, "はし", 1), pron="べつ"))["nucleus_only"]


def test_independent_boundary_and_nucleus_changes():
    before = snap((0, 1, "は", 1), (1, 2, "し", 0), (2, 3, "が", 0), pron="はしが")
    after = snap((0, 2, "はし", 2), (2, 3, "が", 1), pron="はしが")
    diff = ae.changes(before, after)
    assert diff["boundary"]
    assert diff["nucleus"]
    assert not diff["nucleus_only"]
    assert not ae.changes(before, snap((0, 3, "はしが", 1), pron="はしが"))["nucleus"]


def test_distinct_sentences_and_per_span_reports():
    samples = [
        Sample("a", "紙と橋", 0, 1, "紙", "かみ", "ok", 2),
        Sample("b", "紙と橋", 2, 3, "橋", "はし", "ok", 0),
        Sample("c", "雨天", 0, 2, "雨天", "うてん", "ok", 0),
    ]
    flat = snap((0, 1, "かみ", 0), (2, 3, "はし", 0), pron="かみとはし", correct=False)
    changed = snap((0, 1, "かみ", 2), (2, 3, "はし", 1), pron="かみとはし")
    old = snap((0, 2, "うてん", 0), pron="うてん")
    bad = snap((0, 2, "うてん", 2), pron="うてん", correct=False)
    base = [flat, (*flat[:2], changed[2]), old]
    raw = [changed, (*changed[:2], flat[2]), old]
    final = [*raw[:2], bad]
    diff = ae.summarize(samples, base, raw, final, {"紙"})
    all_rows = diff["overall"]["all"]
    assert all_rows["sentences"] == 2
    assert all_rows["changed_ids"]["nucleus_only"] == ["a", "c"]
    assert all_rows["annotated_spans"]["accent"]["improved"] == 1
    assert all_rows["annotated_spans"]["accent"]["regressed"] == 2
    assert diff["training"]["outside"]["changed"]["nucleus_only"] == 0
    assert diff["quantization"]["outside"]["annotated_spans"]["accent"]["regressed"] == 1
    assert diff["overall"]["outside"]["sentences"] == 1
    text = "\n".join(ae.render({"holdout": diff}))
    assert "| holdout | overall | outside | accent | 0 | 1 |" in text
    assert "雨天" not in str(diff)
    assert "うてん" not in text


@pytest.mark.parametrize("field", ["pron", "boundary", "accent"])
def test_missing_labels_or_unaligned_spans_are_not_improvements(field):
    known = dict(pron=True, boundary=True, accent=True)
    missing = dict(known)
    missing[field] = None
    assert ae.labelled_transition("accent", missing, known) == "unscored"
    assert ae.labelled_transition("accent", known, missing) == "unscored"
    if field != "accent":
        missing[field] = False
        missing["accent"] = False
        assert ae.labelled_transition("accent", missing, known) == "unscored"


@pytest.fixture
def bench(monkeypatch):
    # Package imports keep benchmarks.datasets separate from Hugging Face datasets.
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[2]))
    from benchmarks import eval_accent_changes

    return eval_accent_changes


def ph(ms, accent):
    return {"moras": list(ms), "accent": accent}


def test_same_reference_and_both_boundary_modes(bench):
    g = bench.Group(True)
    ref = [ph("カミ", 2), ph("アメ", 0)]
    wrong = [ph("カミ", 0), ph("アメ", 1)]
    g.score(ref, wrong, ref)
    g.score(ref, ref, wrong)
    g.score(ref, ref, [ph("カミアメ", 2)])
    g.score(ref, [ph("アメ", 0)], ref)
    g.score(ref, [ph("カミ", None), ph("アメ", 0)], ref)
    s = g.report()
    assert s["common_mora_sentences"] == 4
    assert s["boundary_sentences"]["regressed"] == 1
    assert s["boundary_sentences"]["unscored"] == 1
    assert s["nucleus_phrases"] == dict(
        improved=2, regressed=2, unscored=5, both_correct=1, both_wrong=0
    )
    assert s["events"]["nucleus_distinguish"]["base"]["n_ref"] == 3
    assert s["events"]["nucleus_odaka_as_heiban"]["base"]["n_ref"] == 0


def test_regression_counts_are_not_gold_scores(bench):
    def analyzer(accent):
        phrase = SimpleNamespace(
            start=0, end=1, pron="かみ", accent_type=accent, moras=("か", "み")
        )
        return SimpleNamespace(
            analyze=lambda _: SimpleNamespace(pron="かみ", accent_phrases=[phrase])
        )

    rows = [
        dict(id="p", text="紙", phrases=[ph("カミ", 2)]),
        dict(id="q", text="神", phrases=[ph("カミ", 0)]),
    ]
    for labelled in [False, True]:
        results = bench.evaluate(rows, analyzer(0), analyzer(2), {"紙"}, labelled=labelled)
        assert results["all"]["changed"]["nucleus_only"] == 2
        assert results["outside"]["changed_ids"]["nucleus_only"] == ["q"]
        if labelled:
            assert results["all"]["nucleus_phrases"]["improved"] == 1
            assert results["outside"]["nucleus_phrases"]["regressed"] == 1
        else:
            assert "nucleus_phrases" not in results["all"]
        assert "かみ" not in str(results)
    with pytest.raises(ValueError, match="distinct"):
        bench.evaluate(rows + rows, analyzer(0), analyzer(2), {"紙"}, labelled=False)
