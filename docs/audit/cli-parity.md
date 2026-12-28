# CLI parity and four-way comparison (v0.5.0 RC1)

This record covers the independent Linux x86_64 check run on 2026-12-25. It
does not replace the full compatibility workflow; its purpose is to exercise
the input-format, normalization, and empty-pronunciation edges independently
of the normal golden test.

## Fixed inputs and artifacts

- RC1 source checkout: `863d9858c3ccffdc6c0693d677fea6669ae0e049`
- RC1 native/CLI upstream: `e6e47b6bf48fe26dff37d8eb224374674626a676`
- Old distribution: the Linux x86_64 `pymecari-0.4.0` wheel from
  `.cache/release-v040-verified/`
- Old Mecari models: `models-20261217`, copied to a private WSL cache
- New Mecari models: `models-20261223`, copied to the RC1 private checkout
- Runtime: WSL2 Linux x86_64, CPython 3.12.16, clang 18.1.3; all runs used
  `PYMECARI_OFFLINE=1` and separate cache directories.

Models are downloaded separately. The 0.4.0 registry includes `tenji`, but the
old-wheel comparison below exercised only the four ordinary models. It does
not establish old-wheel Tenji parity.

## Four-way result

The probe analyzed four fixed strings (`東京の23区`, `ＡＢＣ①`, a markup-like
plain string, and the empty string) for each model. Model metadata paths and
release labels were removed before comparing result JSON.

| comparison | readings | readings_pitch | prons | prons_pitch |
|---|---:|---:|---:|---:|
| 0.4.0 wheel + old model vs RC1 + old model | 0 differences | 0 | 0 | 0 |
| RC1 + old model vs RC1 + new model | 1 model-output difference | 1 | 0 | 0 |
| 0.4.0 wheel + old model vs RC1 + new model | 1 model-output difference | 1 | 0 | 0 |

The sole difference is for the intentionally markup-like string passed through
the plain-text path. The new readings models omit the literal opening-bracket
pronunciation that the old model produced. The same RC1 + new-model result was
matched byte-for-byte by the independent official CLI, so this is a model /
upstream behavior change, not a Python-wrapper mismatch. Valid plain and corpus
inputs were covered by the full compatibility workflow and had no unexplained
differences.

An independent old upstream CLI binary was not present in the retained 0.4.0
artifacts. Therefore “old official CLI + old model” is explicitly **not
verified**. The available RC1 official CLI was run with both old and new model
files; this verifies the wrapper against the current upstream implementation,
but is not evidence about an unrecovered old CLI binary.

## Edge cases

The following were run through both `Analyzer.analyze_options` and the RC1
official `mecari_analyze_main` where the latter supports the option:

| case | Python API | official CLI | result |
|---|---|---|---|
| `ＡＢＣ①`, normalization on | `output_format=mcorpus` | `--normalize_input=true` | exact: `ABC{えー びー しー}1{わん}` |
| `ＡＢＣ①`, normalization off | `output_format=mcorpus`, `normalize_input=False` | `--normalize_input=false` | exact: `ＡＢＣ{えー びー しー}①{いち}` |
| `㈱{∅ かぶ sil-s}テスト{てすと}` | corpus + markup constraints, mcorpus | corpus + markup constraints, mcorpus | exact: `\(株\){ かぶ sil-s}テスト{てすと}` |
| same empty-pron input | corpus + markup constraints, LTSV | same, LTSV | exact; `pron:∅ かぶ sil-s` is retained |
| `input_format=detect` without a filename | rejected with `ValueError` | not applicable | intentional: Python API is one-line/in-memory |
| `.txt` with `input_format=detect` | path detector is outside this API | detected as plain | verified |
| `.mcorpus` with `input_format=detect` | path detector is outside this API | detected as corpus | verified |

`detect` remains a file/path feature of the official CLI and `pymecari corpus` command;
the in-memory `Analyzer.analyze_options` API rejects it rather than guessing a
format. This is the documented contract in
`docs/design/python_api_contract.md` and `docs/audit/corpus-api.md`.

## Reproduction

