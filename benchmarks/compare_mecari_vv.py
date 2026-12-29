"""Compare mecari_vv's original CLI path with the opt-in binding, without synthesis.

Pass a trusted checkout of 0266st/mecari_vv at 7e09690 with its CLI, runfiles
and prons_pitch model already provisioned. No third-party files are written.
"""

import argparse
import hashlib
import json
import runpy
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REFERENCE = "0fb61a1c123ba3ad2a091a72c4f3db180b571592afc6abb066059d715afb6795"


def compare(checkout: Path) -> dict:
    script = checkout / "scripts" / "mecari_vv.py"
    if hashlib.sha256(script.read_bytes()).hexdigest() != REFERENCE:
        raise ValueError("expected unmodified mecari_vv.py from 7e09690 (LF)")
    reference = runpy.run_path(str(script))
    adapter = runpy.run_path(str(ROOT / "examples" / "mecari_vv_backend.py"))
    rows = (ROOT / "tests/data/test_sentences.tsv").read_text(encoding="utf-8").splitlines()
    texts = [
        "今日はいい天気です。",
        "東京へ行く。",
        "3.5ドルです。",
        "これは何ですか？",
        "今夜は月がきれい。",
    ]
    for line in rows:
        if line.strip() and not line.startswith(("#", "id\t")):
            _, _, text = line.split("\t")
            texts.append(text)
    inputs = [text for text in texts if text.strip()]
    expected = reference["run_mecari_batch"](inputs)
    model = reference["MECARI_MODEL"]
    actual = adapter["run_pymecari_batch"](inputs, reference["MecariToken"], model_path=model)

    def kana(tokens):
        phrases = reference["tokens_to_accent_phrases"](tokens)
        return reference["accent_phrases_to_voicevox_kana"](phrases)

    token_errors = []
    kana_errors = []
    for i, (_, left, right) in enumerate(zip(inputs, expected, actual, strict=True)):
        if left != right:
            token_errors.append(i)
        if kana(left) != kana(right):
            kana_errors.append(i)
    return {
        "reference_sha256": REFERENCE,
        "model_sha256": hashlib.sha256(model.read_bytes()).hexdigest(),
        "count": len(inputs),
        "excluded_blank": len(texts) - len(inputs),
        "token_errors": token_errors,
        "kana_errors": kana_errors,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("checkout", type=Path)
    report = compare(parser.parse_args().checkout.resolve())
    print(json.dumps(report, indent=2))
    raise SystemExit(int(bool(report["token_errors"] or report["kana_errors"])))
