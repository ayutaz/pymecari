# v0.7.0 reading, numeric and Unicode follow-up

This note records the reading-side changes made on the `chore/upstream-v070`
worktree. The standard Mecari model and the default `profiles()` groups remain
unchanged.

## Implemented

- `profiles.profile(..., groups=["kana_numbers"])` creates a source-scoped
  correction for the particle `は` before a kana-written number. The following
  kana is retained as literal context, so the rule does not become a global
  `は` replacement. This is an opt-in response to the model-regression pattern
  reported in Google Mecari issue #3.
- Normalized context dictionaries keep BMP and supplementary ideographic
  variation selectors with their base character. A rule for an IVS-bearing
  ideograph now reports the complete original Python span and cannot silently
  split the selector from its base.
- Troubleshooting and API documentation describe the opt-in rule, unknown
  `*` output, and the requirement for a source-backed reading before using a
  `ReadingOverride` or `UserDictionary`.

## Verification

The focused unit suite passed with 45 tests on the Windows checkout using the
repository source tree and Python 3.12. The suite covers numeric profile
generation, source-scoped kana-number matching, normalized offsets, and an
ideographic variation selector in the original span. Ruff check, Ruff format
check, and `git diff --check` passed for the changed Python files.

The kana-number rule is not a precision claim for all phone numbers or all
Japanese numeric text. It is a reviewed, opt-in correction generated from the
caller-provided source text. Unknown or uncovered Mecari spans remain marked
unknown and are not guessed by this change.
