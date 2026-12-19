"""Hugging Face Spaces demo: pronunciation, pitch accents and tokens of Japanese text.

pymecari is an unofficial community binding of Google's Mecari (Copyright Google LLC,
Apache-2.0); it is not a Google product. The first analysis with each model downloads
the model from the official Mecari release and caches it.
"""

from __future__ import annotations

from typing import Any

import gradio as gr

import pymecari

MODELS = ["prons_pitch", "prons"]
EXAMPLES = [
    "今日は良い天気ですね。",
    "橋の端で箸を使う。",
    "東京都庁は新宿にあります。",
]
MAX_CHARS = 1000


def _accent_mark(moras: tuple[str, ...], accent_type: int | None) -> str:
    """The moras of a phrase with ``＼`` after the accent nucleus.

    ``0`` (heiban, no fall) and ``None`` (no accent information) are shown differently.
    """
    if accent_type is None:
        return "".join(moras) + "？"
    if accent_type == 0:
        return "".join(moras) + "￣"
    return "".join(moras[:accent_type]) + "＼" + "".join(moras[accent_type:])


def analyze(text: str, model: str) -> tuple[str, str, list[list[Any]]]:
    text = text[:MAX_CHARS]
    if not text.strip():
        return "", "", []
    result = pymecari.analyze(text, model=model)
    if model.endswith("_pitch"):
        accented = " ".join(_accent_mark(p.moras, p.accent_type) for p in result.accent_phrases)
    else:
        accented = "(choose prons_pitch for accents)"
    tokens = [[t.surface, t.pron, t.start, t.end] for t in result.tokens]
    return result.pron, accented, tokens


with gr.Blocks(title="pymecari demo") as demo:
    gr.Markdown(
        "# pymecari demo\n"
        "Pronunciation and pitch accent of Japanese text from "
        "[Mecari](https://github.com/google/mecari) through "
        "[pymecari](https://github.com/ayutaz/pymecari), an **unofficial** community binding "
        "(not a Google product; Mecari is Copyright Google LLC, Apache-2.0). "
        "The first request per model downloads the model, so it is slower."
    )
    with gr.Row():
        text = gr.Textbox(label="Text", value=EXAMPLES[0], lines=3, max_length=MAX_CHARS)
        model = gr.Radio(MODELS, value=MODELS[0], label="Model")
    button = gr.Button("Analyze", variant="primary")
    pron = gr.Textbox(label="Pronunciation (hiragana)")
    accented = gr.Textbox(
        label="With accents (＼ = fall after this mora, ￣ = flat, ？ = no accent info)"
    )
    tokens = gr.Dataframe(headers=["surface", "pron", "start", "end"], label="Tokens")
    outputs = [pron, accented, tokens]
    button.click(analyze, [text, model], outputs, api_name="analyze")
    text.submit(analyze, [text, model], outputs)
    gr.Examples(EXAMPLES, inputs=text)

if __name__ == "__main__":
    demo.launch()
