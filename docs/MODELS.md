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

## 0.6 model selection

The bundled manifest keeps the 0.5.1 model releases. Phoneme mapping and
braille conversion can still change. Follow the [migration guide](MIGRATING_0_6.md)
before resuming a dataset. [Pronunciation training](TRAINING.md) writes
a separate model. Select it with `Analyzer(model_path=...)` after checking
its digest. It does not replace the named `prons_pitch` cache entry.

## 0.5.1 output changes

To reproduce 0.5.0 results or resume a 0.5.0 job, pin `pymecari==0.5.0`.
The `readings` model now returns もくか for 目下 in 目下の課題は人手不足だ。
The same sentence returned もっか with the 0.5.0 model. Swapping the two
model files on each native build reproduced the change with the new model
on both builds. For this use of 目下, specify the reading for its exact span.

```python
from pymecari import Analyzer, ReadingOverride

with Analyzer("readings") as analyzer:
    result = analyzer.analyze_with("目下の課題は人手不足だ。", [ReadingOverride(0, 2, "もっか")])
    assert result.pron.startswith("もっか")
```

## Available models

Default upstream release: [`models-20261226`](https://github.com/google/mecari/releases/tag/models-20261226).
License of the models: Apache License 2.0. From the upstream README: *"The training data for
these models is not open-source but the trained models are available under the Apache 2
license."* All models target Tokyo Standard Japanese (標準語).

| Key (`model=`) | File | Upstream C++ analyzer class | `pron_type` | `has_pitch_accent` | Use | Status |
|---|---|---|---|---|---|---|
| `readings` | `mecari_readings.bin` | `JapaneseAnalyzerLinearPronOnly<JapaneseLatticeMecariPronOnly>` | `readings` | `False` | Orthographic readings (furigana) | ✅ |
| `readings_pitch` | `mecari_readings_pitch.bin` | `JapaneseAnalyzerLinear<JapaneseLatticeMecari>` | `readings` | `True` | Readings + accent phrase boundaries and accent nuclei | ✅ |
| `prons` | `mecari_prons.bin` | `JapaneseAnalyzerLinearPronOnly<JapaneseLatticeMecariPronOnly>` | `prons` | `False` | Pronunciation (for TTS) | ✅ |
| `prons_pitch` (default) | `mecari_prons_pitch.bin` | `JapaneseAnalyzerLinear<JapaneseLatticeMecari>` | `prons` | `True` | Pronunciation + accent phrase boundaries and accent nuclei (for TTS) | ✅ |
| `tenji` | `mecari_tenji.bin` | `JapaneseAnalyzerLinearPronOnly<JapaneseLatticeMecariPronOnly>` | `tenji` | `False` | Readings for Japanese braille conversion | ✅ [0.5.0 release tests](PLATFORMS.md) |

The four reading/pronunciation models are covered by the golden-output tests in the six-wheel
[0.5.0 release run](https://github.com/ayutaz/pymecari/actions/runs/52296159070).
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

The reading/pronunciation models return **hiragana** in pymecari, as the upstream README states (for example
`pronunciation("今日はいい天気です。")` → `きょーわいーてんきです`). Use `g2p(text, kana=True)`
for katakana moras.

### `tenji`

`mecari_tenji.bin` produces the reading form consumed by the
[Tenji](https://github.com/google/tenji) project. The
`TenjiConverter` exposes Japanese-to-kana-for-Tenji and Japanese-to-Tenji conversion when the
native Tenji adapter and its whitespace model are available.
For the 0.6 reference run see the [candidate audit](audit/v060.md#pr-117).
See the [historical comparison](benchmarks/v0.5.0/official-cli-comparison-20261224.md)
for the independent reference cases and normalization differences. All six 0.5.0 wheels passed the
[installed Tenji checks](PLATFORMS.md). Kana-to-Tenji and Tenji-to-Hiragana
are model-free. Per the upstream README, the foreign-script-to-kana model is embedded in all
Mecari models **except** `mecari_tenji.bin`, so this model handles Latin-script input differently.

### Auxiliary models

The following auxiliary models are available separately.

| Model | File | Size (bytes) | SHA256 | Used by |
|---|---|---:|---|---|
| `pron_aligner` | `mecari_pron_aligner.bin` (raw FlatBuffer, not XZ) | 556,696 | `f6a09e04b7f64de71424ea3ba7734a7b0a1ebd7dbe18495ff9d0befc42463918` | `pymecari.PronAligner`, downloaded on first use |
| `foreign_to_kana` | `mecari_foreign_to_kana.bin` | 1,885,512 | `1e84189d…` | standalone foreign-script conversion; embedded in analysis models other than `tenji` |
| `tenji_whitespace` | `ja_tenji_whitespace.bin` | 2,315,808 | `ad845095…` | Google Tenji whitespace insertion; separate `google/tenji` release |

`pymecari.models.AUX_MODELS` lists all three entries; `pymecari download NAME` fetches the selected
artifact. The foreign-to-kana model is explicit in v0.5 and is never silently added to a Tenji
conversion.

## Download and verification

- Models are downloaded over HTTPS from
  `https://github.com/google/mecari/releases/download/models-20261226/` (Tenji whitespace uses
  `https://github.com/google/tenji/releases/download/models-20261227/`).
- pymecari pins the expected size and SHA256 of every model in `ModelSpec`
  (`pymecari.models.MODELS` and `AUX_MODELS`) and checks every downloaded or cached file against them. A
  mismatch raises `ModelIntegrityError`.
- A download is written to a temporary file, checked, and moved into place with `os.replace`.
- Transient network failures (connection errors, timeouts, HTTP 408/425/429 and 5xx) are retried
  3 times with exponential backoff. Other HTTP errors fail at once with `ModelDownloadError`.
- An inter-process file lock (`<file>.lock`) prevents concurrent processes from downloading the
  same model twice.
- The lock is used for both raw `.bin` releases and legacy `.bin.xz` releases. If several
  processes start with an empty cache, one process downloads the artifact and the others
  re-check the verified file after acquiring the lock; they do not publish partial bytes.
- Downloads and XZ expansion use process-specific temporary files and atomic replacement. A
  stale `.part` or `.tmp` file from an interrupted process is ignored and removed on the next
  attempt. A truncated XZ stream is never promoted to a `.bin` sidecar.
- A `<file>.verified` marker records the release and artifact provenance for diagnostics. It is
  not an integrity boundary: model loads verify the cached size and SHA-256. A
  corrupted cached file is deleted and downloaded again (or raises `ModelIntegrityError` in
  offline mode).
- `download_model(name, force=True)` downloads again when online and raises `ModelDownloadError` offline.
- `PYMECARI_MODEL_BASE_URL` switches the download source to a mirror (`http`, `https` or `file`
  URLs; files are fetched from `<base>/<filename>`). The pinned SHA256 is still verified, so the
  mirror must serve identical files.

### Checking a file manually

The SHA256 of the downloaded files is not copied into this document (it is pinned in
`pymecari.models.MODELS`). The authoritative list is the official
[`SHA256SUMS.txt`](https://github.com/google/mecari/releases/download/models-20261226/SHA256SUMS.txt).

```bash
curl -LO https://github.com/google/mecari/releases/download/models-20261226/SHA256SUMS.txt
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
    models-20261226/
      mecari_prons_pitch.bin
      mecari_prons_pitch.bin.verified
      mecari_prons_pitch.bin.lock
      mecari_readings.bin
      ...
    google-tenji/
      models-20261227/
        ja_tenji_whitespace.bin
```

For legacy compressed releases, the uncompressed `mecari_<name>.bin` is made from the verified
`.bin.xz` the first time a model is loaded by name, and memory-mapped from then on. For the current
`models-20261226` release the published artifacts are already raw `.bin` files and are verified and
used directly. Named model loading checks the pinned SHA256. The cheap `is_cached`
probe checks size only. For offline use copy the verified raw files in their
original directory structure. Use `model_path=` for an explicit legacy file.
`PYMECARI_MMAP=0` turns mmap loading off. See
[API.md](API.md#model-loading) and [ARCHITECTURE.md](ARCHITECTURE.md#6-model-loading).

On Windows, keep the cache on a local filesystem when possible. The same lock and atomic
replacement rules are used by the Windows and POSIX implementations; do not copy a model while
its `.part` file is still present. Copy the completed `.bin` and its optional `.verified` marker,
then run one offline verification before starting a long job.

```python
import pymecari
print(pymecari.cache_dir())                 # the resolved cache directory (not created)
print(pymecari.model_path("prons_pitch"))   # where the model is (or would be) cached
```

To clear the cache, delete the directory. Models are downloaded again on next use.

## Offline and air-gapped use

Set `PYMECARI_OFFLINE=1` (or pass `offline=True` to `Analyzer` / `download_model`). Then provide
the model in one of two ways.

With the 0.6 CLI, [export and import selected models](API.md#model-cache-management)
to verify the files during transfer. For a direct copy, use the following steps.

**1. Copy a pre-populated cache.** On a machine with network access:

```bash
PYMECARI_CACHE_DIR=/path/to/cache python -c "import pymecari; pymecari.download_model('prons_pitch')"
# copy /path/to/cache to the target, then on the target:
export PYMECARI_CACHE_DIR=/path/to/cache PYMECARI_OFFLINE=1
```

You can also place the file downloaded from the release page at
the path returned by `pymecari.model_path(name)`. It is still verified against the pinned SHA256.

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

The table lists verified Mecari `models-20261226` and Google Tenji `models-20261227` (whitespace) assets.
The [model registry](../src/pymecari/models.py) contains the full digests.

| File | Size (bytes) | SHA256 |
|---|---:|---|
| `mecari_readings.bin` | 17,483,248 | `f27181e3…f879efae` |
| `mecari_readings_pitch.bin` | 30,226,832 | `ab6f1b6d…528da239` |
| `mecari_prons.bin` | 17,490,816 | `0333f30d…4dbc5091` |
| `mecari_prons_pitch.bin` | 30,247,472 | `63efecd5…ebcb309a` |
| `mecari_tenji.bin` | 14,978,208 | `51e8a456…0d575f74` |
| `mecari_pron_aligner.bin` | 556,696 | `f6a09e04…c42463918` |
| `mecari_foreign_to_kana.bin` | 1,885,512 | `1e84189d…c6d758a` |
| `ja_tenji_whitespace.bin` | 2,315,808 | `ad845095…0dbfabc4` |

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

### Explicit validation before inference

For an explicit preflight check, use the same bounded native validation as the
engine loader:

```python
from pymecari import validate_model

info = validate_model("prons_pitch", offline=True)
print(info["sha256"], info["native"]["pron_type"])
```

`validate_model` first checks the pinned size and SHA-256 for a registered
model, then validates XZ/FlatBuffer framing and the embedded feature indexes,
weights and lookup cache before releasing the native handle. A custom path is
accepted, but it has no expected digest unless its filename matches a registered
model. The returned `source`, `expected_sha256` and `trusted` fields make the
registry decision explicit. A successful validation is an integrity and
structural check, not an authenticity guarantee for attacker-controlled bytes.
Verify a trusted digest and use a separate process when the model source is
untrusted. `max_model_bytes` (512 MiB by default) bounds the Python-side read;
lower it for untrusted paths. A `Path` object is always treated as a path,
while a plain string such as `"prons_pitch"` is resolved as a model name.

## See also

- [README](../README.md)
- [API reference](API.md)
- [Architecture](ARCHITECTURE.md)
- [Benchmarks](BENCHMARKS.md)
- [Troubleshooting](TROUBLESHOOTING.md)
- [Third-party notices](../THIRD_PARTY_NOTICES.md)
