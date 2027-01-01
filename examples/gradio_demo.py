"""A small web demo: readings, accents and phonemes of the text you type.

Needs ``pip install gradio`` (not a pymecari dependency).

    python examples/gradio_demo.py            # http://127.0.0.1:7860
    python examples/gradio_demo.py --share    # a temporary public gradio.live link

pymecari is an unofficial community binding of Google's Mecari. It does not
output parts of speech or base forms.
"""

from __future__ import annotations

import argparse
from typing import Any

import pymecari
from pymecari.phonemes import to_phonemes

MODELS = ["prons_pitch", "readings_pitch", "prons", "readings"]
EXAMPLES = [
    "今日は良い天気ですね。",
    "橋の端で箸を使う。",
    "2026年12月15日に発表された。",
    "東京都庁は新宿にあります。",
]
MAX_CHARS = 2000


def _accent_mark(moras: tuple[str, ...], accent_type: int | None) -> str:
    """The moras of a phrase with ``＼`` after the accent nucleus.

    ``0`` (heiban, no fall) and ``None`` (no accent information) are different
    things and are shown differently.
    """
    text = "".join(moras)
    if accent_type is None:
        return f"{text}（不明）"
    if accent_type == 0:
        return f"{text}（平板）"
    return "".join(moras[:accent_type]) + "＼" + "".join(moras[accent_type:])


def analyze(
    text: str, model: str, profile: bool = False
) -> tuple[str, list[list[Any]], str, list[list[Any]]]:
    text = text[:MAX_CHARS]
    analyzer = pymecari.get_shared_analyzer(model)
    if profile:
        from pymecari.profiles import profile as build_profile  # noqa: PLC0415

        result = analyzer.analyze_with(text, dictionary=build_profile([text]))
    else:
        result = analyzer.analyze(text)
    phrases = [
        [p.text, p.pron, _accent_mark(p.moras, p.accent_type), p.accent_type]
        for p in result.accent_phrases
    ]
    tokens = [[t.surface, t.pron, t.start, t.end] for t in result.tokens]
    return result.pron, phrases, " ".join(to_phonemes(result)), tokens


def braille(text: str, kana: str) -> tuple[str, str]:
    """Preview the first-stage reading or an explicit full reading with edited spaces."""
    from pymecari.tenji import TenjiConverter, kana_to_tenji  # noqa: PLC0415

    if not kana:
        with TenjiConverter() as converter:
            kana = converter.japanese_to_kana_for_tenji(text[:MAX_CHARS]).output
    if len(kana) > MAX_CHARS:
        raise ValueError("kana exceeds the demo input limit")
    return kana, kana_to_tenji(kana).output


def build() -> Any:
    import gradio as gr  # noqa: PLC0415  (optional dependency)

    with gr.Blocks(title="pymecari demo") as demo:
        gr.Markdown(
            "# pymecari demo\n"
            "Readings, pitch accents and phonemes from "
            "[Mecari](https://github.com/google/mecari) through "
            "[pymecari](https://github.com/ayutaz/pymecari), an unofficial community "
            "binding (not a Google product). The accent columns are filled only by the "
            "`*_pitch` models."
        )
        with gr.Row():
            text = gr.Textbox(label="Text", value=EXAMPLES[0], lines=3, max_length=MAX_CHARS)
            model = gr.Dropdown(MODELS, value=MODELS[0], label="Model")
        profile = gr.Checkbox(label="Apply 0.6 reading profile (single line)", value=False)
        button = gr.Button("Analyze", variant="primary")
        pron = gr.Textbox(label="Reading / pronunciation (hiragana)")
        phrases = gr.Dataframe(
            headers=["phrase", "pron", "accent", "accent_type"],
            label="Accent phrases (＼ = fall after this mora)",
        )
        phonemes = gr.Textbox(label="Phonemes (pymecari.g2p)")
        tokens = gr.Dataframe(headers=["surface", "pron", "start", "end"], label="Tokens")
        other = gr.Dropdown(MODELS, value=MODELS[-1], label="Compare with")
        compare = gr.Button("Compare readings")
        baseline = gr.Textbox(label="Selected model without profile")
        alternate = gr.Textbox(label="Comparison model without profile")
        compare.click(
            lambda t, m, o: (analyze(t, m)[0], analyze(t, o)[0]),
            [text, model, other],
            [baseline, alternate],
        )
        outputs = [pron, phrases, phonemes, tokens]
        button.click(analyze, [text, model, profile], outputs, api_name="analyze")
        text.submit(analyze, [text, model, profile], outputs)
        with gr.Accordion("Braille preview", open=False):
            kana = gr.Textbox(
                label="Kana and spaces (clear to regenerate from text)", max_length=MAX_CHARS
            )
            dots = gr.Textbox(label="Braille")
            gr.Button("Convert to braille").click(braille, [text, kana], [kana, dots])
        gr.Examples(EXAMPLES, inputs=text)
    return demo


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--share", action="store_true", help="create a temporary public link")
    ap.add_argument("--port", type=int, default=7860)
    args = ap.parse_args()
    build().launch(share=args.share, server_port=args.port)


if __name__ == "__main__":
    main()
