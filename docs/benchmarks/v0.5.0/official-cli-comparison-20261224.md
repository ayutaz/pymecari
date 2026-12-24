# Official Mecari CLI comparison (2026-12-24)

This is a compatibility run between the v0.5 integration worktree's native
library and the official `mecari_analyze_main` binary built from the same
patched Mecari workspace. It is not an independent, unmodified-upstream
comparison.

The run used 411 comparison units (388 non-skipped sentences), 14 intentionally
skipped CLI-incompatible units, Mecari `e6e47b6bf48fe26dff37d8eb224374674626a676`,
clang 18.1.3, CPython 3.12.16, and WSL2 Linux x86_64. Models were the verified
raw `models-20261223` assets. The native and CLI paths were each invoked with
two worker threads.

| Model | mcorpus | LTSV | structure | all | Notes |
| --- | ---: | ---: | ---: | ---: | --- |
| readings | 411/411 | 411/411 | 411/411 | 411/411 | tokenization_exact informational 409/411 |
| readings_pitch | 411/411 | 411/411 | 411/411 | 411/411 | tokenization_exact informational 409/411 |
| prons | 411/411 | 411/411 | 411/411 | 411/411 | pitch metrics intentionally disabled |
| prons_pitch | 411/411 | 411/411 | 411/411 | 411/411 | tokenization_exact informational 409/411 |
| tenji | 411/411 | 411/411 | — | 411/411 | JSON structural comparison not applicable; braille normalization differs |

For `prons` and `tenji`, the CLI was run with
`--predict_accents=false --output_format={mcorpus,ltsv}` because those models do
not provide pitch accents. For the other models, the default pitch setting was
used. Every model had exact byte agreement for both CLI output formats.

The initial run reported 27 normalized-text and five token/pronunciation
differences for Tenji because the evaluator compared two different upstream
normalization modes. The Python JSON/web-demo path intentionally uses
`NormalizeTextOptions{for_braille=true}`, while the official CLI corpus/LTSV
path has no equivalent flag. The evaluator now records those JSON structural
metrics as not applicable for Tenji. Its mcorpus and LTSV output match the CLI
for all 411 units, and the self-consistency check also matches 411/411.

A separate independent C++ reference now covers the equivalent braille-specific
JSON path: all **411 cases matched** for normalized text, token surfaces and
pronunciation parts. It uses Tenji `18dbfae69ce89557cf8c4c9a14490e8ce2849590`
and its resolved Mecari `ff0b7ea4807b7977d67d478d5ace3a0b55405b19`; the wrapper
uses Mecari `e6e47b6bf48fe26dff37d8eb224374674626a676`. See the
[reference method](../../audit/reference-testing.md) and
[per-case hashes](../../audit/tenji-reference-results.json). This separate
result does not make the two CLI normalization modes equivalent.

Raw machine-readable reports are retained in the isolated WSL evidence
directory during RC work:

```text
/root/work/pymecari-v050/.cache/v050/compat/{readings,readings_pitch,prons,prons_pitch,tenji}.{json,md}
```

Reproduction from the source checkout (with the isolated WSL native build and
model cache prepared):

```bash
PYTHONPATH=$PWD/src \
PYMECARI_NATIVE_LIB=/root/work/pymecari-v050/src/pymecari/_lib/libmecari_capi.so \
PYMECARI_CACHE_DIR=/root/work/pymecari-v050/.cache/v050/runtime-cache \
/root/work/pymecari-v050/.venv/bin/python scripts/compare_with_cli.py \
  --cli /root/work/pymecari-v050/build/bin/mecari_analyze_main \
  --model /root/work/pymecari-v050/.cache/v050/models-20261223/mecari_prons_pitch.bin \
  --input tests/data/test_sentences.tsv --threads 2
```

## Golden output update

After the four model comparisons above, the 391-sentence golden files for
`readings`, `readings_pitch`, `prons`, and `prons_pitch` were regenerated from
the verified v0.5 native build and `models-20261223`. The official CLI byte
comparison covered the same model outputs before regeneration. The selected
integration checks for inputs, goldens, constrained markup, mmap/XZ handling,
and error paths then passed **507 tests** on the same WSL2 Linux build.

The previous golden files remain in Git history at the v0.4 baseline commit;
they were not overwritten in place without a model-SHA change. Tenji has no
golden file in this four-model set and remains covered by its separate official
vector and CLI evidence.
