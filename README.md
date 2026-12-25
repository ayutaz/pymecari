# pymecari

[English](README.md) | [日本語](README_ja.md)

[![CI](https://github.com/ayutaz/pymecari/actions/workflows/ci.yml/badge.svg)](https://github.com/ayutaz/pymecari/actions/workflows/ci.yml)
[![Build wheels](https://github.com/ayutaz/pymecari/actions/workflows/build-wheels.yml/badge.svg)](https://github.com/ayutaz/pymecari/actions/workflows/build-wheels.yml)
[![PyPI](https://img.shields.io/pypi/v/pymecari)](https://pypi.org/project/pymecari/)
[![Downloads](https://img.shields.io/pypi/dm/pymecari)](https://pypi.org/project/pymecari/)
[![Stars](https://img.shields.io/github/stars/ayutaz/pymecari)](https://github.com/ayutaz/pymecari/stargazers)
[![Release](https://img.shields.io/github/v/release/ayutaz/pymecari)](https://github.com/ayutaz/pymecari/releases)

Python bindings for [Google Mecari](https://github.com/google/mecari), a Japanese reading, pronunciation and pitch-accent predictor.

> **Unofficial.** pymecari is a community-maintained project. It is not an official Google product
> and is not affiliated with or endorsed by Google. Mecari itself is Copyright Google LLC (Apache License 2.0).

> **Development status:** This branch contains unreleased 0.5 candidate work. The published-wheel
> support statements below refer to 0.4.0; the current candidate has local Linux native, Tenji
> reference, scale, sanitizer and Windows regression evidence, while the final six-wheel matrix
> remains open. See [the release audit](docs/audit/remaining-scope.md).

## Installation

```bash
pip install pymecari
```

Pre-built wheels are on [PyPI](https://pypi.org/project/pymecari/) for Linux (x86_64, aarch64), macOS (arm64, x86_64)
and Windows (x64, arm64), so no compiler is needed. Each [GitHub Release](https://github.com/ayutaz/pymecari/releases)
carries the same files and a `SHA256SUMS.txt`.
To build from source instead, see [docs/BUILDING.md](docs/BUILDING.md) (needs Bazel via bazelisk, and clang).

Python: CPython 3.11–3.15 and the free-threaded builds `3.13t` / `3.14t` / `3.15t` ✅ (verified by the install
tests on all six platforms; the GIL stays disabled). See [docs/PLATFORMS.md](docs/PLATFORMS.md#python-versions).

## Quick start

```python
>>> import pymecari
>>> pymecari.reading("今日はいい天気です。")        # model "readings"
'きょうはいいてんきです'
>>> pymecari.pronunciation("今日はいい天気です。")  # model "prons"
'きょーわいーてんきです'
>>> for p in pymecari.accent("東京都に行きました。"):  # accent phrases, model "prons_pitch"
...     print(p.text, p.pron, p.accent_type)
東京都に とーきょーとに 3
行きました いきました 3
>>> pymecari.g2p("今日はいい天気です。")             # phonemes
['ky', 'o', 'o', 'w', 'a', 'i', 'i', 't', 'e', 'N', 'k', 'i', 'd', 'e', 's', 'u']
>>> pymecari.g2p("今日はいい天気です。", kana=True)  # katakana moras
['キョ', 'ー', 'ワ', 'イ', 'ー', 'テ', 'ン', 'キ', 'デ', 'ス']
>>> pymecari.analyze("2026年12月15日、東京へ。", model="prons_pitch").pron
'にせんにじゅーろくねんじゅーにがつじゅーごにちとーきょーえ'
```

In applications, create one `Analyzer` and reuse it:

```python
with pymecari.Analyzer("prons_pitch") as analyzer:
    result = analyzer.analyze("今日は良い天気です。")
    for token in result.tokens:
        print(token.surface, token.pron, token.start, token.end)
    results = analyzer.analyze_batch(["一文目。", "二文目。"], num_threads=4)
```

From the command line (large files, in order, resumable):

```bash
pymecari preprocess corpus.txt -o out.jsonl --fields pron,accent --progress 10
# pymecari preprocess corpus.txt -o out.jsonl --fields pron,accent --resume   # only if the previous run was interrupted
pymecari preprocess corpus.txt -o parallel.jsonl --fields pron,accent --workers 4   # 4 worker processes, same output
pymecari preprocess data.parquet -o out.parquet --workers auto  # v0.4.0; needs [parquet]
pymecari analyze "今日はいい天気です。"
pymecari corpus tokens.ltsv --output-format mcorpus -o sentences.mcorpus  # 0.5.0 RC
pymecari tenji japanese-to-tenji "東京の23区"
pymecari tenji kana-to-tenji "とーきょーの 23く"
```

For dataset conversion, `preprocess --model tenji --fields tenji_kana,tenji,tenji_kana_edits`
selects forward Tenji columns. The candidate also defines `tenji_hiragana` and
`tenji_hiragana_edits` for braille input. Use [the retry procedure](docs/MIGRATING_0_5.md#preprocessing-and-recovery) for failed rows.

The v0.4.0 release adds Parquet / Arrow IPC file multiprocessing. See the
[v0.4.0 release and verification record](docs/release-notes/v0.4.0-draft.md),
[development status](docs/design/v0.4.0-status.md) and
[preprocessing guide](docs/DATASET_PREPROCESSING.md). Ongoing v0.5 work is tracked in
[the remaining-scope audit](docs/audit/remaining-scope.md); that page does not indicate a v0.5 release.
It also adds `--memory-limit 2GiB`, an advisory worker/batch budget (not an OS memory limit).
Use `--max-text-chars N` to stop before inference on oversized decoded text; it does not bound input parsing or other columns.
See [usage patterns](docs/USE_CASES.md) for dataset and interactive examples.

The historical output examples above were produced with `models-20261212` and checked against
`models-20261217`; the current candidate defaults to the raw `models-20261223` assets. The first
call downloads the required model into the cache.
Easy to get wrong: `start`/`end` are Python `str` (code point) offsets and `byte_start`/`byte_end` are UTF-8 byte
offsets (neither is UTF-16); `accent_type` `0` means *heiban* (flat), while `None` means unknown / no accent information.
Every field is described in [docs/API.md](docs/API.md).

## Features

- Runs the **official Mecari C++ core** in-process via a small C ABI and `ctypes` (no re-implementation). The CLI can run multiple worker processes.
- Five analyzer models: `readings`, `readings_pitch`, `prons`, `prons_pitch`, and `tenji`.
- Google Tenji conversion: Japanese-to-kana, Japanese-to-Unicode-braille, kana-to-braille and
  braille-to-hiragana, with UTF-8 byte edit records and Python code-point spans.
- Structured output: tokens, pronunciation parts, accent phrase boundaries and accent nucleus,
  with character **and** UTF-8 byte offsets into both the original and the normalized text.
- Automatic model download with SHA256 verification, a local cache and an offline mode.
- ICU data is embedded in the native library, so results do not depend on the ICU version of your OS.
- The GIL is released during native calls. Batch/streaming APIs use native threads; free-threaded `analyze_batch` can parallelize result construction on Python threads ([threading](docs/ARCHITECTURE.md#7-threading-and-the-gil)), and `pymecari preprocess` processes TXT / JSONL / CSV / TSV files (gzip / zstd compressed too) and, with `pip install "pymecari[parquet]"`, Parquet / Arrow files, with checkpoints and resume ([large datasets](docs/DATASET_PREPROCESSING.md)).
- G2P helpers produce phonemes and prosody symbols for TTS front-ends such as [piper-plus](docs/PIPER_PLUS.md).
- Forced readings and accents on spans of a text, and user dictionaries (`Analyzer.analyze_with`, `UserDictionary`, `--user-dict`), using upstream's constrained analysis ([API](docs/API.md#forced-readings-and-user-dictionaries)).
- Upstream's auxiliary models: character-level alignment of a word and its reading, reading-to-pronunciation conversion (`PronAligner`), foreign words to kana (`Analyzer.foreign_to_kana`), and the Tenji whitespace model ([API](docs/API.md#auxiliary-models)).

## Models and offline use

| Key | Output | Pitch accent |
|---|---|---|
| `readings` | Orthographic reading (東京 → とうきょう, は → は) | No |
| `readings_pitch` | Same as `readings` | Yes |
| `prons` | Pronunciation (東京 → とーきょー, は → わ) | No |
| `prons_pitch` (default) | Same as `prons` | Yes |
| `tenji` | Tenji-compatible Japanese readings; no pitch fields | No |

- Models come from the official Mecari release
  [`models-20261223`](https://github.com/google/mecari/releases/tag/models-20261223) (Apache License 2.0).
  They are **not** bundled in the wheel. The reading/pronunciation models return hiragana; the
  `tenji` model returns the Tenji-compatible reading form. The separate Google Tenji
  `ja_tenji_whitespace.bin` model is loaded only for Japanese-to-Tenji conversion.
- `import pymecari` never touches the network. Downloads happen on first analysis or via `pymecari.download_model()`.
- `PYMECARI_CACHE_DIR` sets the cache, `PYMECARI_OFFLINE=1` forbids downloads, and
  `pymecari.Analyzer(model_path=...)` loads a local file.
- Current raw `.bin` assets are verified and memory-mapped directly; legacy `.bin.xz` assets are
  still accepted and can be expanded into a verified raw cache. Processes share the mapped model
  pages (`PYMECARI_MMAP=0` turns mmap off). How it works: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md#6-model-loading).
- Cache layout, hashes, mirrors and air-gapped setups: [docs/MODELS.md](docs/MODELS.md).

## Supported platforms

Legend: ✅ Verified / 🚧 Being verified / ❌ Not supported

| Platform | Wheel platform tag | Wheel builds | Install test (Python 3.11–3.15, 3.13t–3.15t) | Matches official CLI |
|---|---|---|---|---|
| Linux x86_64 | `manylinux_2_27_x86_64.manylinux_2_28_x86_64` | ✅ | ✅ | ✅ |
| Linux aarch64 | `manylinux_2_27_aarch64.manylinux_2_28_aarch64` | ✅ | ✅ | ✅ |
| macOS arm64 | `macosx_11_0_arm64` | ✅ | ✅ | 🚧 |
| macOS x86_64 | `macosx_11_0_x86_64` | ✅ | ✅ | 🚧 |
| Windows x86_64 | `win_amd64` | ✅ | ✅ | 🚧 |
| Windows arm64 | `win_arm64` | ✅ | ✅ | 🚧 |

musllinux (Alpine etc.) and 32-bit platforms: ❌ no wheels. On Alpine, use a glibc-based image such as `python:3.13-slim`
([why](docs/PLATFORMS.md#alpine-linux--musl-musllinux)).
Linux aarch64 is tested on GitHub's arm64 runners only, not yet on Graviton / Ampere / HPC hardware.
Details and evidence (CI runs, test method, open items): [docs/PLATFORMS.md](docs/PLATFORMS.md).

## Benchmarks

Measured once on GitHub-hosted runners (Linux x86_64, macOS arm64, Windows x64; CPython 3.12, models `models-20261212`,
[Benchmark run 49734974940](https://github.com/ayutaz/pymecari/actions/runs/49734974940), 2026-12-16, commit `353bfc5`):

- **Speed:** pyopenjtalk is faster: 8–12× lower per-sentence p50 than pymecari, and 6–15× faster to load.
  On Linux x86_64 (`ubuntu-24.04`, Intel Xeon 6975P-C, 4 vCPU), pymecari p50 was 0.315 ms (text → katakana pronunciation)
  and 0.767 ms (text → pronunciation with accent).
- **Same machine, 0.1.0 → 0.2.0** (WSL2 Ubuntu 24.04, AMD Ryzen 9 5900X with 24 logical CPUs, Python 3.12.3,
  2026-12-19): `reading_batch` with 24 threads went from 1,554 to 10,257 sentences/s (`prons`) and from 1,245 to
  5,401 (`prons_pitch`), about the official CLI's speed on the same machine; loading the model a second time went
  from 0.56–0.88 s to 0.05–0.07 s (pyopenjtalk: 0.09 s). The numbers above predate these changes.
- **Accuracy (JSUT basic5000, sentence exact match):** pymecari `prons_pitch` 90.98 %, pyopenjtalk 71.54 %,
  pyopenjtalk-plus 75.64 %. On our 165 hard_readings sentences, pymecari is the **lowest** of the four systems.
  Mecari's training data is not public, so the JSUT numbers may overstate accuracy on unseen text.

All tables, runner hardware, memory and caveats: [docs/BENCHMARKS.md](docs/BENCHMARKS.md) (Japanese).

## Documentation

The documents below, plus a reference generated from the docstrings, are also published as a site:
<https://ayutaz.github.io/pymecari/>.

| Document | Contents |
|---|---|
| [docs/API.md](docs/API.md) | Python API reference: every field, offsets, accents, errors, environment variables |
| [docs/MODELS.md](docs/MODELS.md) | Models, sizes, hashes, cache and offline use |
| [docs/PLATFORMS.md](docs/PLATFORMS.md) | Supported platforms and the evidence behind each mark |
| [docs/BENCHMARKS.md](docs/BENCHMARKS.md) | Speed, memory and accuracy; model loading and large datasets (Japanese) |
| [docs/DATASET_PREPROCESSING.md](docs/DATASET_PREPROCESSING.md) | Processing millions of texts: CLI, streaming, several processes, HPC (Japanese) |
| [examples/](examples/) | Basic use, batches, piper-plus, Hugging Face Datasets (`hf_datasets.py`), a Gradio web demo (`gradio_demo.py`), a Hugging Face Spaces demo ([`spaces/`](examples/spaces/); 🚧 not yet deployed as a Space), a Colab / Jupyter quickstart ([`colab/pymecari_quickstart.ipynb`](examples/colab/pymecari_quickstart.ipynb), [Open in Colab](https://colab.research.google.com/github/ayutaz/pymecari/blob/main/examples/colab/pymecari_quickstart.ipynb); 🚧 not yet run on Colab) |
| [docs/PIPER_PLUS.md](docs/PIPER_PLUS.md) | Phonemes and prosody symbols for piper-plus (Japanese) |
| [docs/TROUBLESHOOTING.md](docs/TROUBLESHOOTING.md) | Common problems |
| [docs/BUILDING.md](docs/BUILDING.md) | Building from source |
| [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) | How pymecari is put together |
| [docs/RELEASING.md](docs/RELEASING.md) | Release process (maintainers) |
| [docs/audit/remaining-scope.md](docs/audit/remaining-scope.md) | Current v0.5 investigation and explicitly unverified scope |
| [CONTRIBUTING.md](CONTRIBUTING.md) | How to contribute |
| [CHANGELOG.md](CHANGELOG.md) | Changes |

Report pymecari issues at <https://github.com/ayutaz/pymecari/issues>;
issues that also reproduce with the official Mecari CLI belong upstream.

## Limitations

- **No part-of-speech tags, no lemmas.** Mecari predicts pronunciation and pitch accent; it is not a
  morphological analyzer. Use MeCab, Sudachi, etc. if you need POS.
- Token boundaries are Mecari's short-unit words and may differ from other tokenizers.
- Tenji model-backed conversion is available in the 0.5 candidate API and CLI. The independent
  reference matched 29 conversion cases and 411 structured-analysis cases; final published-wheel
  verification remains a release gate.
- All models target Tokyo Standard Japanese (標準語), as stated upstream.

## License and attribution

- pymecari: [Apache License 2.0](LICENSE).
- **Mecari** — Copyright Google LLC, Apache License 2.0 — <https://github.com/google/mecari>.
  pymecari builds the upstream source pinned as a git submodule (`third_party/mecari`).
- **Mecari models** — published by Google under the Apache License 2.0. Downloaded at runtime, not redistributed in the wheel.
- Statically linked third-party code (abseil, ICU, protobuf, ...): [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
- "Google" and "Mecari" are used only to identify the upstream project. This project is not an official Google product.
