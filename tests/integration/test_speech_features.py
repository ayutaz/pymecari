"""Token-level features retain silent tokens and reject invented alignments."""

import pytest

from pymecari.tts import speech_features


@pytest.mark.model("prons_pitch")
def test_shape(get_analyzer):
    engine = get_analyzer("prons_pitch")
    for text in [
        "東京へ、行く。",
        "ーーー１２３ーーー",
        "㈱と3.5ドル",
        "𠮷野家",
        "は\u3099ら",
        "明日は晴れ？",
        "A\u200d B",
    ]:
        result = engine.analyze(text)
        features = speech_features(result)
        assert len(features.phones) == len(features.high) == sum(features.word2ph)
        assert len(features.word2ph) == len(result.tokens)
        assert features.counts_for_spans([(0, len(text))]) == (len(features.phones),)
        assert all(0 <= i < len(features.phones) for i in features.pause_before)


@pytest.mark.model("prons_pitch")
def test_split_spoken_token(get_analyzer):
    f = speech_features(get_analyzer("prons_pitch").analyze("東京へ、行く。"))
    assert f.word2ph == (6, 1, 0, 3, 0)
    assert f.pause_before == (7,)
    assert f.counts_for_spans([(0, 3), (4, 6)]) == (7, 3)
    with pytest.raises(ValueError, match="splits"):
        f.counts_for_spans([(0, 1), (1, 7)])
    with pytest.raises(ValueError, match="ordered"):
        f.counts_for_spans([(0, 3), (1, 7)])


@pytest.mark.model("readings_pitch")
def test_readings_not_pronunciation(get_analyzer):
    with pytest.raises(ValueError, match="prons_pitch"):
        speech_features(get_analyzer("readings_pitch").analyze("東京"))