The private WSL probes and raw JSON/text outputs are under the ignored
`.cache/v050/remaining-work/` and `.cache/v050/` directories. The full official
model parity run is in `.cache/v050/rc1-compat/`; it reported status 0 for all
five models, with 388/388 comparable sentences fully matching in the normal
comparison and zero differing lines in the markup comparison for the four
models that support pitch markup.

The tracked integration coverage is in
`tests/integration/test_analyze_options.py`; the unit contract test also
asserts that pathless `detect` is rejected.

## Status

- Current RC1 official-CLI parity: **verified for the tested five-model scope**.
- 0.4.0 wrapper compatibility with old models: **verified for four models**.
- Old official CLI comparison: **unverified**, because the binary/source was
  not retained in the available artifacts.
- No release or external upload was performed by this check.

## LTSV input regression matrix

WSL2 Ubuntu x86_64, Clang 18, CPython 3.12.16, Mecari `e6e47b6`,
`models-20261223`, ABI 1.9. The independent CLI executable had SHA-256
`ab595b8c067cd0475d36dd87b52eb438a706d22bcbefabcf2ad1ea4d5fed54e9`.
The local static-C++ library had SHA-256
`16b4c0eabe5c74c77f39f3c58c7848f2397028d73991f0186ec22c4ef0bdb31f`.

With `MECARI_CLI`, `MECARI_TEST_MODEL_DIR` and the native library configured,
run `python -m pytest tests/compatibility/test_cli_compat.py -k ltsv_input`.
The official CLI first produced LTSV from 411 plain input units for each
of the five models. Each file contained 405 nonempty sentence blocks.
Empty separators carry no tokens and do not become synthetic sentences.
Both readers processed the entire file. All 40 output files were byte-identical
across five models, two output formats and four combinations of constraints,
normalization and ignoring accent markup (off/on/off, on/on/off, on/off/off,
on/off/on). Accent prediction was off for Tenji. This measures implementation
agreement, not prediction accuracy.

The initial Tenji comparison exposed a normalization difference for `½`.
The CLI-compatible serializers now use ordinary normalization like upstream
`ProcessLine`. Normal Tenji JSON analysis still uses braille normalization.
`ProcessLineWithMarkupConstraints` normalizes before stripping accents even
when explicit normalization is off. Both behaviors are covered by the matrix.

## Independent old and new CLI matrix at `da69a3b`

The old binary missing at RC1 was rebuilt from a separate checkout of
`00416d6d72baf77b68d848cb88bb68dd93cab6fe`. The new CLI used
`e6e47b6bf48fe26dff37d8eb224374674626a676`. On WSL2 Linux x86-64,
Ryzen 9 5900X and CPython 3.15.3, the released 0.4.0 wheel and the
[development wheel](https://github.com/ayutaz/pymecari/actions/runs/51749332930)
ran from separate environments. Both loaded the four ordinary raw analyzer
models from both `models-20261217` and `models-20261223`.

For each combination the wrapper was compared to the corresponding upstream
CLI on 411 plain input units from `tests/data/test_sentences.tsv`. Both
mcorpus and LTSV were byte-identical for all 32 comparisons (13,152 unit
comparisons). The parser uses literal LF boundaries, preserving Unicode line
separators inside fields. [Input, model, executable and output digests](cli-pair-da69a3b.json).

| Model | Changed units when switching model only | Changed mcorpus units when switching code only | Changed LTSV units when switching code only |
|---|---:|---:|---:|
| readings | 19 | 7 | 0 |
| readings_pitch | 104 | 7 | 0 |
| prons | 24 | 7 | 0 |
| prons_pitch | 102 | 7 | 0 |

The model-only counts held under both code versions and both formats.
Code-only differences were confined to the same seven mcorpus lines under
both model releases, consistent with the changed explicit-span logic in
`mecari/japanese_mcorpus_format.cc`. LTSV token output was unchanged.
These counts measure output changes. They cannot establish an accuracy gain.
The old cache had no Tenji model. The five-model candidate CLI gate remains
separate.

Run the following with the candidate wheel installed. Use two local CLI
builds with runfiles and independent raw model directories. The report
contains unit IDs for each difference.

```console
python scripts/compare_cli_revisions.py --old-python "$PY040" \
  --old-cli "$CLI040" --new-cli "$CLI050" \
  --old-models "$MODELS040" --new-models "$MODELS050" --output matrix.json
```
