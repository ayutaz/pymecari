# Models

pymecari uses the pre-trained models published by the upstream
[Google Mecari](https://github.com/google/mecari) project. The models are **not** bundled
in the pymecari wheel; they are downloaded on first use (or explicitly with
`pymecari.download_model()`) and kept in a local cache.

- Upstream release: [`models-20261212`](https://github.com/google/mecari/releases/tag/models-20261212)
- Official checksums: [`SHA256SUMS.txt`](https://github.com/google/mecari/releases/download/models-20261212/SHA256SUMS.txt)
- License of the models: Apache License 2.0. From the upstream README: *"The training data
  for these models is not open-source but the trained models are available under the
  Apache 2 license."* All models target Tokyo Standard Japanese (標準語).

Status legend: ✅ Verified / 🚧 Being verified / ❌ Not supported

## Supported models

| Key (`model=`) | File | Upstream C++ analyzer class | `pron_type` | `has_pitch_accent` | Use | Status |
|---|---|---|---|---|---|---|
| `readings` | `mecari_readings.bin.xz` | `JapaneseAnalyzerLinearPronOnly<JapaneseLatticeMecariPronOnly>` | `readings` | `False` | Orthographic readings (furigana) | 🚧 |
| `readings_pitch` | `mecari_readings_pitch.bin.xz` | `JapaneseAnalyzerLinear<JapaneseLatticeMecari>` | `readings` | `True` | Readings + accent phrase boundaries and accent nuclei | 🚧 |
| `prons` | `mecari_prons.bin.xz` | `JapaneseAnalyzerLinearPronOnly<JapaneseLatticeMecariPronOnly>` | `prons` | `False` | Pronunciation (for TTS) | 🚧 |
| `prons_pitch` (default) | `mecari_prons_pitch.bin.xz` | `JapaneseAnalyzerLinear<JapaneseLatticeMecari>` | `prons` | `True` | Pronunciation + accent phrase boundaries and accent nuclei (for TTS) | 🚧 |
| `tenji` | `mecari_tenji.bin.xz` | `JapaneseAnalyzerLinearPronOnly<JapaneseLatticeMecariPronOnly>` | `tenji` | `False` | Braille-compatible readings | ❌ Not supported / experimental |

<!-- TODO(verify): confirm that all four supported models load and analyze correctly on every platform, then switch 🚧 to ✅ -->

The `model=` argument also accepts the upstream base name or file name as aliases, e.g.
`"mecari_prons_pitch"` and `"mecari_prons_pitch.bin.xz"` both mean `"prons_pitch"`.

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
  spoken) and are the ones intended for TTS.
- Models with `pitch` in the name additionally predict accent phrase boundaries and the
  accent nucleus (down-step position) of each phrase. Without `pitch`, `PronPart.accent_type`
  is `None` and `AnalysisResult.accent_phrases` is empty.

All four models return **hiragana** in pymecari, as the upstream README states (for example
`pronunciation("今日はいい天気です。")` → `きょーわいーてんきです`). Use `g2p(text, kana=True)`
for katakana moras.

### `tenji` (not supported)

`mecari_tenji.bin.xz` produces Braille-compatible readings for the
[Tenji](https://github.com/google/tenji) project. It is outside pymecari's supported scope:
the `"tenji"` key is optional in `pymecari.models.MODELS` and may be absent or behave
differently. Note also that, per the upstream README, the foreign-script-to-kana model is
embedded in all Mecari models **except** `mecari_tenji.bin`, so Latin-script input is
handled differently by this model.

### Auxiliary models (not used)

The upstream release also contains `mecari_pron_aligner.bin` and
`mecari_foreign_to_kana.bin`. pymecari does not download or use them.

## Sizes

Compressed sizes are taken from the GitHub release assets of `models-20261212`.

| File | Compressed size (bytes) | Decompressed size | Load time | Resident memory |
|---|---:|---|---|---|
| `mecari_readings.bin.xz` | 14,992,092 | 🚧 | 🚧 | 🚧 |
| `mecari_readings_pitch.bin.xz` | 25,918,132 | 🚧 | 🚧 | 🚧 |
| `mecari_prons.bin.xz` | 15,010,172 | 🚧 | 🚧 | 🚧 |
| `mecari_prons_pitch.bin.xz` | 25,876,900 | 🚧 | 🚧 | 🚧 |
| `mecari_tenji.bin.xz` | 12,631,480 | — | — | — |

<!-- TODO(verify): measure decompressed size, load time and RSS per model (see docs/BENCHMARKS.md) and fill in the table -->

## Integrity (SHA256)

pymecari pins the expected SHA256 of every model in `ModelSpec.sha256`
(`pymecari.models.MODELS`) and verifies every downloaded or cached file against it.
A mismatch raises `ModelIntegrityError`.

The hashes are intentionally not copied into this document. The authoritative list is the
official
[`SHA256SUMS.txt`](https://github.com/google/mecari/releases/download/models-20261212/SHA256SUMS.txt).
To check a file manually:

```bash
curl -LO https://github.com/google/mecari/releases/download/models-20261212/SHA256SUMS.txt
sha256sum --ignore-missing -c SHA256SUMS.txt      # Linux
shasum -a 256 --ignore-missing -c SHA256SUMS.txt  # macOS
```

## Cache

Cache directory, in order of precedence:

1. `PYMECARI_CACHE_DIR`
2. `$XDG_CACHE_HOME/pymecari`
3. `~/.cache/pymecari`

On Windows the default is `%LOCALAPPDATA%\pymecari\Cache`.
<!-- TODO(verify): confirm whether PYMECARI_CACHE_DIR / XDG_CACHE_HOME are honored on Windows before the %LOCALAPPDATA% default -->

Layout:

```
<cache>/
  models/
    models-20261212/
      mecari_prons_pitch.bin.xz
      mecari_readings.bin.xz
      ...
```

```python
import pymecari
print(pymecari.cache_dir())                 # the resolved cache directory
print(pymecari.model_path("prons_pitch"))   # where the model is (or would be) cached
```

To clear the cache, delete the directory. Models are downloaded again on next use.

## Offline and air-gapped use

- `PYMECARI_OFFLINE=1` disables all downloads. If a model is not in the cache,
  `ModelNotFoundError` is raised.
- Importing `pymecari` never touches the network. Downloads happen only on first analysis
  with a model or when you call `pymecari.download_model()`.

To prepare an offline machine, either:

1. Pre-populate the cache on a machine with network access and copy it:

   ```bash
   PYMECARI_CACHE_DIR=/path/to/cache python -c "import pymecari; pymecari.download_model('prons_pitch')"
   # copy /path/to/cache to the target, then on the target:
   export PYMECARI_CACHE_DIR=/path/to/cache PYMECARI_OFFLINE=1
   ```

   Or place the file downloaded from the release page at
   `<cache>/models/models-20261212/<file>` yourself. It is still verified against the
   pinned SHA256.

2. Point an `Analyzer` at a model file directly:

   ```python
   from pymecari import Analyzer
   with Analyzer("prons_pitch", model_path="/opt/models/mecari_prons_pitch.bin.xz") as a:
       result = a.analyze("今日は良い天気です。")
   ```

   Both `.bin.xz` and raw `.bin` (FlatBuffer) files are accepted by the native layer.
   A file given with `model_path` is **not** SHA256-checked and nothing is downloaded. The
   `model` argument is ignored: `model_info.name` comes from the file name, and
   `pron_type` / `has_pitch_accent` come from the model itself.

## Download and loading safety

- Downloads use HTTPS from `github.com/google/mecari/releases`.
- Every file is verified against the pinned SHA256 before use.
- A download is written to a temporary file, checked (size and SHA256), and moved into place
  with `os.replace`. An inter-process file lock (`<file>.lock`) prevents concurrent processes
  from downloading the same model twice. A `<file>.verified` marker (size + mtime) lets later
  runs skip re-hashing; a corrupted cached file is deleted and downloaded again.
- `PYMECARI_MODEL_BASE_URL` switches the download source to a mirror (`http`, `https` or
  `file` URLs); the pinned SHA256 is still verified.
- No network access at import time.
- The native loader bounds XZ decompression (default 512 MiB output, configurable with
  `max_decompressed_bytes`; decoder memory limit fixed at 256 MiB) and verifies the
  FlatBuffer with `flatbuffers::Verifier` before use. Corrupted or unsupported models are
  rejected with `ModelLoadError` instead of crashing (e.g. a non-model file gives
  `ModelLoadError` with `status == 3`, `INVALID_ARGUMENT`).
- Model bytes are loaded into memory and verified; upstream's
  `japanese_analyzer_file_loader.h` (documented upstream as not recommended for production)
  is not used. See [ARCHITECTURE.md](ARCHITECTURE.md).

## See also

- [README](../README.md)
- [API reference](API.md)
- [Architecture](ARCHITECTURE.md)
- [Benchmarks](BENCHMARKS.md)
- [Troubleshooting](TROUBLESHOOTING.md)
- [Third-party notices](../THIRD_PARTY_NOTICES.md)
