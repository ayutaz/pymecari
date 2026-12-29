"""Cross-check the shared five-model surface on difficult Unicode boundaries."""

import pytest

MODELS = [
    pytest.param(name, marks=pytest.mark.model(name))
    for name in ("readings", "readings_pitch", "prons", "prons_pitch", "tenji")
]
TEXTS = [
    "A\u200d B",
    "X \u200dY",
    "👨‍👩‍👧と𠮷野家",
    "葛\U000e0100飾区",
    "は\u3099らと㈱",
    "3.5ドル、十点五円。",
    "明日09:30。https://example.org",
    "駅前で会おう。" * 32,
]


@pytest.mark.parametrize("model", MODELS)
def test_five_model_matrix(model, get_analyzer):
    engine = get_analyzer(model)
    results = [engine.analyze(t) for t in TEXTS]
    assert engine.model_info.name == model
    assert engine.model_info.has_pitch_accent == model.endswith("_pitch")
    assert engine.analyze_batch(TEXTS, num_threads=2) == results
    assert list(engine.analyze_iter(TEXTS, num_threads=2, batch_size=3)) == results
    assert engine.reading_batch(TEXTS, num_threads=2) == [r.pron for r in results]
    for text, result in zip(TEXTS, results, strict=True):
        assert result.text == text
        assert engine.analyze_options(text, output_format="pron") == result.pron
        assert engine.analyze_options(text, output_format="compact") == result
        assert engine.analyze_options(text, output_format="json") == result
        assert engine.analyze_options(text, output_format="ltsv").endswith("\n\n")
        assert engine.analyze_options(text, output_format="mcorpus")
        raw = text.encode()
        for token in result.tokens:
            assert text[token.start : token.end] == token.surface
            assert raw[token.byte_start : token.byte_end].decode() == token.surface
