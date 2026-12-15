# Contributing to pymecari

Thank you for your interest in pymecari.

pymecari is an **unofficial, community-maintained** Python binding for
[Google Mecari](https://github.com/google/mecari). It is **not** a Google
product and is not affiliated with the Mecari authors. Please keep that in mind
when filing issues and writing documentation.

## Where to report what

| Problem | Where |
|---|---|
| Installation, wheels, the Python API, model download/cache, crashes in the binding | [pymecari issues](https://github.com/ayutaz/pymecari/issues) |
| A wrong reading / pronunciation / accent that the **official** Mecari CLI or [web demo](https://google.github.io/mecari/) also produces | Upstream: [google/mecari](https://github.com/google/mecari). pymecari runs the official core unmodified, so it cannot fix model output. |

If you are not sure, open a pymecari issue with the input text, the model name
and `pymecari.__version__`; we will help route it.

Note that upstream Mecari has its own contribution rules: contributions to
google/mecari require signing the
[Google Contributor License Agreement](https://cla.developers.google.com/about)
and follow [Google's Open Source Community Guidelines](https://opensource.google/conduct/)
(see `third_party/mecari/CONTRIBUTING.md`). Those rules apply to upstream only.
Patches to upstream should go to upstream; pymecari never pushes to or opens
pull requests against google/mecari on anyone's behalf.

## Development setup

```bash
git clone --recursive https://github.com/ayutaz/pymecari.git
cd pymecari
python scripts/build_native.py      # builds src/pymecari/_lib/<native library>
python -m pip install -e .          # editable install
```

<!-- TODO(verify): pyproject.toml is not written yet; confirm the editable install command and the dev extras (e.g. `pip install -e ".[dev]"`). -->

Full prerequisites (Bazelisk, Clang, per-OS notes) are in
[docs/BUILDING.md](docs/BUILDING.md). If you only change Python code, you can
point `PYMECARI_NATIVE_LIB` at an existing native library instead of building
one.

## Tests

```bash
python -m pytest tests/unit
python -m pytest tests/integration
python -m pytest tests/compatibility   # needs `scripts/build_native.py --with-cli` and models
```

<!-- TODO(verify): confirm test commands, pytest markers, and how network/model-dependent tests are skipped. -->

- Tests must not download models unless they are explicitly marked as needing
  the network. <!-- TODO(verify): marker name. -->
- Compatibility tests compare pymecari against the official
  `mecari_analyze_main` CLI byte for byte (`mecari_engine_analyze_corpus`).

## Code style

- Python: formatted and linted with `ruff`, type-checked with `mypy`.
  <!-- TODO(verify): ruff/mypy configuration location and the exact commands (e.g. `ruff check . && ruff format --check . && mypy src`). -->
- C/C++ in `native/`: follow upstream style (Google C++ style, C++20,
  no exceptions). <!-- TODO(verify): clang-format config, if any. -->
- Public Python API: typed, documented, and listed in
  [docs/API.md](docs/API.md).

## Changing the contracts

Two files are contracts shared by everyone working on the project:

- `native/include/pymecari/mecari_capi.h` — the C ABI and the JSON schema.
- `docs/design/python_api_contract.md` — the internal Python module contract.

Rules:

1. Discuss the change in an issue first.
2. Update the contract file **in the same change** as the code.
3. Any incompatible change to the C header **or** to the JSON schema bumps
   `MECARI_CAPI_ABI_VERSION`, and the Python binding's expected ABI version is
   updated in the same change.
4. Add a `CHANGELOG.md` entry.

## Documentation rules

- Do not claim something works until it has been verified. Use the legend
  ✅ Verified / 🚧 Being verified / ❌ Not supported, and put
  `<!-- TODO(verify): ... -->` next to anything not yet checked.
- Numbers (speed, memory, accuracy, sizes) must come from actual measurements,
  with the environment stated. Benchmarks go to
  [docs/BENCHMARKS.md](docs/BENCHMARKS.md).
- Do not describe pymecari in a way that suggests it is an official Google
  project.
- Keep `README.md` and `README_ja.md` in sync.

## Things not to commit

- Model files (`*.bin`, `*.bin.xz`) or anything under `.cache/`. Models are
  downloaded at run time from the official release.
- Built native libraries (`src/pymecari/_lib/*`), `build/`, `dist/`,
  `wheelhouse/`.
- Changes to the `third_party/mecari` submodule pointer, unless the pull
  request is specifically about updating the upstream pin.

## License

pymecari is licensed under the [Apache License 2.0](LICENSE). By submitting a
contribution you agree that it is licensed under the same license (Apache-2.0,
section 5).
<!-- TODO(verify): decide whether a DCO sign-off (`git commit -s`) or a CLA is required; currently neither is enforced. -->

Third-party components and their licenses are listed in
[THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
