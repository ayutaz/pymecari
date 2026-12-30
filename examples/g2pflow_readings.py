"""Offline example with g2pflow 0.5.1 and a deliberately small kana dictionary."""

import tempfile
from pathlib import Path

from g2pflow.converters.japanese import JapaneseKanaConverter

from pymecari import Analyzer
from pymecari.compat.g2pflow import convert_readings

with tempfile.TemporaryDirectory() as folder, Analyzer("prons_pitch", offline=True) as analyzer:
    path = Path(folder) / "kana.tsv"
    path.write_text("ne\tn e\nko\tk o\n", encoding="utf-8")
    print(convert_readings(analyzer.analyze("猫"), JapaneseKanaConverter(str(path))))
