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
  <!-- TODO(verify): build_info()["icu_data"] == "embedded" on the local macOS arm64 build; confirm on every CI platform. -->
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

- **Wheels built by GitHub Actions:** download the wheel for your platform from the *Artifacts*
  section of a successful workflow run in [ayutaz/pymecari Actions](https://github.com/ayutaz/pymecari/actions),
  then `pip install ./pymecari-*.whl`.
  <!-- TODO(verify): name of the workflow that uploads wheels, and artifact naming. -->
- **Build from source:** see [docs/BUILDING.md](docs/BUILDING.md) (requires Bazel via bazelisk and clang).

Supported Python versions: 3.11 – 3.14 (including free-threaded builds) — 🚧 being verified.
<!-- TODO(verify): Python version matrix in CI. -->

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

| Platform | Wheel builds | Tests pass | Matches official CLI |
|---|---|---|---|
| Linux x86_64 (manylinux) | 🚧 | 🚧 | 🚧 |
| Linux aarch64 (manylinux) | 🚧 | 🚧 | 🚧 |
| macOS arm64 | 🚧 | 🚧 | 🚧 |
| macOS x86_64 | 🚧 | 🚧 | 🚧 |
| Windows x86_64 | 🚧 | 🚧 | 🚧 |

<!-- TODO(verify): fill each cell from CI results (link the run). musllinux / Windows arm64 are not planned for now. -->

## Benchmarks

Speed, memory and accuracy comparisons (including OpenJTalk) are tracked in
[docs/BENCHMARKS.md](docs/BENCHMARKS.md). No numbers are quoted here until they are measured.
<!-- TODO(verify): add a one-line summary with a link to the measured results. -->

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
