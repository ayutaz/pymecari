# Python mapping and dictionary review

Review scope: `src/pymecari/mapping.py` and `src/pymecari/_markup.py`, including
their unit tests. The review was performed against the v0.5 integration worktree
on 2026-12-24.

## Findings and decisions

- `map_analysis` keeps Python code-point offsets and UTF-8 byte offsets in
  separate `TextSpan` fields. It rejects non-integral offsets, overlapping
  source spans, out-of-range spans, and surface/span mismatches. Mora and
  phoneme records remain explicitly token-granular (`exact=false`); the module
  does not invent character-level alignment.
- Normalized spans may collapse to the same zero-width location when upstream
  normalization removes or merges text. Crossing or overlapping non-empty spans
  remain errors. Uncovered text is represented as whitespace, ignored text, or
  a pause according to its actual content and pronunciation marker.
- `UserDictionary.load` preserves the historical TSV behavior and adds CSV,
  UTF-8 BOM, strict quoting, duplicate policy, and contextual validation errors.
  Surface and pronunciation fields still reject line breaks because they cannot
  be represented safely in Mecari's one-line dictionary/markup contract.
- `save` writes UTF-8 with deterministic LF endings through a same-directory
  temporary file and atomic replacement. `copy`, `snapshot`, `updated`,
  `with_entry`, and `without` do not mutate the source dictionary.
- The mapping offset helper now uses `operator.index` with an explicit typing
  cast, and phoneme tuples are typed as variadic tuples. This fixes strict mypy
  errors without changing runtime acceptance of integer-like values.

## Verification

The following checks passed in the project Windows virtual environment:

```text
python -m pytest tests/unit/test_mapping.py tests/unit/test_dictionary_management.py tests/unit/test_markup_builder.py -q
49 passed
ruff check src/pymecari/mapping.py src/pymecari/_markup.py tests/unit/test_mapping.py tests/unit/test_dictionary_management.py
mypy src/pymecari/mapping.py src/pymecari/_markup.py
```

Native model-backed alignment remains outside this Python-only review. The
conservative token-level contract is therefore retained until a verified
aligner-backed implementation is available.
