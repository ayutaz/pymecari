"""Hugging Face Spaces demo: pronunciation, pitch accents and tokens of Japanese text.

pymecari is an unofficial community binding of Google's Mecari (Copyright Google LLC,
Apache-2.0); it is not a Google product. The first analysis with each model downloads
the model from the official Mecari release and caches it.
"""

from __future__ import annotations

import time
from typing import Any

import gradio as gr

import pymecari
from pymecari.analyzer import usable_cpu_count

MODELS = ["prons_pitch", "prons", "readings_pitch", "readings"]
EXAMPLES = [
    "今日は良い天気ですね。",
    "橋の端で箸を使う。",
    "東京都庁は新宿にあります。",
    "APIを3回呼ぶ。\n海外市場の動向を調べる。",
]
MAX_CHARS = 1000
MAX_SENTENCES = 16
MAX_QUEUE = 16
THREADS = min(4, usable_cpu_count())


def _accent_mark(moras: tuple[str, ...], accent_type: int | None) -> str:
    """The moras of a phrase with ``＼`` after the accent nucleus.

    ``0`` (heiban, no fall) and ``None`` (no accent information) are shown differently.
    """
    if accent_type is None:
        return "".join(moras) + "？"
    if accent_type == 0:
        return "".join(moras) + "￣"
    return "".join(moras[:accent_type]) + "＼" + "".join(moras[accent_type:])


def _candidate_preview(analyzer: Any, text: str) -> list[dict[str, Any]] | None:
    """Expose the optional 0.7 candidate path without breaking the 0.6 demo.

    The Space remains installable with the released 0.6.0 pin.  A newer wheel
    may provide ``analyze_nbest``.  Candidate scores are raw model scores and
    are deliberately shown as candidate data, never as probabilities.
    """
    method = getattr(analyzer, "analyze_nbest", None)
    if not callable(method):
        return None
    try:
        candidates = method(text, k=3)
    except Exception:
        # The stable four-model demo must continue to work when its native
        # library predates the optional candidate API.
        return None
    result = []
    for candidate in candidates:
        value = candidate.to_dict() if hasattr(candidate, "to_dict") else candidate
        if isinstance(value, dict):
            result.append(value)
    return result or None


def analyze(text: str, model: str) -> tuple[str, str, str, list[list[Any]], dict[str, Any], str]:
    if model not in MODELS:
        raise gr.Error("Unknown model / モデルを選んでください")
    if len(text) > MAX_CHARS:
        raise gr.Error(f"Use at most {MAX_CHARS} characters / 入力が長すぎます")
    sentences = [line for line in text.splitlines() if line.strip()]
    if len(sentences) > MAX_SENTENCES:
        raise gr.Error(f"Use at most {MAX_SENTENCES} lines / 文の数が多すぎます")
    if not sentences:
        return "", "", "", [], {"model": model, "results": []}, ""
    started = time.perf_counter()
    # Shared analyzers are created once per model; no native object is pickled.
    selected = pymecari.get_shared_analyzer(model).analyze_batch(sentences, num_threads=THREADS)
    partner = "prons" if model.startswith("readings") else "readings"
    companion = pymecari.get_shared_analyzer(partner).reading_batch(sentences, num_threads=THREADS)
    readings = companion if model.startswith("prons") else [r.pron for r in selected]
    prons = [r.pron for r in selected] if model.startswith("prons") else companion
    accented = [
        " ".join(_accent_mark(p.moras, p.accent_type) for p in r.accent_phrases)
        if model.endswith("_pitch")
        else "Choose a *_pitch model / アクセント付きモデルを選択"
        for r in selected
    ]
    tokens = [
        [i + 1, t.surface, t.pron, t.start, t.end]
        for i, result in enumerate(selected)
        for t in result.tokens
    ]
    rows = [r.to_dict() for r in selected]
    for row in rows:
        # A hosted result must not expose its server's cache path. Gradio clients
        # also interpret a nested `path` key as a downloadable file descriptor.
        row["model"].pop("path", None)
    candidate_preview = []
    for sentence, _result in zip(sentences, selected, strict=True):
        candidates = _candidate_preview(pymecari.get_shared_analyzer(model), sentence)
        if candidates is not None:
            candidate_preview.append({"text": sentence, "candidates": candidates})
    payload = {"model": model, "results": rows}
    if candidate_preview:
        payload["candidate_preview"] = candidate_preview
    elapsed = f"{time.perf_counter() - started:.3f} s (model loading included / モデル読込を含む)"
    return "\n".join(readings), "\n".join(prons), "\n".join(accented), tokens, payload, elapsed


with gr.Blocks(title="pymecari demo", analytics_enabled=False) as demo:
    gr.Markdown(
        "# pymecari demo\n"
        "Pronunciation and pitch accent of Japanese text from "
        "[Mecari](https://github.com/google/mecari) through "
        "[pymecari](https://github.com/ayutaz/pymecari), an **unofficial** community binding "
        "(not a Google product; Mecari is Copyright Google LLC, Apache-2.0). "
        "The first request per model downloads the model, so it is slower."
        "\n\n日本語の読み・発音・アクセントを表示する非公式のコミュニティ製デモです。"
        "Google 公式ではありません。1 行 1 文で複数文を入力できます。"
        f"最大 {MAX_CHARS} 文字、{MAX_SENTENCES} 文。空行は省略します。"
        "初回はモデルを取得します。[PyPI](https://pypi.org/project/pymecari/)"
    )
    with gr.Row():
        text = gr.Textbox(label="Japanese text / 日本語（1 行 1 文）", value=EXAMPLES[0], lines=3)
        model = gr.Radio(MODELS, value=MODELS[0], label="Model")
    button = gr.Button("Analyze", variant="primary")
    reading = gr.Textbox(label="Reading / 読み（ひらがな）")
    pron = gr.Textbox(label="Pronunciation / 発音（ひらがな）")
    accented = gr.Textbox(
        label="With accents (＼ = fall after this mora, ￣ = flat, ？ = no accent info)"
    )
    tokens = gr.Dataframe(headers=["sentence", "surface", "pron", "start", "end"], label="Tokens")
    raw = gr.JSON(label="Selected model result / 選択したモデルの JSON")
    elapsed = gr.Textbox(label="Time / 処理時間")
    outputs = [reading, pron, accented, tokens, raw, elapsed]
    button.click(
        analyze,
        [text, model],
        outputs,
        api_name="analyze",
        concurrency_id="analysis",
        concurrency_limit=1,
    )
    text.submit(
        analyze,
        [text, model],
        outputs,
        api_name="submit",
        api_visibility="private",
        concurrency_id="analysis",
        concurrency_limit=1,
    )
    gr.Examples(EXAMPLES, inputs=text)

demo.queue(max_size=MAX_QUEUE, default_concurrency_limit=1, api_open=False)

if __name__ == "__main__":
    demo.launch()
