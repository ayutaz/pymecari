"""Local reader proposal for yomi_arena/readers/pymecari_main.py.

This adapter runs locally. The Arena's separate judging step may send text
to an external service. Use only data permitted by the benchmark.
"""

from pathlib import Path

PACKAGES = ("pymecari",)
PIP_INSTALLS = (("pymecari==0.6.0",),)
LABEL = "pymecari (readings)"


def reader(args):
    from pymecari import Analyzer  # noqa: PLC0415 - Arena provisions per-reader environments

    analyzer = Analyzer("readings")
    path = analyzer.model_info.path
    if path is not None:
        args.assets["mecari_readings.bin"] = Path(path)

    def read(text):
        tokens = analyzer.analyze(text).tokens
        kana = []
        for token in tokens:
            if token.pron:
                kana.append(token.pron)
            elif any(part.pron == "*" for part in token.pron_parts):
                args.omitted.append(token.surface)
        return "".join(chr(ord(c) + 96) if "ぁ" <= c <= "ゖ" else c for c in "".join(kana))

    return read
