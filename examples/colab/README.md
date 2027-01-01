# Colab / Jupyter quickstart

pymecari is an unofficial, community-maintained binding for Google Mecari.
Open [pymecari_quickstart.ipynb](pymecari_quickstart.ipynb) in Colab or Jupyter.
The notebook installs the released PyPI 0.6.0 package with optional Parquet
support, then covers reading/pronunciation/accent, batches/streaming, CPU threads,
HF Dataset/IterableDataset, TXT/JSONL/Parquet CLI processing a small benchmark and a preview of reading rules.
Temporary files and analyzers are cleaned up at the end. No private dataset is needed.

On 2027-01-01 all **18 code cells** passed locally with the released
0.6.0 wheel, including the install cell and kana to braille and reverse
conversions. The check used Windows 11 x64 (Ryzen 9 5900X), CPython
3.12.13, nbclient and a prepared offline model cache.
<!-- TODO(verify): Run all cells on Google's hosted Colab with the pinned PyPI package. -->

To reproduce locally, use a dedicated environment: `%pip` cells install the
notebook's pinned package, so do not run the verifier in a development environment
whose installed pymecari you want to retain.

```bash
uv venv .cache/notebook-env --python 3.12
uv pip install --python .cache/notebook-env/bin/python \
  'pymecari[parquet]==0.6.0' datasets nbclient nbformat ipykernel pip
.cache/notebook-env/bin/python scripts/verify_examples.py --notebook --out .cache/notebook-check
```

For an unpublished local release candidate, run the verifier from the checkout
with `--notebook-local`; it replaces the notebook's released-package install in
the temporary execution copy and never edits or uploads the source notebook:

```bash
python scripts/verify_examples.py --notebook --notebook-local --out .cache/notebook-rc-check
```

On Windows use `Scripts/python.exe` instead of `bin/python`. Models download on
the first analysis; set `PYMECARI_CACHE_DIR` to reuse a prepared cache, and
`PYMECARI_OFFLINE=1` to require it. The verifier selects its own interpreter via a
temporary kernelspec, without changing the user's installed Jupyter kernels.
The benchmark cell uses repeated texts and excludes initialization/downloads; its
numbers are observations of that runtime, not promised library performance.

日本語: 上から順に実行して、読み・発音・アクセント、一括・ストリーミング処理、スレッド、
候補APIの有無の確認、
点字変換、JSONL / Parquet 前処理、HF Datasets と小さな計測を試せます。ローカルでは全コードセルを実行済みですが、
Colab 上の実行は未確認です。開発環境を置き換えないよう、検証には専用の仮想環境を使ってください。
