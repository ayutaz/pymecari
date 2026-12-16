# pymecari

[日本語版 README はこちら / Japanese README](README_ja.md)

**pymecari is an unofficial, community-maintained Python binding for
[Google Mecari](https://github.com/google/mecari).
It is not an official Google product and is not affiliated with or endorsed by Google.**

Mecari is a C++20 Japanese pronunciation and pitch-accent predictor developed at Google
(Copyright Google LLC, Apache License 2.0). pymecari calls the official Mecari C++ core
in-process through a small C ABI, so you get the upstream analysis results from Python
without re-implementing the model and without spawning subprocesses.

> **Status: pre-release, work in progress.** Nothing has been published to PyPI yet.
> Items marked 🚧 below are still being verified and must not be read as supported.
> <!-- TODO(verify): remove this banner once the first release is published. -->

## Features

- Runs the **official Mecari C++ core** in-process (no re-implementation, no subprocess).
- One shared library per platform behind a stable C ABI (`native/include/pymecari/mecari_capi.h`),
  called from Python via `ctypes`. The same library is intended to be reused from Rust / Go / C# (Unity) later.
- Switch between the four official models: `readings`, `readings_pitch`, `prons`, `prons_pitch`.
- Automatic model download from the official release, SHA256 verification, local cache, and offline mode.
- Structured output: tokens, pronunciation parts, accent phrase boundaries and accent nucleus,
  character offsets **and** UTF-8 byte offsets into both the original and the normalized text.
- ICU data is embedded in the native library (same approach as the upstream web demo),
  so results do not depend on the ICU version installed on your OS.
  `build_info()["icu_data"]` was `"embedded"` in all 20 install-test jobs (5 platforms × Python 3.11–3.14) of
  [Build wheels run 49481571125](https://github.com/ayutaz/pymecari/actions/runs/49481571125).
  On Windows arm64 it was `"embedded"` too (Python 3.11–3.14, [Build wheels run 49697610921](https://github.com/ayutaz/pymecari/actions/runs/49697610921)).
- `ctypes` releases the GIL during native calls, so analysis can run in parallel from threads (`Analyzer.analyze_batch`).
- G2P helpers that turn results into phonemes / prosody symbols for TTS front-ends such as piper-plus.

## Installation

### From PyPI (planned)

```bash
pip install pymecari   # not published yet
```

pymecari is **not on PyPI yet**. The command above will work once the first release is published.
<!-- TODO(verify): switch to "available" after the first PyPI release. -->

### Until then

- **Wheels built by GitHub Actions:** open a successful run of the *Build wheels* workflow
  (`.github/workflows/build-wheels.yml`) in [ayutaz/pymecari Actions](https://github.com/ayutaz/pymecari/actions),
  download the artifact for your platform from its *Artifacts* section (`wheel-linux-x86_64`, `wheel-linux-aarch64`,
  `wheel-macos-arm64`, `wheel-macos-x86_64`, `wheel-windows-x64`, `wheel-windows-arm64`; downloading requires a GitHub
  sign-in, and artifacts expire after 14 days), unzip it, then `pip install ./pymecari-*.whl`.
- **Build from source:** see [docs/BUILDING.md](docs/BUILDING.md) (requires Bazel via bazelisk and clang).

Supported Python versions: CPython 3.11, 3.12, 3.13 and 3.14 — ✅ verified by the install tests on the
5 platforms listed under [Supported platforms](#supported-platforms) (standard GIL builds from `actions/setup-python`).
Free-threaded builds (`3.13t` / `3.14t`) — 🚧 not tested yet.
<!-- TODO(verify): add free-threaded CPython to the install-test matrix. -->

## Quick start

```python
>>> import pymecari
>>> pymecari.reading("今日はいい天気です。")        # reading (model "readings")
'きょうはいいてんきです'
>>> pymecari.pronunciation("今日はいい天気です。")  # pronunciation (model "prons")
'きょーわいーてんきです'
>>> for p in pymecari.accent("東京都に行きました。"):  # accent phrases (model "prons_pitch")
...     print(p.text, p.pron, p.accent_type)
東京都に とーきょーとに 3
行きました いきました 3
>>> pymecari.g2p("今日はいい天気です。")             # phonemes (model "prons_pitch")
['ky', 'o', 'o', 'w', 'a', 'i', 'i', 't', 'e', 'N', 'k', 'i', 'd', 'e', 's', 'u']
>>> pymecari.g2p("今日はいい天気です。", kana=True)  # katakana moras
['キョ', 'ー', 'ワ', 'イ', 'ー', 'テ', 'ン', 'キ', 'デ', 'ス']
```

```python
# Reuse an Analyzer explicitly (recommended for applications).
with pymecari.Analyzer("prons_pitch") as analyzer:
    result = analyzer.analyze("今日は良い天気です。")
    for token in result.tokens:
        print(token.surface, token.pron, token.start, token.end)

    results = analyzer.analyze_batch(["一文目。", "二文目。"], num_threads=4)
```

The outputs above were produced with the `models-20261212` models by a local macOS arm64 build.
Module-level helpers lazily create one shared `Analyzer` per model
(`pymecari.close_shared_analyzers()` frees them). The first call downloads the model
(about 15–26 MB compressed) into the cache.

Full API reference: [docs/API.md](docs/API.md).

## Models

pymecari uses the models published by Google in the Mecari release
[`models-20261212`](https://github.com/google/mecari/releases/tag/models-20261212)
(Apache License 2.0). Models are **not** bundled in the wheel; they are downloaded on first use.

| Key | What it outputs | Pitch accent | Typical use |
|---|---|---|---|
| `readings` | Orthographic reading (ふりがな-style, e.g. 東京 → とうきょう, は → は) | No | Furigana / reading annotation |
| `readings_pitch` | Same as `readings` | Yes (phrase boundaries + accent nucleus) | Readings with accent |
| `prons` | Pronunciation (e.g. 東京 → とーきょー, は → わ) | No | TTS front-end |
| `prons_pitch` (default) | Same as `prons` | Yes | TTS front-end with accent |

The examples in the table are taken from the upstream README. All four models return **hiragana**;
`prons` models write long vowels with `ー` and particles as spoken (は → わ, を → お).
Use `g2p(text, kana=True)` if you need katakana moras.

The upstream `tenji` model (Braille-compatible readings) is **not supported** by pymecari (❌, at most experimental).
See [docs/MODELS.md](docs/MODELS.md) for sizes, hashes and the cache layout.

## Cache and offline use

- Models are cached under, in order of precedence:
  `PYMECARI_CACHE_DIR` → `$XDG_CACHE_HOME/pymecari` → `~/.cache/pymecari`
  (Windows: `%LOCALAPPDATA%\pymecari\Cache`), at `<cache>/models/models-20261212/<file>`.
- `import pymecari` never touches the network. Downloads happen on first analysis or via
  `pymecari.download_model("prons_pitch")`.
- Every download is checked against a pinned SHA256 (the official list is
  [SHA256SUMS.txt](https://github.com/google/mecari/releases/download/models-20261212/SHA256SUMS.txt)).
- Set `PYMECARI_OFFLINE=1` (or pass `offline=True` to `Analyzer` / `ensure_model` / `download_model`)
  to forbid downloads; a missing model then raises `ModelNotFoundError` (also a `FileNotFoundError`).
- Set `PYMECARI_MODEL_BASE_URL` to download from a mirror (`<base>/<filename>`; `https`, `http` or `file`).
  The pinned SHA256 is still checked, so the mirror must serve identical files.
- You can also load a local file directly (no download, no SHA256 check):
  `pymecari.Analyzer(model_path="/path/to/mecari_prons_pitch.bin.xz")`.

```bash
# Pre-fetch on a machine with network access, then copy the cache directory.
PYMECARI_CACHE_DIR=./mecari-cache python -c "import pymecari; pymecari.download_model('prons_pitch')"
PYMECARI_CACHE_DIR=./mecari-cache PYMECARI_OFFLINE=1 python your_app.py
```

## Structured output

`Analyzer.analyze()` / `pymecari.analyze()` return an `AnalysisResult`
(frozen dataclasses with `to_dict()`; `AnalysisResult` also has `to_json()`).

```python
result = pymecari.analyze("2026年12月15日、東京へ。", model="prons_pitch")
result.text                # original input
result.normalized_text     # text after Mecari's input normalization
result.pron                # 'にせんにじゅーろくねんじゅーにがつじゅーごにちとーきょーえ'
result.moras               # moras of the whole text
for t in result.tokens:
    t.surface              # slice of the ORIGINAL text, e.g. '2026'
    t.start, t.end         # Python str (code point) offsets into the original text
    t.byte_start, t.byte_end          # UTF-8 byte offsets into the original text
    t.norm_start, t.norm_end          # code point offsets into normalized_text
    t.norm_byte_start, t.norm_byte_end
    t.is_semiotic, t.semiotic_type    # numbers, dates, ... ('2026' -> True, 'INTEGER')
    t.pron, t.moras
    for p in t.pron_parts:
        p.pron, p.moras, p.is_special, p.has_accent, p.phrase_start, p.accent_type
for ph in result.accent_phrases:      # () for models without pitch accent
    ph.text, ph.pron, ph.moras, ph.mora_count, ph.accent_type, ph.start, ph.end, ph.token_indices
```

Things that are easy to get wrong:

- **Character offsets vs. byte offsets.** `start`/`end` index the Python `str`
  (`text[t.start:t.end] == t.surface`), i.e. Unicode code points.
  `byte_start`/`byte_end` are UTF-8 byte offsets (`text.encode()[t.byte_start:t.byte_end]`).
  Neither is a UTF-16 offset, so convert before handing them to JavaScript / C# / Java.
  The `norm_*` fields refer to `normalized_text`, not to the original text.
- **`accent_type`: `0` vs. `None`, part vs. phrase.**
  - `AccentPhrase.accent_type`: the accent nucleus as a 1-based mora index **within the phrase**;
    `0` = *heiban* (flat, no fall); `None` = unknown. `AccentPhrase.moras` contains kana moras only,
    which is what `accent_type` counts.
  - `PronPart.accent_type`: the nucleus position **within that part** (1-based);
    `0` = the pitch does not fall inside this part; `None` = no accent information
    (`has_accent` is `False`, e.g. models without pitch accent or pauses).
  - Never treat `None` as `0`, and do not use `PronPart.accent_type` as the phrase's accent type.
- Special pronunciations such as `∅`, `*`, `sil-*` (punctuation is a pause) are flagged with
  `is_special` and are left out of `pron`, `moras` and accent phrases.
- See [docs/API.md](docs/API.md) for every field, the models API (`resolve_model`, `ensure_model(offline=...)`),
  errors (`PymecariError.status`) and environment variables (including `PYMECARI_MODEL_BASE_URL`).

## Supported platforms

Legend: ✅ Verified / 🚧 Being verified / ❌ Not supported

| Platform | Wheel platform tag | Wheel builds | Install test (Python 3.11–3.14) | Matches official CLI |
|---|---|---|---|---|
| Linux x86_64 | `manylinux_2_27_x86_64.manylinux_2_28_x86_64` | ✅ | ✅ | ✅ |
| Linux aarch64 | `manylinux_2_27_aarch64.manylinux_2_28_aarch64` | ✅ | ✅ | 🚧 |
| macOS arm64 | `macosx_11_0_arm64` | ✅ | ✅ | 🚧 |
| macOS x86_64 | `macosx_11_0_x86_64` | ✅ | ✅ | 🚧 |
| Windows x86_64 | `win_amd64` | ✅ | ✅ | 🚧 |
| Windows arm64 | `win_arm64` | ✅ | ✅ | 🚧 |

musllinux (Alpine etc.) and 32-bit platforms: ❌ no wheels.

Evidence (commit `879bfaf`, merged to `main` in PR #1, 2026-12-15):

- **Wheel builds** — [Build wheels run 49481571125](https://github.com/ayutaz/pymecari/actions/runs/49481571125):
  all six wheels were built on GitHub-hosted runners (Linux in the pinned manylinux_2_28 container,
  macOS with `MACOSX_DEPLOYMENT_TARGET=11.0`, Windows arm64 on `windows-11-arm`), repaired with auditwheel / delocate
  on Linux / macOS, and checked for the expected platform tag and native library dependencies.
- **Install test** — same run, 20 jobs = 5 platforms × CPython 3.11 / 3.12 / 3.13 / 3.14
  (runner images: Ubuntu 26.04 x86_64 via `ubuntu-latest`, Ubuntu 24.04 arm64, macOS 15 arm64, macOS 15 x86_64,
  Windows Server 2025). The job checks out only `tests/`, `scripts/ci/` and `pyproject.toml` (no `src/`), and
  `scripts/ci/install_test.py` creates a fresh venv,
  installs only the wheel plus pytest, and sets `PATH` to the venv's scripts directory so that no C/C++ compiler
  (`cc`, `c++`, `gcc`, `g++`, `clang`, `clang++`, `cl`, `clang-cl`) can be found. With that environment it
  (1) downloads the official models (SHA256-checked) and runs a smoke test that requires the package and the native
  library to load from site-packages, (2) runs `tests/integration` (495 passed in every job; any skip counts as a failure),
  (3) repeats the smoke test with `PYMECARI_OFFLINE=1` from the cache, and (4) checks that `PYMECARI_OFFLINE=1` with an
  empty cache raises `ModelNotFoundError`.
- **Windows arm64** — install-tested since PR #6 (commit `23163a7`), which runs the install test at the end of the
  macOS and Windows wheel jobs: [Build wheels run 49697610921](https://github.com/ayutaz/pymecari/actions/runs/49697610921) passed on Python 3.11 / 3.12 / 3.13 / 3.14 (arm64 CPython, runner
  image `windows-11-vs2026-arm64`) with the same `install_test.py` steps, 504 passed in each version, including the
  golden-output test. The job is still marked experimental in the workflow (a failure there does not fail the run).
- **Source-tree CI** — [CI run 49481571287](https://github.com/ayutaz/pymecari/actions/runs/49481571287) also passed:
  ruff + mypy, unit tests on Python 3.11–3.14, native build + gtest on Linux x86_64, integration tests with models,
  and offline mode without models.
- **Matches official CLI** — [Compatibility run 49510446754](https://github.com/ayutaz/pymecari/actions/runs/49510446754) (PR #2, commit `9c15783`, Linux x86_64 in the
  manylinux_2_28 container): for all four models, pymecari and the official `mecari_analyze_main` built from the same
  upstream commit produced byte-identical `mcorpus` and `ltsv` output for all 379 test units of
  `tests/data/test_sentences.tsv`, and tokenization, pronunciations, accent nuclei, phrase boundaries and normalized text
  matched in every unit (the only reported difference, `info:tokenization_exact=2`, is the documented merge of
  `㈱`-style tokens in the JSON API). The official CLI can only be built on Linux (it uses gloop fibers), so the other
  rows stay 🚧.
- **Same output on every platform** — the benchmark run showed one JSUT sentence where Windows x64 differed from
  Linux / macOS. The cause was a Windows-only bug in the upstream dependency subako_nlp (dictionary entries decoded from
  the wrong offset because of the unspecified evaluation order of function arguments; clang-cl evaluates right to left),
  fixed by `patches/0005-subako-nlp-entry-decoder-eval-order.patch`. With the fix, Windows x64, Linux x86_64 and macOS arm64
  produced identical output for 5,359 sentences × 3 models ([probe run 49516968925](https://github.com/ayutaz/pymecari/actions/runs/49516968925)). The benchmark numbers below
  were measured before the fix (the accuracy figures are the same on all three platforms either way).
  A golden-output test (`tests/integration/test_golden_outputs.py`, 4 models × 391 sentences) now runs in the install
  test; with the fix it passed on Linux x86_64 / aarch64, macOS arm64 / x86_64 and Windows x64 × Python 3.11–3.14
  ([Build wheels run 49519496060](https://github.com/ayutaz/pymecari/actions/runs/49519496060), PR #2, commit `668b6c2`).

<!-- TODO(verify): official CLI comparison on Linux aarch64; macOS / Windows can only be compared indirectly (the CLI does not build there). -->
<!-- TODO(verify): the Linux wheels carry manylinux_2_27 / 2_28 tags, but the install tests ran only on Ubuntu 26.04 (x86_64) and 24.04 (aarch64) runners; test on an older glibc distribution. -->
<!-- TODO(verify): the macOS wheels target macOS 11.0, but the install tests ran only on macOS 15 runners. -->

## Benchmarks

Measured once on GitHub-hosted runners in
[Benchmark run 49481571197](https://github.com/ayutaz/pymecari/actions/runs/49481571197)
(2026-12-15, commit `879bfaf`, the wheel built by the same run, CPython 3.12, models `models-20261212`).
Shared runners are noisy, so treat the speed numbers as rough ratios, not as guarantees.
Runner hardware, all tables and a separate local measurement are in [docs/BENCHMARKS.md](docs/BENCHMARKS.md).

Per-sentence latency (p50) and initialization time. (a) = text → katakana pronunciation
(`pyopenjtalk.g2p(kana=True)` / pymecari `prons`), (b) = text → pronunciation with accent
(`pyopenjtalk.extract_fullcontext` / pymecari `prons_pitch` `analyze`).

| | Linux x86_64 (`ubuntu-24.04`, AMD EPYC 7763, 4 vCPU) | macOS arm64 (`macos-15`, Apple M1 VM, 3 vCPU) | Windows x64 (`windows-2025`, 4 vCPU) |
|---|---|---|---|
| pymecari p50, (a) / (b) | 0.421 / 0.837 ms | 0.564 / 1.389 ms | 0.272 / 0.516 ms |
| pyopenjtalk 0.4.1 p50, (a) / (b) | 0.049 / 0.129 ms | 0.034 / 0.141 ms | 0.026 / 0.100 ms |
| pyopenjtalk-plus 0.4.1.post10 p50, (a) / (b) | 0.495 / 0.622 ms | 0.262 / 0.375 ms | 0.240 / 0.306 ms |
| pymecari init, (a) / (b) | 656 / 1020 ms | 698 / 1004 ms | 517 / 817 ms |
| pyopenjtalk init, (a) / (b) | 88 / 88 ms | 62 / 98 ms | 61 / 61 ms |
| pyopenjtalk-plus init, (a) / (b) | 250 / 250 ms | 154 / 181 ms | 205 / 195 ms |

- **pyopenjtalk is faster**: 5–17× lower per-sentence p50 than pymecari on every runner, and 7–13× faster to load.
  pyopenjtalk-plus ranges from 1.2× slower than pymecari (Linux, (a)) to 3.7× faster (macOS, (b)).
- Memory after loading: pymecari 51–133 MiB (`prons`) / 63–176 MiB (`prons_pitch`) depending on the OS,
  pyopenjtalk 35–45 MiB, pyopenjtalk-plus 80–115 MiB.

Accuracy (strict normalization; the values were identical on all three runners):

| System | JSUT basic5000: sentence exact match | JSUT: mora error rate | hard_readings: sentence exact match | JSUT: accent phrase boundary F1 | JSUT: accent nucleus F1 (phrase-final = flat) |
|---|---|---|---|---|---|
| pymecari `prons` | 91.72 % | 0.41 % | 86.06 % | – | – |
| pymecari `prons_pitch` | 90.98 % | 0.45 % | 87.27 % | 98.74 % | 96.58 % |
| pyopenjtalk | 71.54 % | 1.83 % | 89.09 % | 86.55 % | 72.42 % |
| pyopenjtalk-plus | 75.64 % | 1.42 % | 92.12 % | 91.29 % | 79.56 % |

- **JSUT basic5000**: 5,000 sentences with labels from
  [sarulab-speech/jsut-label](https://github.com/sarulab-speech/jsut-label) (CC-BY-SA 4.0 etc.; downloaded at
  benchmark time and not included in this repository). Mecari's training data is not public, so overlap with these
  sentences (taken from Wikipedia and the Tanaka corpus) cannot be ruled out, and the JSUT numbers may overstate
  pymecari's accuracy on unseen text.
- **hard_readings**: 165 difficult sentences written for this project (Apache-2.0). Here pymecari is the **lowest**
  of the four systems.

## piper-plus integration

pymecari can produce phonemes and piper-plus style prosody symbols
(`pymecari.phonemes.to_prosody_symbols`). See [docs/PIPER_PLUS.md](docs/PIPER_PLUS.md).

## Limitations

- **No part-of-speech tags, no lemmas / base forms.** Mecari is a pronunciation and pitch-accent
  predictor, not a morphological analyzer; it does not predict morphological features.
  Use MeCab / Sudachi / etc. if you need POS.
- Token boundaries are Mecari's short-unit words as predicted for pronunciation; they are not
  guaranteed to match other tokenizers.
- No user dictionary or forced readings yet (out of scope for now; see [docs/ROADMAP.md](docs/ROADMAP.md)).
- The `tenji` model and the auxiliary models (`mecari_pron_aligner.bin`, `mecari_foreign_to_kana.bin`) are not supported.
- All models target Tokyo Standard Japanese (標準語), as stated upstream.
- See [docs/TROUBLESHOOTING.md](docs/TROUBLESHOOTING.md) for common problems.

## License and attribution

- pymecari is licensed under the [Apache License 2.0](LICENSE).
- **Mecari** — Copyright Google LLC, Apache License 2.0 — <https://github.com/google/mecari>.
  pymecari builds the upstream source pinned as a git submodule (`third_party/mecari`).
- **Mecari models** — published by Google under the Apache License 2.0 at
  <https://github.com/google/mecari/releases/tag/models-20261212>. They are downloaded at runtime, not redistributed in the wheel.
- The native library statically links third-party code (abseil, ICU, protobuf, FlatBuffers, RE2,
  xxHash, marisa-trie, liblzma, libunibreak, ...). See [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
- "Google" and "Mecari" are used only to identify the upstream project. This project is not an official Google product.

## Related projects

Thanks to everyone who brought Mecari to other environments. Each project makes different trade-offs:

- [prj-beatrice/pymecari-readings](https://github.com/prj-beatrice/pymecari-readings) — a CPython extension
  built with Bazel that embeds the `readings` model. Focused on sentence readings and unknown words.
  pymecari differs by supporting all four models, structured output with offsets and accents, and multiple OSes.
- [nmori/mecari-csharp](https://github.com/nmori/mecari-csharp) — a full C# port of Mecari for .NET.
  pymecari instead calls the original C++ core, and embeds its own ICU data.
- [kofuk/mecari-go](https://github.com/kofuk/mecari-go) — runs upstream Mecari compiled to WebAssembly from Go via wazero.
  pymecari runs native code in-process and exposes a C ABI that could also serve Go in the future.

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md). Please report pymecari issues at
<https://github.com/ayutaz/pymecari/issues>; issues that reproduce with the official Mecari CLI belong upstream.
