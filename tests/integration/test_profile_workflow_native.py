import pytest

from pymecari import ReadingOverride, TenjiConverter
from pymecari.compat.espnet import frontend
from pymecari.compat.pyopenjtalk import g2p_batch
from pymecari.profiles import profile
from pymecari.review import scan
from pymecari.tts import speech_features


@pytest.mark.model("prons_pitch")
def test_speech(get_analyzer):
    a = get_analyzer("prons_pitch")
    result = a.analyze("猫、犬。")
    vocabulary = {*speech_features(result).phones, "pau", "<s>", "</s>"}
    features = frontend(result, vocabulary, start="<s>", end="</s>")
    assert len(features.phones) == len(features.tones)
    assert features.phones[0] == "<s>"
    assert features.phones[-1] == "</s>"
    with pytest.raises(ValueError, match="vocabulary"):
        frontend(result, set())
    pair = g2p_batch(["猫、犬。", "  "], join=False, pause="|", devoice=False)
    assert "|" in pair[0]
    assert pair[1] == []
    candidates = list(scan([dict(id="a", text="今日は一日中雨だ。")], profile(), a, compare=a))
    assert candidates
    assert all(row["approved"] is False for row in candidates)


@pytest.mark.model("tenji")
def test_partial_tenji():
    with TenjiConverter() as a:
        # The basic kana vector in tests/data/tenji_cases.json comes from google/tenji.
        vector = a.japanese_to_tenji_with_overrides("愛", [ReadingOverride(0, 1, "あいうえお")])
        assert vector.output == "⠁⠃⠉⠋⠊"
        result = a.japanese_to_tenji_with_overrides(
            "今日は橋を渡った。", [ReadingOverride(3, 4, "はじ")]
        )
        assert result.reading == "きょーわ はじを わたった。"
        assert result.output == a.kana_to_tenji(result.reading).output
        assert result.source_edits[-1].destination_byte_end == len(result.reading.encode())
        assert result.source_edits[-1].source_end == len(result.source)
        with pytest.raises(ValueError, match="unaligned"):
            a.japanese_to_tenji_with_overrides("今日は橋を渡った。", [ReadingOverride(1, 2, "ひ")])


@pytest.mark.model("prons_pitch")
def test_domains_and_frontend(get_analyzer, tmp_path, capsys):
    import json

    from pymecari.cli import main
    from pymecari.tts import frontend as render
    from pymecari.tts import token_overlaps

    a = get_analyzer("prons_pitch")
    text = "東京、大阪。"
    result = a.analyze(text)
    data = render(result, {"a": {"a"}, "b": {"o"}})
    assert data.ipa
    assert data.phrases
    assert data.missing["a"] != data.missing["b"]
    assert token_overlaps(result, [(0, len(text))])[0][1] is False
    config = tmp_path / "config.json"
    config.write_text(
        json.dumps({"profile": ["numbers"], "explain": True, "fields": "pron"}), encoding="utf-8"
    )
    assert main(["analyze", "3本", "8本", "--config", str(config)]) == 0
    rows = [json.loads(line) for line in capsys.readouterr().out.splitlines()]
    assert [row["provenance"]["overrides"][0]["pron"] for row in rows] == ["さんぼん", "はっぽん"]


@pytest.mark.model("tenji")
def test_overrides_cli(tmp_path, capsys):
    import json

    from pymecari.cli import main

    edits = tmp_path / "edits.jsonl"
    edits.write_text(
        json.dumps([dict(start=0, end=1, pron="あいうえお")]) + "\n[]\n", encoding="utf-8"
    )
    assert (
        main(["tenji", "japanese-to-tenji", "愛", "猫", "--overrides", str(edits), "--explain"])
        == 0
    )
    rows = [json.loads(line) for line in capsys.readouterr().out.splitlines()]
    assert rows[0]["output"] == "⠁⠃⠉⠋⠊"
    assert rows[0]["explicit"][0]["end"] == 1
    assert rows[1]["source_edits"][-1]["source_codepoint_end"] == 1


@pytest.mark.model("prons_pitch")
def test_dictionary_stream(get_analyzer):
    analyzer = get_analyzer("prons_pitch")
    texts = ["約8本です。", "約8本です。", "東京", "9本"]
    dictionary = profile(texts)

    def source():
        yield from texts
        raise RuntimeError("reached end")

    stream = analyzer.analyze_iter_with(
        source(), dictionary=dictionary, batch_size=2, num_threads=2
    )
    values = [next(stream) for _ in texts]
    assert values == [analyzer.analyze_with(t, dictionary=dictionary) for t in texts]
    assert values == analyzer.analyze_batch_with(texts, dictionary=dictionary)
    with pytest.raises(RuntimeError, match="reached end"):
        next(stream)
