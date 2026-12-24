---
title: pymecari demo
emoji: 🗾
colorFrom: blue
colorTo: indigo
sdk: gradio
sdk_version: 6.34.0
app_file: app.py
pinned: false
license: apache-2.0
short_description: Japanese readings and pitch accents (unofficial Mecari)
---

# pymecari demo (Hugging Face Spaces)

Enter one Japanese sentence per line and get reading, pronunciation (hiragana),
pitch-accent marks, tokens, selected-model JSON and elapsed time, from
[Google Mecari](https://github.com/google/mecari) through
[pymecari](https://github.com/ayutaz/pymecari).

pymecari is an **unofficial**, community-maintained Python binding. It is not an official
Google product and is not affiliated with Google. Mecari and its models are Copyright Google LLC,
Apache License 2.0.

The app installs `pymecari` from PyPI (`requirements.txt`). The first analysis with each model
downloads it from the official Mecari release (SHA256-checked) and caches it, so the first
request is slower.

The released demo exposes four stable analyzer models (`readings`,
`readings_pitch`, `prons`, `prons_pitch`). The 0.5 candidate's Tenji conversion
is demonstrated separately in `examples/tenji.py` and is not presented as a
hosted feature until its native build and official vectors pass.
Shared analyzers are reused. A request is limited to 1,000 characters total and
16 non-empty lines; oversized requests are rejected, never silently truncated.
Both submission events share one concurrency group (one request at a time),
with at most 16 queued requests. Native threads follow the usable CPU budget
(capped at four). Gradio analytics is disabled. This demo needs only a CPU.

日本語を 1 行 1 文で入力すると、読み・発音・アクセント・トークン・JSON・処理時間を表示します。
4 モデルを切り替えられます。空行は省略し、長すぎる入力は省略せずに拒否します。
非公式のコミュニティ製デモであり、Google 公式ではありません。

The demo pins the released `pymecari==0.4.0` and Gradio version for reproducibility;
update the pin only after the next package is actually published. Local validation
and hosted Space verification are separate. No Space has been published by this change.
<!-- TODO(verify): deploy to an approved CPU Space and check the hosted UI/cold start. -->

To run it as a Space, copy `app.py`, `requirements.txt` and this `README.md` (the YAML block
at the top is the Space configuration) into a new Gradio Space. To run it locally:

```bash
pip install -r requirements.txt
python app.py   # http://127.0.0.1:7860
```

From the repository, `python scripts/verify_examples.py --spaces --out .cache/examples`
checks all four models, rejected inputs and simultaneous requests through a local
HTTP queue. It starts only a loopback server, with no public share. A local RC
check on 2026-12-25 passed on Windows 11 / CPython 3.12.13 with the candidate
source, a prepared offline model cache and Gradio 6.34.0. This validates the
local source path only; the 0.4.0 wheel, hosted UI, cold start and hosted
resource limits remain separate checks. JSON excludes the server's model cache path.
