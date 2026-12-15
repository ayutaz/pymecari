"""Same output on every OS: compare with the golden files of tests/data/golden/.

The golden files hold the output on Linux/macOS, which matched the official CLI byte for
byte (the CLI only builds on Linux x86_64, so the other platforms are checked against
these files instead). A Windows-only misdecoding of dictionary entries (patches/0005)
went unnoticed because no test compared outputs across operating systems.

Compared per sentence of tests/data/test_sentences.tsv and per model:
``analyze_corpus(text, "mcorpus")`` (the CLI format) and a summary of ``analyze()``
(normalized text, token surfaces, pron parts with their accent fields).
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

import golden_outputs as golden

if TYPE_CHECKING:
    from pymecari import Analyzer

MAX_REPORTED = 15


def test_golden_files_match_sentences_tsv() -> None:
    """Every TSV sentence has a golden record with the same text, in the same order."""
    from pymecari import models

    sentences = golden.load_sentences()
    meta = golden.load_meta()
    assert meta["format_version"] == golden.FORMAT_VERSION, golden.REGENERATE_HINT
    assert meta["model_release"] == models.MODEL_RELEASE, (
        f"golden files are for {meta['model_release']}, pymecari uses "
        f"{models.MODEL_RELEASE}. {golden.REGENERATE_HINT}"
    )
    for name in meta["models"]:
        records = golden.load_records(name)
        got = [(r["id"], r["text"]) for r in records]
        if got != sentences:
            diff = sorted(set(got) ^ set(sentences))[:10]
            raise AssertionError(
                f"{golden.golden_path(name).name} is out of date with "
                f"{golden.SENTENCES_TSV.name} ({len(got)} vs {len(sentences)} sentences; "
                f"differing (id, text): {diff}). {golden.REGENERATE_HINT}"
            )


def test_same_output_as_golden(model_name: str, analyzer: Analyzer) -> None:
    from pymecari import models

    meta = golden.load_meta()
    assert model_name in meta["models"], f"no golden file for {model_name}"
    expected_sha = meta["models"][model_name]["sha256"]
    assert models.resolve_model(model_name).sha256 == expected_sha, (
        f"model {model_name} changed since the golden files were made. {golden.REGENERATE_HINT}"
    )

    records = golden.load_records(model_name)
    assert records, f"{golden.golden_path(model_name)} is empty"
    failures: list[str] = []
    for exp in records:
        act: dict[str, Any] = golden.make_record(analyzer, exp["id"], exp["text"])
        problems = golden.describe_record_diff(exp, act)
        if problems:
            failures.append(f"[{exp['id']}] {exp['text']!r}\n    " + "\n    ".join(problems))
    if failures:
        shown = "\n".join(failures[:MAX_REPORTED])
        more = len(failures) - MAX_REPORTED
        tail = f"\n... and {more} more sentence(s)" if more > 0 else ""
        raise AssertionError(
            f"{model_name}: {len(failures)} of {len(records)} sentences differ from "
            f"{golden.golden_path(model_name).name} (generated on "
            f"{meta['generated_on']['platform']}):\n{shown}{tail}\n{golden.REGENERATE_HINT}"
        )
