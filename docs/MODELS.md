# Models

This page explains which Mecari models pymecari uses, how they are downloaded and verified, where
they are cached, and how to run without network access. The models come from the upstream
[Google Mecari](https://github.com/google/mecari) project; pymecari is an unofficial community
binding and does not bundle them in the wheel.

- [Quick start](#quick-start)
- [Available models](#available-models)
- [Download and verification](#download-and-verification)
- [Cache](#cache)
- [Offline and air-gapped use](#offline-and-air-gapped-use)
- [Sizes](#sizes)
- [Loading safety](#loading-safety)

Status legend: ✅ Verified / 🚧 Being verified / ❌ Not supported

## Quick start

A model is downloaded the first time you analyze with it. You can also fetch it explicitly:

```python
import pymecari
pymecari.download_model("prons_pitch", progress=True)  # download into the cache if needed
print(pymecari.model_path("prons_pitch"))              # where the model is (or would be) cached
```

Importing `pymecari` never touches the network. Downloads happen only on the first analysis with
a model or when you call `pymecari.download_model()`.

| Environment variable | Effect |
|---|---|
| `PYMECARI_CACHE_DIR` | Cache root (see [Cache](#cache)). |
| `PYMECARI_OFFLINE` | `1` / `true` / `yes` / `on` disables all downloads. A model that is not cached raises `ModelNotFoundError`. |
| `PYMECARI_MODEL_BASE_URL` | Download from a mirror instead of the official release (see [below](#download-and-verification)). |
| `PYMECARI_MMAP` | `0` / `false` / `no` / `off` disables the uncompressed `.bin` cache and memory-mapped loading (see [Cache](#cache)). |

## Available models

Upstream release: [`models-20261217`](https://github.com/google/mecari/releases/tag/models-20261217).
License of the models: Apache License 2.0. From the upstream README: *"The training data for
these models is not open-source but the trained models are available under the Apache 2
license."* All models target Tokyo Standard Japanese (標準語).

| Key (`model=`) | File | Upstream C++ analyzer class | `pron_type` | `has_pitch_accent` | Use | Status |
|---|---|---|---|---|---|---|
| `readings` | `mecari_readings.bin.xz` | `JapaneseAnalyzerLinearPronOnly<JapaneseLatticeMecariPronOnly>` | `readings` | `False` | Orthographic readings (furigana) | ✅ |
| `readings_pitch` | `mecari_readings_pitch.bin.xz` | `JapaneseAnalyzerLinear<JapaneseLatticeMecari>` | `readings` | `True` | Readings + accent phrase boundaries and accent nuclei | ✅ |
| `prons` | `mecari_prons.bin.xz` | `JapaneseAnalyzerLinearPronOnly<JapaneseLatticeMecariPronOnly>` | `prons` | `False` | Pronunciation (for TTS) | ✅ |
| `prons_pitch` (default) | `mecari_prons_pitch.bin.xz` | `JapaneseAnalyzerLinear<JapaneseLatticeMecari>` | `prons` | `True` | Pronunciation + accent phrase boundaries and accent nuclei (for TTS) | ✅ |
| `tenji` | `mecari_tenji.bin.xz` | `JapaneseAnalyzerLinearPronOnly<JapaneseLatticeMecariPronOnly>` | `tenji` | `False` | Braille-compatible readings | ❌ Not supported / experimental |

All four supported models are covered by the golden-output tests in the six-wheel
[candidate install run](https://github.com/ayutaz/pymecari/actions/runs/51355117988).
This verifies loading/output compatibility, not linguistic accuracy on all inputs.
See [platform scope](PLATFORMS.md) for optional Arrow and final-release boundaries.

The `model=` argument also accepts the upstream base name or file name as aliases:
`"mecari_prons_pitch"`, `"mecari_prons_pitch.bin.xz"` and `"mecari_prons_pitch.bin"` all mean
`"prons_pitch"`.

### `readings` vs. `prons`

From the upstream README:

| Text | `readings` | `prons` | `tenji` |
|:---|:---|:---|:---|
| 東京 | とうきょう | とーきょー | とーきょー |
| 平成 | へいせい | へーせー | へいせい |
| は (particle) | は | わ | わ |
| へ (particle) | へ | え | え |
| を (particle) | を | お | を |

- `readings` models produce traditional furigana-style readings.
- `prons` models produce what is actually pronounced (long vowels as `ー`, particles as
  spoken). They are the ones intended for TTS.
- Models with `pitch` in the name also predict accent phrase boundaries and the accent nucleus
  (down-step position) of each phrase. Without `pitch`, `PronPart.accent_type` is `None` and
  `AnalysisResult.accent_phrases` is empty.

All four models return **hiragana** in pymecari, as the upstream README states (for example
`pronunciation("今日はいい天気です。")` → `きょーわいーてんきです`). Use `g2p(text, kana=True)`
for katakana moras.

### `tenji` (not supported)

`mecari_tenji.bin.xz` produces Braille-compatible readings for the
[Tenji](https://github.com/google/tenji) project. It is outside pymecari's supported scope. The
`"tenji"` entry is listed in `pymecari.models.MODELS`, but it may be removed or behave
differently in the future. Per the upstream README, the foreign-script-to-kana model is embedded
in all Mecari models **except** `mecari_tenji.bin`, so this model handles Latin-script input
differently.

### Auxiliary models

The upstream release also contains two auxiliary models (C ABI v1 minor 4, pymecari 0.2.0 or later):

| Model | File | Size (bytes) | SHA256 | Used by |
|---|---|---:|---|---|
| `pron_aligner` | `mecari_pron_aligner.bin` (raw FlatBuffer, not XZ) | 556,696 | `f6a09e04b7f64de71424ea3ba7734a7b0a1ebd7dbe18495ff9d0befc42463918` | `pymecari.PronAligner`, downloaded on first use |
| — | `mecari_foreign_to_kana.bin` | 1,885,512 | — | not downloaded: every analysis model but `tenji` embeds the same kind of model, used by `Analyzer.foreign_to_kana` |

`pymecari.models.AUX_MODELS` lists `pron_aligner`; `pymecari download pron_aligner` fetches it.

## Download and verification

- Models are downloaded over HTTPS from
  `https://github.com/google/mecari/releases/download/models-20261217/`.
- pymecari pins the expected size and SHA256 of every model in `ModelSpec`
  (`pymecari.models.MODELS` and `AUX_MODELS`) and checks every downloaded or cached file against them. A
  mismatch raises `ModelIntegrityError`.
- A download is written to a temporary file, checked, and moved into place with `os.replace`.
- Transient network failures (connection errors, timeouts, HTTP 408/425/429 and 5xx) are retried
  3 times with exponential backoff. Other HTTP errors fail at once with `ModelDownloadError`.
- An inter-process file lock (`<file>.lock`) prevents concurrent processes from downloading the
  same model twice.
- A `<file>.verified` marker (size + mtime) lets later runs skip re-hashing. A corrupted cached
  file is deleted and downloaded again (or raises `ModelIntegrityError` in offline mode).
- `download_model(name, force=True)` always downloads again.
- `PYMECARI_MODEL_BASE_URL` switches the download source to a mirror (`http`, `https` or `file`
  URLs; files are fetched from `<base>/<filename>`). The pinned SHA256 is still verified, so the
  mirror must serve identical files.

### Checking a file manually

The SHA256 of the downloaded `.bin.xz` files is not copied into this document (it is pinned in
`pymecari.models.MODELS`). The authoritative list is the official
[`SHA256SUMS.txt`](https://github.com/google/mecari/releases/download/models-20261217/SHA256SUMS.txt).

```bash
curl -LO https://github.com/google/mecari/releases/download/models-20261217/SHA256SUMS.txt
sha256sum --ignore-missing -c SHA256SUMS.txt      # Linux
shasum -a 256 --ignore-missing -c SHA256SUMS.txt  # macOS
```

## Cache

Cache directory, in order of precedence:

1. `PYMECARI_CACHE_DIR`
2. `$XDG_CACHE_HOME/pymecari` (only if `XDG_CACHE_HOME` is an absolute path)
3. `%LOCALAPPDATA%\pymecari\Cache` on Windows, `~/.cache/pymecari` elsewhere

The code checks `PYMECARI_CACHE_DIR` and `XDG_CACHE_HOME` before it looks at the platform, so both
apply on Windows too (`pymecari.models.cache_dir()`). The platform unit suites cover this precedence; see the
[Windows/Linux unit evidence](PLATFORMS.md).

Layout:

```
<cache>/
  models/
    models-20261217/
      mecari_prons_pitch.bin.xz
      mecari_prons_pitch.bin.xz.verified
      mecari_prons_pitch.bin.xz.lock
      mecari_prons_pitch.bin          # uncompressed copy, made on first load
      mecari_prons_pitch.bin.lock
      mecari_readings.bin.xz
      ...
```

The uncompressed `mecari_<name>.bin` is made from the verified `.bin.xz` the first time a model
is loaded by name, and memory-mapped from then on (no XZ decompression; processes share it). It
costs extra disk space (the "Decompressed size" column [below](#sizes)), is checked against a
pinned SHA256 on every load, and is deleted and recreated if it does not match. To copy a cache
to an offline machine, copying the `.bin.xz` files is enough; with only the `.bin` files, a model
loads offline too (when memory-mapped loading is on). `PYMECARI_MMAP=0` turns this off. See
[API.md](API.md#model-loading) and [ARCHITECTURE.md](ARCHITECTURE.md#6-model-loading).

```python
import pymecari
print(pymecari.cache_dir())                 # the resolved cache directory (not created)
print(pymecari.model_path("prons_pitch"))   # where the model is (or would be) cached
```

To clear the cache, delete the directory. Models are downloaded again on next use.

## Offline and air-gapped use

Set `PYMECARI_OFFLINE=1` (or pass `offline=True` to `Analyzer` / `download_model`). Then provide
the model in one of two ways.

**1. Copy a pre-populated cache.** On a machine with network access:

```bash
PYMECARI_CACHE_DIR=/path/to/cache python -c "import pymecari; pymecari.download_model('prons_pitch')"
# copy /path/to/cache to the target, then on the target:
export PYMECARI_CACHE_DIR=/path/to/cache PYMECARI_OFFLINE=1
```

You can also place the file downloaded from the release page at
`<cache>/models/models-20261217/<file>` yourself. It is still verified against the pinned SHA256.

**2. Point an `Analyzer` at a model file.**

```python
from pymecari import Analyzer
with Analyzer("prons_pitch", model_path="/opt/models/mecari_prons_pitch.bin.xz") as a:
    result = a.analyze("今日は良い天気です。")
```

- Both `.bin.xz` and raw `.bin` (FlatBuffer) files are accepted.
- A file given with `model_path` is **not** SHA256-checked, and nothing is downloaded.
- The `model` argument is ignored: `model_info.name` comes from the file name, and
  `pron_type` / `has_pitch_accent` come from the model itself.

### Using an older model release

Each pymecari version pins one model release (`pymecari.MODEL_RELEASE`); upgrading pymecari can
change outputs when the release changes (0.2.1: `models-20261212` → `models-20261217`, see
[BENCHMARKS.md](BENCHMARKS.md#モデルのリリース間の比較models-20261212--models-20261217) for the
measured differences). To keep the previous outputs, either:

- pin pymecari (`pymecari==0.2.0` uses `models-20261212`), or
- download the older release's file from <https://github.com/google/mecari/releases> and pass it
  with `model_path` (`--model-path` on the command line). With pymecari 0.2.1, the
  `models-20261212` files give the same outputs as pymecari 0.2.0 (checked on the 5,000 JSUT
  sentences, 165 hard_readings and 391 test sentences). Check the file's SHA256 yourself:
  `model_path` files are not verified.

Model caches are per release (`<cache>/models/<release>/`), so several releases can live in one
cache directory. `pymecari preprocess` records the model's SHA-256 in its checkpoint and refuses to
resume a run with another model.

## Sizes

Compressed sizes are taken from the GitHub release assets of `models-20261217`; decompressed
sizes and SHA256 are those of the `.bin` inside each verified `.bin.xz` (pinned in
`ModelSpec.bin_size` / `bin_sha256`).

| File | Compressed size (bytes) | Decompressed size (bytes) | Decompressed SHA256 |
|---|---:|---:|---|
| `mecari_readings.bin.xz` | 14,992,520 | 17,234,280 | `047efa62…87491fd27` |
| `mecari_readings_pitch.bin.xz` | 26,280,884 | 29,793,944 | `d2e70b36…1381318c47` |
| `mecari_prons.bin.xz` | 15,178,696 | 17,444,288 | `c2593581…c5623b71` |
| `mecari_prons_pitch.bin.xz` | 25,312,888 | 28,460,512 | `addba190…0ec966a` |
| `mecari_tenji.bin.xz` | 12,717,308 | — | — |

Load time and memory per model: [BENCHMARKS.md](BENCHMARKS.md#モデルの読み込みとメモリ) (Japanese).

## Loading safety

- The native loader bounds XZ decompression (default 512 MiB output, configurable with
  `Analyzer(max_decompressed_bytes=...)`; the decoder memory limit is fixed at 256 MiB).
- It verifies the FlatBuffer with `flatbuffers::Verifier` before use. Corrupted or unsupported
  models are rejected with `ModelLoadError` instead of crashing (e.g. a non-model file gives
  `ModelLoadError` with `status == 3`, `INVALID_ARGUMENT`).
- Model bytes are loaded into memory (or memory-mapped from the SHA256-checked uncompressed
  cache) and verified. Upstream's `japanese_analyzer_file_loader.h`
  (documented upstream as not recommended for production) is not used. See
  [ARCHITECTURE.md](ARCHITECTURE.md).

## See also

- [README](../README.md)
- [API reference](API.md)
- [Architecture](ARCHITECTURE.md)
- [Benchmarks](BENCHMARKS.md)
- [Troubleshooting](TROUBLESHOOTING.md)
- [Third-party notices](../THIRD_PARTY_NOTICES.md)
