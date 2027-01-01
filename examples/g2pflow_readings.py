"""Offline example with g2pflow 0.5.1 and a deliberately small kana dictionary."""

import tempfile
from pathlib import Path

from g2pflow.converters.japanese import JapaneseKanaConverter

from pymecari import Analyzer
from pymecari.compat.g2pflow import convert_readings, iter_spans

with tempfile.TemporaryDirectory() as folder, Analyzer("prons_pitch", offline=True) as analyzer:
    path = Path(folder) / "kana.tsv"
    path.write_text("ne\tn e\nko\tk o\n", encoding="utf-8")
    print(convert_readings(analyzer.analyze("猫"), JapaneseKanaConverter(str(path))))

    converter = JapaneseKanaConverter(str(path))
    texts = ["猫、猫。", "猫。" * 80]
    for text, spans in zip(texts, iter_spans(analyzer.analyze_iter(texts), converter), strict=True):
        assert "".join(s.text for s in spans) == text
        assert all(bool(s.words) == (s.text == "猫") for s in spans)
