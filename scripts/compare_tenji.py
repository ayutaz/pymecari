#!/usr/bin/env python3
"""Compare the Python Tenji binding with direct upstream references.

The reference executable is built from the pinned ``google/tenji`` checkout at
``.cache/v051/tenji``.  It calls ``KanaToTenji``, ``TenjiToHiragana`` and
``JapaneseToTenjiConverter`` directly; it never loads pymecari's shared
library.  Each result includes the official ICU ``Edits`` stream, whose
coordinates are UTF-8 byte offsets.

Examples::

    python scripts/compare_tenji.py --build --stage all
    python scripts/compare_tenji.py --reference .cache/v051/reference/tenji_reference \\
      --stage analyzer

The command exits 0 only when every requested case has an equal output and an
equal edit stream.  A missing reference executable, missing models, or a
failed reference invocation is a setup failure (exit 2), never a pass.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
TENJI_ROOT = REPO_ROOT / ".cache" / "v051" / "tenji"
REFERENCE_ROOT = REPO_ROOT / ".cache" / "v051" / "reference"
REFERENCE_SOURCE = REPO_ROOT / "scripts" / "reference" / "tenji_reference.cc"
REFERENCE_REVISION = "0c520aff1f204b4269c8ab4ac0360f7e3a1be3b2"
ANALYZER_INPUT = REPO_ROOT / "tests" / "data" / "test_sentences.tsv"

DEFAULT_MODELS = {
    "mecari": REPO_ROOT / ".cache" / "v051" / "models-20261226" / "mecari_tenji.bin",
    "whitespace": REPO_ROOT
    / ".cache"
    / "v051"
    / "tenji-models-20261227"
    / "ja_tenji_whitespace.bin",
    "aligner": REPO_ROOT / ".cache" / "v051" / "models-20261226" / "mecari_pron_aligner.bin",
}

CASES: dict[str, list[str]] = {
    "kana_to_tenji": [
        "とーきょーの 23く",
        "あいうえお がぎぐげご ぱぴぷぺぽ",
        "123 2.5 1,234",
        "google.com あ.って",
        "",
    ],
    "tenji_to_hiragana": [
        "⠞⠒⠈⠪⠒⠎⠀⠼⠃⠉⠩",
        "⠁⠼⠁⠃",
        "⠁hello⠃",
        "",
    ],
    "japanese_to_kana": [
        "東京の23区",
        "東京",
        "平成",
        "五",
        "十九",
        "三百五十五",
        "二〇二六",
        "3千3百円",
        "一・五",
        "六十六・五",
        "はへを",
        "",
    ],
    "japanese_to_tenji": [
        "東京の23区",
        "東京",
        "平成",
        "五",
        "十九",
        "三百五十五",
        "二〇二六",
        "3千3百円",
        "一・五",
        "六十六・五",
        "はへを",
        "",
    ],
    "analyzer": [],
}


def build_reference(bazel_args: tuple[str, ...] = ()) -> Path:
    """Copy the tracked source into the fixed upstream tree and build it."""

    if not REFERENCE_SOURCE.is_file():
        raise RuntimeError(f"reference source is missing: {REFERENCE_SOURCE}")
    if not (TENJI_ROOT / ".git").exists():
        raise RuntimeError(f"fixed Tenji checkout is missing: {TENJI_ROOT}")
    actual = subprocess.run(
        ["git", "-C", str(TENJI_ROOT), "rev-parse", "HEAD"],
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()
    if actual != REFERENCE_REVISION:
        raise RuntimeError(
            f"fixed Tenji revision mismatch: expected {REFERENCE_REVISION}, got {actual}"
        )

    package = TENJI_ROOT / "reference"
    package.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(REFERENCE_SOURCE, package / "tenji_reference.cc")
    (package / "BUILD").write_text(
        """load(\"@rules_cc//cc:cc_binary.bzl\", \"cc_binary\")

package(default_visibility = [\"//visibility:public\"])

cc_binary(
    name = \"tenji_reference\",
    srcs = [\"tenji_reference.cc\"],
    deps = [
        \"//tenji:japanese_to_tenji_converter\",
        \"//tenji:kana_to_tenji\",
        \"//tenji:tenji_to_kana\",
        \"@mecari//mecari/web_demo:mecari_web_demo_core\",
        \"@abseil-cpp//absl/status\",
        \"@abseil-cpp//absl/status:statusor\",
        \"@abseil-cpp//absl/strings:string_view\",
        \"@icu//icu4c/source/common:platform\",
    ],
)
""",
        encoding="utf-8",
    )
    bazel = shutil.which("bazelisk") or shutil.which("bazel")
    if bazel is None:
        raise RuntimeError("install bazelisk or bazel to build the reference")
    command = [bazel, "build", "--config=opt", *bazel_args, "//reference:tenji_reference"]
    result = subprocess.run(command, cwd=TENJI_ROOT, check=False)
    if result.returncode != 0:
        raise RuntimeError(f"official Tenji reference build failed: {command!r}")
    binary = TENJI_ROOT / "bazel-bin" / "reference" / "tenji_reference"
    if os.name == "nt":
        windows_binary = binary.with_suffix(".exe")
        if windows_binary.is_file():
            binary = windows_binary
    if not binary.is_file():
        raise RuntimeError(f"reference build did not produce {binary}")
    REFERENCE_ROOT.mkdir(parents=True, exist_ok=True)
    destination = REFERENCE_ROOT / binary.name
    shutil.copy2(binary, destination)
    data = Path(f"{binary}.runfiles") / "mecari+" / "mecari" / "bazel"
    for archive in data.glob("icudt*.dat"):
        shutil.copy2(archive, destination.parent)
    return destination


def parse_result(value: object) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise ValueError(f"reference result is not an object: {value!r}")
    if "error" in value:
        raise ValueError(f"reference returned an error: {value['error']}")
    if not isinstance(value.get("output"), str) or not isinstance(value.get("edits"), list):
        raise ValueError(f"reference result has no output/edits: {value!r}")
    return value


def parse_analyzer_result(value: object) -> dict[str, Any]:
    if not isinstance(value, dict) or not isinstance(value.get("normalized_text"), str):
        raise ValueError(f"reference analyzer result is invalid: {value!r}")
    if not isinstance(value.get("tokens"), list):
        raise ValueError(f"reference analyzer result has no tokens: {value!r}")
    return value


def run_reference(
    reference: Path, stage: str, texts: list[str], args: argparse.Namespace
) -> list[dict[str, Any]]:
    command = [str(reference), "--stage", stage]
    if stage == "analyzer":
        command.extend(["--analyzer-model", str(args.mecari_model)])
    if stage in {"japanese_to_kana", "japanese_to_tenji"}:
        command.extend(["--mecari-model", str(args.mecari_model)])
        command.extend(["--whitespace-model", str(args.whitespace_model)])
        if args.aligner_model:
            command.extend(["--aligner-model", str(args.aligner_model)])
    payload = ("\n".join(texts) + "\n").encode("utf-8")
    env = {**os.environ, "LC_ALL": "C.UTF-8"}
    runfiles = Path(f"{reference}.runfiles") / "mecari+" / "mecari" / "bazel"
    for directory in (runfiles, reference.parent):
        if any(directory.glob("icudt*.dat")):
            env.setdefault("ICU_DATA", str(directory.resolve()))
            break
    process = subprocess.run(
        command,
        input=payload,
        capture_output=True,
        check=False,
        env=env,
    )
    if process.returncode != 0:
        detail = process.stderr.decode("utf-8", "replace").strip()
        raise RuntimeError(f"reference failed for {stage}: {detail}")
    lines = process.stdout.splitlines()
    if len(lines) != len(texts):
        raise RuntimeError(
            f"reference returned {len(lines)} lines for {len(texts)} inputs ({stage})"
        )
    results: list[dict[str, Any]] = []
    for line in lines:
        value = json.loads(line)
        results.append(parse_analyzer_result(value) if stage == "analyzer" else parse_result(value))
    return results


def _analyzer_projection(result: Any) -> dict[str, Any]:
    return {
        "normalized_text": result.normalized_text,
        "tokens": [
            {
                "surface": token.surface,
                "normalized_surface": token.normalized_surface,
                "orig_byte_begin": token.byte_start,
                "orig_byte_end": token.byte_end,
                "norm_byte_begin": token.norm_byte_start,
                "norm_byte_end": token.norm_byte_end,
                "pron_parts": [
                    {"pronunciation": part.pron, "has_accent": part.has_accent}
                    for part in token.pron_parts
                ],
            }
            for token in result.tokens
        ],
    }


@contextmanager
def binding(stage: str, args: argparse.Namespace) -> Iterator[Callable[[str], dict[str, Any]]]:
    """Load each model once and close it even on a failed comparison."""
    from pymecari import Analyzer, _native

    if stage == "analyzer":
        with Analyzer("tenji", model_path=args.mecari_model, offline=True) as analyzer:
            yield lambda text: _analyzer_projection(analyzer.analyze(text))
    elif stage == "kana_to_tenji":
        yield _native.kana_to_tenji
    elif stage == "tenji_to_hiragana":
        yield _native.tenji_to_hiragana
    else:
        adapter = _native.NativeTenjiAdapter(
            args.mecari_model.read_bytes(),
            args.whitespace_model.read_bytes(),
            args.aligner_model.read_bytes() if args.aligner_model else None,
        )
        try:
            if stage == "japanese_to_kana":
                yield adapter.japanese_to_kana
            else:
                yield adapter.japanese_to_tenji
        finally:
            adapter.close()


def compare_stage(
    stage: str, reference: Path, texts: list[str], args: argparse.Namespace
) -> dict[str, Any]:
    reference_results = run_reference(reference, stage, texts, args)
    cases: list[dict[str, Any]] = []
    with binding(stage, args) as convert:
        for index, (text, expected) in enumerate(zip(texts, reference_results, strict=True)):
            actual = convert(text)
            equal = actual == expected
            cases.append(
                {
                    "index": index,
                    "input": text,
                    "equal": equal,
                    "expected": expected,
                    "actual": actual,
                }
            )
    return {
        "stage": stage,
        "count": len(cases),
        "mismatch_count": sum(not case["equal"] for case in cases),
        "cases": cases,
    }


def main() -> int:  # noqa: PLR0911
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--reference", type=Path)
    parser.add_argument("--bazel-arg", action="append", default=[], help="build flag (repeatable)")
    parser.add_argument("--build", action="store_true", help="build the direct upstream reference")
    parser.add_argument("--stage", choices=["all", *CASES], default="all")
    inputs = parser.add_mutually_exclusive_group()
    inputs.add_argument(
        "--include-corpus",
        action="store_true",
        help="also compare the full analyzer corpus for both Japanese conversion stages",
    )
    inputs.add_argument(
        "--text", action="append", help="replace the stage vectors with this text (repeatable)"
    )
    parser.add_argument("--mecari-model", type=Path, default=DEFAULT_MODELS["mecari"])
    parser.add_argument("--whitespace-model", type=Path, default=DEFAULT_MODELS["whitespace"])
    parser.add_argument("--aligner-model", type=Path, default=DEFAULT_MODELS["aligner"])
    parser.add_argument("--report", type=Path)
    parser.add_argument("--allow-diff", action="store_true")
    args = parser.parse_args()

    if args.build:
        try:
            args.reference = build_reference(tuple(args.bazel_arg))
        except (OSError, RuntimeError, subprocess.CalledProcessError) as exc:
            print(f"setup error: {exc}", file=sys.stderr)
            return 2
    if args.reference is None:
        print("setup error: --reference or --build is required", file=sys.stderr)
        return 2
    if not args.reference.is_file():
        print(f"setup error: reference executable is missing: {args.reference}", file=sys.stderr)
        return 2
    stages = list(CASES) if args.stage == "all" else [args.stage]
    if any(stage.startswith("japanese_") for stage in stages):
        for name, path in (("mecari", args.mecari_model), ("whitespace", args.whitespace_model)):
            if not path.is_file():
                print(f"setup error: {name} model is missing: {path}", file=sys.stderr)
                return 2
        if args.aligner_model and not args.aligner_model.is_file():
            print(f"setup error: aligner model is missing: {args.aligner_model}", file=sys.stderr)
            return 2

    report: dict[str, Any] = {
        "reference_revision": REFERENCE_REVISION,
        "reference": str(args.reference),
        "stages": [],
    }
    try:
        for stage in stages:
            texts = args.text if args.text is not None else CASES[stage]
            if args.text is None and (
                stage == "analyzer" or (args.include_corpus and stage.startswith("japanese_"))
            ):
                from compare_with_cli import build_units, load_sentences  # noqa: PLC0415

                corpus = [unit.text for unit in build_units(load_sentences(ANALYZER_INPUT))[0]]
                texts = [*texts, *corpus]
            report["stages"].append(compare_stage(stage, args.reference, texts, args))
    except (OSError, RuntimeError, ValueError, ImportError) as exc:
        print(f"comparison error: {exc}", file=sys.stderr)
        return 2
    report["mismatch_count"] = sum(stage["mismatch_count"] for stage in report["stages"])
    report["pass"] = report["mismatch_count"] == 0
    rendered = json.dumps(report, ensure_ascii=False, indent=2)
    if args.report:
        args.report.parent.mkdir(parents=True, exist_ok=True)
        args.report.write_text(rendered + "\n", encoding="utf-8")
    print(rendered)
    return 0 if report["pass"] or args.allow_diff else 1


if __name__ == "__main__":
    raise SystemExit(main())
