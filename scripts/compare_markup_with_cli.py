#!/usr/bin/env python3
"""Compare pymecari's constrained (markup) analysis with the official CLI.

The official ``mecari_analyze_main`` analyzes mcorpus markup with
``--input_format=corpus --apply_markup_constraints`` (optionally
``--ignore_markup_pitch_accent``). pymecari exposes the same analysis as
``mecari_engine_analyze_markup_corpus`` (C ABI v1 minor 3) and builds such
markup in ``Analyzer.analyze_with``. This script

1. builds markup lines from ``tests/data/test_sentences.tsv`` (the line
   ``Analyzer.to_markup`` gives for each single-line sentence, the same with one
   token overridden, with and without an accent) plus hand-written lines;
2. runs the CLI once per output format (``mcorpus``, ``ltsv``) and flag;
3. compares every output sentence byte for byte with pymecari.

Lines pymecari rejects (INVALID_ARGUMENT) are not given to the CLI: upstream
aborts on them. Exit code 0 when everything matches.

Usage::

    python scripts/compare_markup_with_cli.py --cli build/bin/mecari_analyze_main \\
        --model path/to/mecari_prons_pitch.bin.xz [--json out.json]
"""

from __future__ import annotations

import argparse
import json
import random
import subprocess
import sys
import tempfile
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "scripts"))
sys.path.insert(0, str(REPO_ROOT / "src"))

import compare_with_cli as cc  # noqa: E402
from pymecari import Analyzer, ReadingOverride  # noqa: E402
from pymecari.errors import AnalysisError  # noqa: E402

# Hand-written lines: forced readings, accents, empty prons, pauses, escapes.
EXTRA_LINES = (
    "今日{こんにち}は{わ}晴れ{はれ}です{です}。{sil-m}",
    "今日{きょう}は{は}良い{よい}天気{てんき}",
    "今日(^きょ!ー)は{わ}",
    "端(^は!し)で{で}",
    "橋(^はし)を{お}渡る{わたる}",
    "[東京都]{とうきょうと}に{に}住む{すむ}",
    "雨{あめ} 雨{あめ}",
    "㈱{∅ かぶ sil-s}テスト{てすと}",
    "\\{{ちゅーかっこひらく}括弧{かっこ}",
    "Python{ぱいそん}で{で}",
    "100{ひゃく}",
)


def build_lines(analyzer: Analyzer, sentences: list[cc.Sentence], seed: int) -> list[str]:
    rng = random.Random(seed)
    lines: list[str] = []
    for s in sentences:
        text = s.text
        if not text.strip() or "\n" in text or "\r" in text:
            continue
        try:
            lines.append(analyzer.to_markup(text))
            base = analyzer.analyze(text)
            toks = [t for t in base.tokens if t.start < t.end and t.pron and "*" not in t.pron]
            if toks:
                t = rng.choice(toks)
                pron = "".join(p.pron for p in t.pron_parts if not p.is_special and p.pron != "∅")
                if pron:
                    lines.append(analyzer.to_markup(text, [ReadingOverride(t.start, t.end, pron)]))
                    moras = analyzer.analyze(pron).moras or (pron,)
                    acc = rng.randrange(len(moras) + 1)
                    lines.append(
                        analyzer.to_markup(text, [ReadingOverride(t.start, t.end, pron, acc)])
                    )
        except ValueError:
            continue
    lines.extend(EXTRA_LINES)
    return list(dict.fromkeys(lines))


def run_cli(  # noqa: PLR0913, PLR0917
    cli: str, model: str, fmt: str, ignore: bool, lines: list[str], timeout: float
) -> str:
    with tempfile.TemporaryDirectory(prefix="mecari_markup_cli_") as td:
        inp = Path(td) / "in.mcorpus"  # the CLI picks the corpus reader by extension
        out = Path(td) / f"out.{fmt}"
        inp.write_bytes(b"".join(x.encode("utf-8") + b"\n" for x in lines))
        cmd = [
            cli,
            f"--model={model}",
            f"--input={inp}",
            "--input_format=corpus",
            "--apply_markup_constraints",
            f"--output={out}",
            f"--output_format={fmt}",
        ]
        if ignore:
            cmd.append("--ignore_markup_pitch_accent")
        p = subprocess.run(cmd, check=False, capture_output=True, timeout=timeout, env=cc._cli_env(cli))
        if p.returncode != 0:
            raise RuntimeError(
                f"CLI failed ({p.returncode}): {' '.join(cmd)}\n"
                + p.stderr.decode("utf-8", "replace")[-4000:]
            )
        return out.read_bytes().decode("utf-8", "surrogateescape")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--cli", required=True)
    ap.add_argument("--model", required=True, help="mecari_<name>.bin.xz")
    ap.add_argument("--input", default=str(REPO_ROOT / "tests" / "data" / "test_sentences.tsv"))
    ap.add_argument("--seed", type=int, default=20261217)
    ap.add_argument("--timeout", type=float, default=600)
    ap.add_argument("--json", help="write a JSON report here")
    args = ap.parse_args(argv)

    with Analyzer(model_path=args.model) as analyzer:
        engine = analyzer._engine
        candidates = build_lines(analyzer, cc.load_sentences(args.input), args.seed)
        report: dict[str, object] = {"model": Path(args.model).name, "lines": len(candidates)}
        ok = True
        for ignore in (False, True):
            ours: dict[str, list[str]] = {"mcorpus": [], "ltsv": []}
            accepted: list[str] = []
            rejected = 0
            for line in candidates:
                try:
                    outs = {
                        fmt: engine.analyze_markup_corpus(line, fmt, ignore_accent=ignore)  # type: ignore[union-attr]
                        for fmt in ours
                    }
                except AnalysisError:
                    rejected += 1
                    continue
                accepted.append(line)
                for fmt, o in outs.items():
                    ours[fmt].append(o)
            for fmt, mine in ours.items():
                theirs = run_cli(args.cli, args.model, fmt, ignore, accepted, args.timeout)
                split = cc.split_mcorpus(theirs) if fmt == "mcorpus" else cc.split_ltsv(theirs)
                diffs = [
                    {"markup": line, "pymecari": a, "cli": b}
                    for line, a, b in zip(accepted, mine, split, strict=False)
                    if a != b
                ]
                key = f"{fmt}{'_ignore_accent' if ignore else ''}"
                match = len(split) == len(mine) and not diffs
                ok &= match
                report[key] = {
                    "compared": len(accepted),
                    "rejected_by_pymecari": rejected,
                    "cli_sentences": len(split),
                    "differences": len(diffs),
                    "first_differences": diffs[:5],
                }
                print(
                    f"{report['model']} {key}: {len(accepted)} lines, "
                    f"{len(diffs)} differ, cli={len(split)}, rejected={rejected}"
                )
    if args.json:
        Path(args.json).write_text(json.dumps(report, ensure_ascii=False, indent=1), "utf-8")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
