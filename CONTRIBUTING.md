# Contributing to pymecari

How to set up a development environment, run the checks CI runs, and the rules every
change must follow. pymecari is an **unofficial, community-maintained** Python binding for
[Google Mecari](https://github.com/google/mecari): it is **not** a Google product and is not
affiliated with the Mecari authors.

See the [development plan](docs/design/v0.6.0-plan.md) and [verification record](docs/audit/v060.md) for the scope of 0.6.

## Where to report what

| Problem | Where |
|---|---|
| Installation, wheels, the Python API, model download/cache, crashes in the binding | [pymecari issues](https://github.com/ayutaz/pymecari/issues) |
| A wrong reading / pronunciation / accent that the **official** Mecari CLI or [web demo](https://google.github.io/mecari/) also produces | Upstream: [google/mecari](https://github.com/google/mecari). pymecari runs the official core with small build / portability / speed patches ([patches/README.md](patches/README.md)) and checks the results against the CLI on Linux. |

If you are not sure, open a pymecari issue with the input text, the model name and
`pymecari.__version__`; we will help route it.

Upstream has its own rules: contributions to google/mecari require the
[Google Contributor License Agreement](https://cla.developers.google.com/about) and follow
[Google's Open Source Community Guidelines](https://opensource.google/conduct/) (see
`third_party/mecari/CONTRIBUTING.md`). Patches to upstream go to upstream; pymecari never
pushes to or opens pull requests against google/mecari on anyone's behalf.

## Development setup

```bash
git clone --recursive https://github.com/ayutaz/pymecari.git
cd pymecari
python scripts/build_native.py      # builds src/pymecari/_lib/<native library>
python -m pip install -e ".[dev]"   # editable install + pytest, ruff, mypy
```

Prerequisites (Bazelisk, Clang, per-OS notes) are in [docs/BUILDING.md](docs/BUILDING.md).
If you only change Python code, you can skip the native build: install with
`PYMECARI_SKIP_NATIVE_BUILD=1 python -m pip install -e ".[dev]"` and point
`PYMECARI_NATIVE_LIB` at an existing native library (unit tests need no library at all).

## Checks

The `lint-unit` job in `.github/workflows/ci.yml` uses these commands (CI pins the
tool versions in `scripts/ci/requirements-lint.txt` / `requirements-test.txt`):

```bash
ruff check .
ruff format --check .
mypy                                  # scope and strict mode come from pyproject.toml
python -m pytest tests/unit           # CI runs this without a native library
```

Ruff, mypy and pytest are configured in `pyproject.toml`.
[Which checks run?](docs/BUILDING.md#which-checks-run) lists the checks for each
kind of change. A PR that edits only existing unit test modules runs those
modules on Linux. Runtime changes also run Arrow-enabled tests on Windows and
macOS with Python 3.12. Ask a maintainer to apply `full-ci` if a develop PR needs
all six wheels. Merging to `develop` does not start another build.
Performance timing on shared runners is informational; enforcement is enabled only
when a controlled dedicated runner is configured (see [benchmarks](docs/BENCHMARKS.md)).

## Tests

```bash
python -m pytest tests/unit
python -m pytest tests/integration    # needs the native library and the models
python -m pytest tests/compatibility  # needs MECARI_CLI and MECARI_TEST_MODEL_DIR (Linux only)
```

- **Parquet / Arrow and zstd tests** (`tests/unit/test_cli_arrow.py`, marked `arrow` / `zstd`) need
  pyarrow and zstd support, which the `dev` extra installs (CI: `scripts/ci/requirements-unit.txt`).
  Where they are missing (pyarrow has no wheel for every interpreter, e.g. free-threaded 3.13t) these
  tests are deselected, not skipped; `PYMECARI_TEST_REQUIRE_ARROW=1` (set in CI) makes that an error.
- **Integration tests** are marked `native` and `model` automatically (`tests/conftest.py`).
  They are skipped when the native library cannot be loaded, or when a model is not in the
  cache (`PYMECARI_CACHE_DIR`). Tests never download models unless you set
  `PYMECARI_TEST_ALLOW_DOWNLOAD=1`.
- **Compatibility tests** compare pymecari with the official `mecari_analyze_main` CLI for
  four reading/pronunciation models and the `tenji` model
  with pitch metrics disabled; its full Japanese-to-braille conversion is checked
  against separate Google Tenji reference vectors in a manual `compatibility.yml` run
  with `tenji-reference=true`. Local CLI tests are skipped unless both
  `MECARI_CLI` (built by `python scripts/build_native.py --with-cli`, Linux only, at
  `build/bin/mecari_analyze_main`) and `MECARI_TEST_MODEL_DIR` (a directory containing
  the current raw `mecari_<name>.bin` or legacy `.bin.xz` models) are set.
- Markers (`pyproject.toml`, run with `--strict-markers`): `native`, `model`, `network`,
  `slow`. Deselect slow tests with `-m "not slow"`.
- Native C++ tests (gtest): `python scripts/build_native.py --test`.

For public API changes update the [contract](docs/design/python_api_contract.md),
[API guide](docs/API.md), generated reference pages and both READMEs.
When features or measurements change, update the English guide and its
`.ja.md` counterpart in the same PR. Keep Japanese examples intact. Link to
original records when summarizing them. Check both language links, search
and mobile layouts before publishing. Changes to site files deploy from
`main` after the strict build succeeds.

Run `python -m mkdocs build --strict` with `scripts/ci/requirements-docs.txt` installed. For changes to
`train`, check the separate [training kit](docs/TRAINING.md) and
[offline reproduction procedure](docs/RELEASING.md). Keep evaluation sentences separate
from tuning examples. Review `quality.json` for both Linux architectures and
`profile-timing.json` for timing context. For workflow changes, check
[AGENTS.md](AGENTS.md) and the development, upstream and release guides under
`.claude/skills/`. README-only and skill-only edits do not trigger the Docs workflow.

For shared C++ changes, [build a reference CLI before applying the change](docs/BUILDING.md#independent-cli-comparison).
Record both revisions, model versions and any skipped comparisons.

## Pull requests

Open work PRs against `develop`. Use a merge commit to preserve the reviewed commits.
Only maintainers promoting a verified snapshot open a short-lived `release/*` PR
against `main`. It is squash-merged and then synced back into `develop` by a
merge commit. See [Release branches](docs/RELEASING.md#release-branches).

## Code style

- Python: `ruff` (lint and format, line length 100) and `mypy --strict`, as above.
- C/C++ in `native/`: follow upstream style (Google C++ style, C++20, no exceptions).
  There is no `.clang-format` in this repository.
- Public Python API: typed, documented, and listed in [docs/API.md](docs/API.md).

## Project rules

These come from [AGENTS.md](AGENTS.md) and apply to every change.

**Unofficial project**

- Do not describe pymecari in a way that suggests it is an official Google project. Say
  "unofficial" / "community", and keep the upstream attribution (Copyright Google LLC,
  Apache-2.0).

**Do not commit**

- Model files (`*.bin`, `*.bin.xz`) or anything under `.cache/`. Models are downloaded at
  run time from the official release.
- Build artifacts: `src/pymecari/_lib/*`, `build/`, `dist/`, `wheelhouse/`.
- Changes to the `third_party/mecari` submodule pointer, unless the pull request is
  specifically about updating the upstream pin (together with the compatibility test results).
- Never force-push or rewrite history.

**Documentation**

- Claim only what has been verified. Use the legend ✅ Verified / 🚧 Being verified /
  ❌ Not supported, and put `<!-- TODO(verify): ... -->` next to anything not yet checked.
- Numbers (speed, memory, size, accuracy) must come from actual measurements, with the
  environment (OS, CPU, Python version) stated. Benchmarks go to
  [docs/BENCHMARKS.md](docs/BENCHMARKS.md).
- Keep `README.md` and `README_ja.md` in sync.

**Behavior**

- No network access at import time; models are fetched only on first inference or by
  `pymecari.download_model()`.
- Mecari is not a part-of-speech tagger: do not add features that output part of speech or
  base forms.
- Keep `start`/`end` (Python `str` offsets) and `byte_start`/`byte_end` (UTF-8 offsets)
  apart, and `accent_type` `0` (flat) apart from `None` (no accent information).

## Changing the contracts

Two files are contracts shared by everyone working on the project:

- `native/include/pymecari/mecari_capi.h` — the C ABI and the JSON schema.
- `docs/design/python_api_contract.md` — the internal Python module contract.

1. Discuss the change in an issue first.
2. Update the contract file **in the same change** as the code.
3. Any incompatible change to the C header **or** to the JSON schema bumps
   `MECARI_CAPI_ABI_VERSION`, and the Python binding's expected ABI version is updated in the
   same change.
4. Add a `CHANGELOG.md` entry.

## License

pymecari is licensed under the [Apache License 2.0](LICENSE). By submitting a contribution
you agree that it is licensed under the same license (Apache-2.0, section 5).
This repository currently enforces neither a DCO sign-off nor a separate CLA.

Third-party components and their licenses are listed in
[THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
