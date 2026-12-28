"""Compatibility with the official ``mecari_analyze_main`` CLI.

Runs ``scripts/compare_with_cli.py`` for the five official models when both
environment variables are set, and is skipped otherwise:

* ``MECARI_CLI``: path to ``mecari_analyze_main`` (``python scripts/build_native.py --with-cli``
  puts it at ``build/bin/mecari_analyze_main``).
* ``MECARI_TEST_MODEL_DIR``: directory containing ``mecari_<name>.bin`` or
  the legacy ``mecari_<name>.bin.xz``.

Optional: ``PYMECARI_NATIVE_LIB`` (native library override),
``MECARI_COMPAT_REPORT_DIR`` (write Markdown/JSON reports there).

The comparison script lives in the source checkout (``scripts/``); when the
tests are run without it (e.g. next to an installed wheel) everything here is
skipped.
"""

from __future__ import annotations

import importlib.util
import json
import os
import subprocess
import sys
from pathlib import Path
from types import ModuleType

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
SCRIPT = REPO_ROOT / "scripts" / "compare_with_cli.py"
DATA = REPO_ROOT / "tests" / "data" / "test_sentences.tsv"
MODELS = ("readings", "readings_pitch", "prons", "prons_pitch", "tenji")
REQUIRED_CATEGORIES = {
    "normal", "context_reading", "place_name", "person_name", "proper_noun", "number", "date",
    "time", "money", "counter", "english", "alnum_mixed", "emoji", "fullwidth_halfwidth",
    "special_unicode", "whitespace", "newline", "long", "unknown_word", "multi_part",
    "offset_change", "empty",
}  # fmt: skip


@pytest.fixture(scope="module")
def compare() -> ModuleType:
    if not SCRIPT.is_file():
        pytest.skip(f"{SCRIPT} not found (not a source checkout)")
    spec = importlib.util.spec_from_file_location("compare_with_cli", SCRIPT)
    assert spec is not None
    assert spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules.setdefault("compare_with_cli", mod)
    spec.loader.exec_module(mod)
    return mod


def test_sentences_tsv_is_valid(compare: ModuleType) -> None:
    """The data file parses and covers every required category (no CLI needed)."""
    sentences = compare.load_sentences(DATA)
    assert len(sentences) >= 300
    cats = {s.category for s in sentences}
    assert cats >= REQUIRED_CATEGORIES, REQUIRED_CATEGORIES - cats
    assert any(s.text == "" for s in sentences)
    assert any("\n" in s.text for s in sentences)
    assert max(len(s.text) for s in sentences) >= 1000


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("a\\nb", "a\nb"),
        ("\\\\n", "\\n"),
        ("\\t\\r", "\t\r"),
        ("x\\u{200B}y", "x\u200by"),
        ("\\u{1F468}", "\U0001f468"),
        ("", ""),
    ],
)
def test_unescape(compare: ModuleType, raw: str, expected: str) -> None:
    assert compare.unescape_text(raw) == expected
    assert compare.unescape_text(compare.escape_text(expected)) == expected


@pytest.mark.parametrize("raw", ["\\x", "a\\", "\\u{110000}", "\\u{D800}"])
def test_unescape_rejects(compare: ModuleType, raw: str) -> None:
    with pytest.raises(ValueError, match=r"escape|backslash"):
        compare.unescape_text(raw)


def test_split_outputs(compare: ModuleType) -> None:
    assert compare.split_mcorpus("a\n\nb\n") == ["a\n", "\n", "b\n"]
    assert compare.split_ltsv("surface:a\nsurface:b\n\n\nsurface:c\n\n") == [
        "surface:a\nsurface:b\n\n",
        "\n",
        "surface:c\n\n",
    ]


def test_parse_cli_part(compare: ModuleType) -> None:
    split = list  # one mora per character is enough for these inputs
    p = compare.parse_cli_part("^カ!キ", split)
    assert (p.pron, p.has_accent, p.phrase_start, p.accent_type) == ("カキ", True, True, 1)
    p = compare.parse_cli_part(">カキ", split)
    assert (p.pron, p.has_accent, p.phrase_start, p.accent_type) == ("カキ", True, False, 0)
    p = compare.parse_cli_part("かき", split)
    assert (p.pron, p.has_accent, p.accent_type) == ("かき", False, None)


def test_compare_structure_can_skip_pitch_metrics(compare: ModuleType) -> None:
    """Tenji comparison checks pronunciation output without inventing pitch fields."""
    part = compare.parse_cli_part("かな", list)
    tok = compare.Tok("かな", [part], False)
    metrics = compare.compare_structure([tok], [tok], "かな", compare_accents=False)
    assert metrics["pron"] is True
    assert metrics["accent_nucleus"] is None
    assert metrics["phrase_boundary"] is None


def _env_or_skip() -> tuple[str, Path]:
    cli = os.environ.get("MECARI_CLI")
    model_dir = os.environ.get("MECARI_TEST_MODEL_DIR")
    if not cli or not model_dir:
        pytest.skip("MECARI_CLI and MECARI_TEST_MODEL_DIR are not set")
    if not Path(cli).is_file():
        pytest.skip(f"MECARI_CLI={cli} does not exist")
    return cli, Path(model_dir)


def _model_path(model_dir: Path, model: str) -> Path:
    """Prefer the current raw release asset, then accept the legacy XZ name."""
    for name in (f"mecari_{model}.bin", f"mecari_{model}.bin.xz"):
        path = model_dir / name
        if path.is_file():
            return path
    return model_dir / f"mecari_{model}.bin"


