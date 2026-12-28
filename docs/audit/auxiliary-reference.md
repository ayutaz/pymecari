# Auxiliary and numeric upstream reference evidence

This evidence was collected in the isolated WSL Tenji checkout. The reference
program calls the pinned Google Mecari C++ APIs directly; it does not load the
pymecari shared library. No upstream repository was modified or contacted.

## Fixed inputs

| Item | Value |
| --- | --- |
| Tenji checkout | `18dbfae69ce89557cf8c4c9a14490e8ce2849590` |
| Resolved Mecari dependency | `ff0b7ea4807b7977d67d478d5ace3a0b55405b19` |
| Reference toolchain | clang-22 / libc++22 / C++20 |
| wrapper native library SHA-256 | `f259f50ffe4a5250d4d0ea017b3bfaaae6f81e122c57addecf23dc27fd308db2` |
| foreign model SHA-256 | `1e84189d7b74b5e32adafb0ef6f60ec3cc80fa18324a8b7f3c72a2b59c6d758a` |
| pronunciation aligner SHA-256 | `f6a09e04b7f64de71424ea3ba7734a7b0a1ebd7dbe18495ff9d0befc42463918` |
| auxiliary reference binary SHA-256 | `d8fd6fd5f5348d561a2e907f2e11079b0767190f67a3fcad75dbd8e3f461e547` |
| analyzer reference binary SHA-256 | `4512fdd2c6a1d951f48fc4169e75b6e0e2dfa10614e473171d98da5dc21e42a2` |

## Numeric, date, time, money and counter positions

The independent Web Demo analyzer and `Analyzer("tenji")` were compared on all
73 records in `tests/data/test_sentences.tsv` with categories `number`, `date`,
`time`, `money`, and `counter`.

The comparison included normalized text, token surface and normalized surface,
pronunciation parts, and token byte positions:

* original `[byte_start, byte_end)`;
* normalized `[norm_byte_start, norm_byte_end)`.

Result: **73 cases, 0 mismatches**. The raw result is retained in the ignored
cache at `.cache/v050/remaining-work/numeric-counter-position.json`.

This verifies the numeric/counter position contract for the selected real model
vectors. It does not claim that Python `str` code-point offsets are interchangeable
with UTF-8 byte offsets; the wrapper's conversion of those fields remains a
separate contract tested by the Python suite.

## Standalone foreign-to-kana

The upstream `ForeignToKanaConverter` was compared with
`ForeignToKanaConverter` from pymecari on five inputs:

* `emperor  world<TAB>Python`;
* empty input;
* `日本語`;
* `123`;
* a zero-width-space and whitespace case (`a​ b`).

Result: **5 cases, 0 mismatches**. This includes the upstream null result for
tokens outside the model's coverage (`日本語`, `123`, and the first token in the
zero-width-space case), rather than treating null as an empty pronunciation.

## Pronunciation aligner

The upstream `GetPronAlignment`, `GetRobustPronAlignment`, and
`ToPron` functions were compared with the Python wrapper.

| operation | cases | mismatches |
| --- | ---: | ---: |
| normal alignment | 4 | 0 |
| robust alignment | 1 | 0 |
| `ToPron`, standard/Tenji modes | 4 | 0 |

Covered examples include `東京/とうきょう`, `武井/たけー`, the unaligned
`xyz/あいう` fallback, empty input, robust `千温の/ちはるの`, and
`武井`, `女王`, `東京` pronunciation conversion. Costs, pair boundaries, null
costs, and Tenji mode output all matched.

## Reproduction outline

The independent binaries were built in the isolated reference checkout with
`CC=clang-22`, `CXX=clang++-22`, `-stdlib=libc++`, and at most two Bazel jobs.
The reference process used the full ICU data directory required by the
upstream transliterator. Python used the existing WSL native library and local
models with `PYMECARI_OFFLINE=1`; no model download or external upload was
performed.

## Embedded converter cross-check

On Windows x64, CPython 3.12.13, the installed wheel from a091549 with the
RC1 DLL matched the standalone converter for all 24 combinations of the four
ordinary models and six inputs (the five cases above plus mixed-script input).
See `tests/integration/test_foreign_conversion.py`. This supplements the
independent five-case comparison. Tenji has no embedded foreign model.
