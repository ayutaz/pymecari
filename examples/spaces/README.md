---
title: pymecari demo
emoji: 🗾
colorFrom: blue
colorTo: indigo
sdk: gradio
app_file: app.py
pinned: false
license: apache-2.0
short_description: Japanese readings and pitch accents (unofficial Mecari)
---

# pymecari demo (Hugging Face Spaces)

Type Japanese text and get its pronunciation (hiragana), the pronunciation with pitch-accent
marks and a table of tokens, from [Google Mecari](https://github.com/google/mecari) through
[pymecari](https://github.com/ayutaz/pymecari).

pymecari is an **unofficial**, community-maintained Python binding. It is not an official
Google product and is not affiliated with Google. Mecari and its models are Copyright Google LLC,
Apache License 2.0.

The app installs `pymecari` from PyPI (`requirements.txt`). The first analysis with each model
downloads it from the official Mecari release (SHA256-checked) and caches it, so the first
request is slower.

To run it as a Space, copy `app.py`, `requirements.txt` and this `README.md` (the YAML block
at the top is the Space configuration) into a new Gradio Space. To run it locally:

```bash
pip install -r requirements.txt
python app.py   # http://127.0.0.1:7860
```