@pytest.mark.slow
@pytest.mark.parametrize("model", MODELS)
def test_matches_official_cli(compare: ModuleType, model: str) -> None:
    cli, model_dir = _env_or_skip()
    model_path = _model_path(model_dir, model)
    if not model_path.is_file():
        pytest.skip(f"{model_path} not found")
    res = compare.run_compare(
        cli,
        str(model_path),
        DATA,
        native_lib=os.environ.get("PYMECARI_NATIVE_LIB"),
        predict_accents=model != "tenji",
        compare_accents=model != "tenji",
        log=lambda _s: None,
    )
    report_dir = os.environ.get("MECARI_COMPAT_REPORT_DIR")
    if report_dir:
        out = Path(report_dir)
        out.mkdir(parents=True, exist_ok=True)
        (out / f"compat_{model}.md").write_text(compare.to_markdown(res), encoding="utf-8")
        (out / f"compat_{model}.json").write_text(
            json.dumps(res.to_json(), ensure_ascii=False, indent=1), encoding="utf-8"
        )
    s = res.summary
    if not res.ok:
        bad = [r["uid"] for r in res.units if not r["match"]][:20]
        pytest.fail(
            f"{model}: {s['units'] - s['metrics']['all']['matched']} of {s['units']} CLI lines "
            f"differ; kinds={s['diff_kinds']}; extra_errors={res.extra_errors[:5]}; first={bad}"
        )


def test_group_cli_tokens_allows_only_normalization_merges(compare: ModuleType) -> None:
    tok = compare.Tok
    cli = [tok("(", [], False), tok("株", [], False), tok(")", [], False), tok("商事", [], False)]
    merged = [tok("(株)", [], False, orig="㈱"), tok("商事", [], False, orig="商事")]
    assert compare._group_cli_tokens(cli, merged) == [[0, 1, 2], [3]]
    unchanged = [tok("(株)", [], False, orig="(株)"), tok("商事", [], False, orig="商事")]
    assert compare._group_cli_tokens(cli, unchanged) is None


@pytest.mark.slow
@pytest.mark.parametrize("model", MODELS)
def test_self_consistency_without_cli(compare: ModuleType, model: str) -> None:
    """No CLI needed: pymecari's CLI-format output (PopulateAnalyzerResult) agrees with its
    JSON (token extraction mapped onto the original text) and mcorpus agrees with LTSV."""
    model_dir = os.environ.get("MECARI_TEST_MODEL_DIR")
    if not model_dir:
        pytest.skip("MECARI_TEST_MODEL_DIR is not set")
    model_path = _model_path(Path(model_dir), model)
    if not model_path.is_file():
        pytest.skip(f"{model_path} not found")
    try:
        res = compare.run_compare(
            None,
            str(model_path),
            DATA,
            native_lib=os.environ.get("PYMECARI_NATIVE_LIB"),
            predict_accents=model != "tenji",
            compare_accents=model != "tenji",
            log=lambda _s: None,
        )
    except RuntimeError as e:  # no native library
        pytest.skip(str(e))
    if not res.ok:
        bad = [r["uid"] for r in res.units if not r["match"]][:20]
        pytest.fail(f"{model}: kinds={res.summary['diff_kinds']}; first={bad}")


@pytest.mark.slow
@pytest.mark.parametrize("model", MODELS)
def test_ltsv_input_matches_official_cli(compare: ModuleType, model: str, tmp_path: Path) -> None:
    """Use upstream-generated tokens, then independently re-read them on both sides."""
    from pymecari import cli

    exe, model_dir = _env_or_skip()
    model_path = _model_path(model_dir, model)
    if not model_path.is_file():
        pytest.skip(f"{model_path} not found")
    plain = tmp_path / "input.txt"
    units, _excluded = compare.build_units(compare.load_sentences(DATA))
    texts = [unit.text for unit in units]
    assert texts
    plain.write_text("\n".join(texts) + "\n", encoding="utf-8", newline="\n")
    tokens = tmp_path / "tokens.ltsv"
    accents = model != "tenji"

    def reference(source: Path, output: Path, fmt: str, *options: str) -> None:
        subprocess.run(
            [
                exe,
                f"--model={model_path}",
                f"--input={source}",
                "--input_format=detect",
                f"--output={output}",
                f"--output_format={fmt}",
                f"--predict_accents={str(accents).lower()}",
                *options,
            ],
            check=True,
            timeout=120,
            env=compare._cli_env(exe),
        )

    reference(plain, tokens, "ltsv")
    assert tokens.read_bytes().split(b"\n")[:-1].count(b"") == len(texts)
    for fmt in ("mcorpus", "ltsv"):
        for case, (constrained, normalize, ignore) in enumerate(
            [(False, True, False), (True, True, False), (True, False, False), (True, False, True)]
        ):
            expected = tmp_path / f"expected-{case}.{fmt}"
            actual = tmp_path / f"actual-{case}.{fmt}"
            reference(
                tokens,
                expected,
                fmt,
                f"--apply_markup_constraints={str(constrained).lower()}",
                f"--normalize_input={str(normalize).lower()}",
                f"--ignore_markup_pitch_accent={str(ignore).lower()}",
            )
            args = [
                "corpus",
                str(tokens),
                "-o",
                str(actual),
                "--output-format",
                fmt,
                "--model",
                model,
                "--model-path",
                str(model_path),
                "--offline",
            ]
            if constrained:
                args.append("--apply-markup-constraints")
            if not normalize:
                args.append("--no-normalize-input")
            if ignore:
                args.append("--ignore-markup-pitch-accent")
            if not accents:
                args.append("--no-predict-accents")
            assert cli.main(args) == 0
            assert actual.read_bytes() == expected.read_bytes()
