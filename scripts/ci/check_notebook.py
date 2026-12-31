"""Smoke test optional integrations on an installed candidate, with no deployment."""

import json
import runpy
from pathlib import Path

from datasets import Dataset


def main():
    examples = Path("examples")
    data = Dataset.from_dict({"text": ["APIを3回呼ぶ。", "今日は晴れた。"]})
    hf = runpy.run_path(str(examples / "hf_datasets.py"))
    assert data.map(hf["add_profile"], batched=True)["profile_pron"][0]
    local = runpy.run_path(str(examples / "gradio_demo.py"))
    assert local["build"]() and local["analyze"](data[0]["text"], "prons_pitch", True)[0]
    space = runpy.run_path(str(examples / "spaces/app.py"))
    assert space["analyze"]("猫。", "prons_pitch")[0]
    notebook = json.loads(
        (examples / "colab/pymecari_quickstart.ipynb").read_text(encoding="utf-8")
    )
    namespace = {}
    for cell in notebook["cells"]:
        code = "".join(cell["source"])
        if cell["cell_type"] == "code" and not code.startswith("%pip"):
            exec(compile(code, "quickstart", "exec"), namespace)


if __name__ == "__main__":
    main()
