"""Optional offline checks. Requires local third-party packages and model data."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
from importlib.metadata import version
from pathlib import Path

from pymecari import Analyzer
from pymecari.compat import pyopenjtalk as adapter
from pymecari.phonemes import to_prosody_symbols
from pymecari.tts import speech_features

TEXTS = ("東京へ行きます。", "今日はいい天気です。", "日本の首都は東京です。")


def compare_openjtalk():
    import pyopenjtalk

    if not os.path.isdir(pyopenjtalk.OPEN_JTALK_DICT_DIR):
        raise ValueError("prepare the Open JTalk dictionary before running offline")
    report = {"version": version("pyopenjtalk"), "cases": len(TEXTS)}
    for kana, mode in [(False, "phones"), (True, "kana")]:
        identical = 0
        for text in TEXTS:
            outputs = []
            for api in (pyopenjtalk, adapter):
                units = api.g2p(text, kana=kana, join=False)
                joined = api.g2p(text, kana=kana, join=True)
                if (
                    not isinstance(units, list)
                    or not units
                    or not all(isinstance(unit, str) and unit for unit in units)
                ):
                    raise ValueError(f"invalid {mode} token list")
                if not isinstance(joined, str) or joined != ("" if kana else " ").join(units):
                    raise ValueError(f"invalid {mode} join semantics")
                outputs.append(joined)
            identical += outputs[0] == outputs[1]
        report[mode + "_identical"] = identical
    return report


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def synthesize(model):
    import numpy as np
    import onnxruntime as ort
    from piper_plus.phonemize.token_mapper import map_sequence
    from piper_plus.voice import PiperConfig, PiperVoice

    config = Path(str(model) + ".json")
    settings = json.loads(config.read_bytes())
    lid = settings["language_id_map"]["ja"]
    session = ort.InferenceSession(str(model), providers=["CPUExecutionProvider"])
    voice = PiperVoice(config=PiperConfig.from_dict(settings), session=session)
    counts = []
    with Analyzer("prons_pitch", offline=True) as analyzer:
        for text in TEXTS:
            result = analyzer.analyze(text)
            features = speech_features(result)
            if not features.phones or len(features.phones) != sum(features.word2ph):
                raise ValueError("empty or inconsistent token alignment")
            # PiperVoice inserts BOS, EOS and interspersed padding itself.
            symbols = to_prosody_symbols(result, devoice=True)
            if symbols[0] != "^" or symbols[-1] != "$":
                raise ValueError("expected declarative input")
            mapped = map_sequence(symbols[1:-1])
            missing = set(mapped) - voice.config.phoneme_id_map.keys()
            if missing:
                raise ValueError(f"model is missing symbols: {sorted(missing)}")
            ids = voice.phonemes_to_ids(mapped)
            pcm = voice.synthesize_ids_to_raw(ids, language_id=lid)
            samples = np.frombuffer(pcm, dtype=np.int16)
            if not samples.size or samples.min() == samples.max():
                raise ValueError("empty or constant PCM")
            counts.append({"ids": len(ids), "samples": int(samples.size)})
    return {
        "onnxruntime": ort.__version__,
        "model_sha256": digest(model),
        "config_sha256": digest(config),
        "sample_rate": voice.config.sample_rate,
        "cases": counts,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--openjtalk", action="store_true")
    group.add_argument("--piper-model", type=Path)
    args = parser.parse_args()
    os.environ["PYMECARI_OFFLINE"] = "1"
    print(json.dumps(compare_openjtalk() if args.openjtalk else synthesize(args.piper_model)))
