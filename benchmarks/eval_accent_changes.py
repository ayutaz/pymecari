"""Compare two pitch models on the same JSUT references or unlabelled JSONL."""

from __future__ import annotations

import argparse
import hashlib
import json
import platform
from pathlib import Path
from typing import Any

from pymecari import Analyzer, _accent_eval
from pymecari.training import load_examples

if __package__:
    from . import _common as common
    from . import eval_accuracy, jsut_label
else:
    import _common as common
    import eval_accuracy
    import jsut_label


def digest(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def _snapshot(result: Any) -> _accent_eval.Snapshot:
    return (
        result.pron,
        tuple((p.start, p.end, p.pron, p.accent_type) for p in result.accent_phrases),
        {},
    )


def _prediction(result: Any) -> list[dict[str, Any]]:
    return [
        {"moras": [common.hira_to_kata(m) for m in p.moras], "accent": p.accent_type}
        for p in result.accent_phrases
    ]


def _spans(phrases: list[dict[str, Any]]) -> dict[tuple[int, int], int | None]:
    pos = 0
    spans = {}
    for phrase in phrases:
        end = pos + len(phrase["moras"])
        if end > pos:
            spans[pos, end] = phrase.get("accent")
        pos = end
    return spans


class Group:
    def __init__(self, labelled: bool) -> None:
        self.labelled = labelled
        self.sentences = 0
        self.changes = {k: [] for k in _accent_eval.CHANGE_KEYS}
        self.comparable = 0
        self.transitions = {
            k: _accent_eval.outcomes() for k in ("boundary_sentences", "nucleus_phrases")
        }
        self.events = {
            metric: {stage: eval_accuracy.PRF() for stage in ("base", "candidate")}
            for metric in ("boundary", "nucleus_distinguish", "nucleus_odaka_as_heiban")
        }

    def add(self, row: dict[str, Any], left: Any, right: Any) -> None:
        self.sentences += 1
        for key, changed in _accent_eval.changes(_snapshot(left), _snapshot(right)).items():
            if changed:
                self.changes[key].append(row["id"])
        if self.labelled:
            self.score(row.get("phrases") or [], _prediction(left), _prediction(right))

    def score(self, ref: list, left: list, right: list) -> None:
        """Use identical gold mora coordinates on both sides, never pair phrases by index."""
        rm, rb, rn, rf = eval_accuracy._accent_struct(ref)
        bm, bb, bn, bf = eval_accuracy._accent_struct(left)
        cm, cb, cn, cf = eval_accuracy._accent_struct(right)
        bounds = self.transitions["boundary_sentences"]
        nuclei = self.transitions["nucleus_phrases"]
        if not rm or not (rm == bm == cm):
            bounds["unscored"] += 1
            nuclei["unscored"] += len(_spans(ref))
            return
        self.comparable += 1
        bounds[_accent_eval.transition(rb == bb, rb == cb)] += 1
        for metric, gold, before, after in (
            ("boundary", rb, bb, cb),
            ("nucleus_distinguish", rn, bn, cn),
            ("nucleus_odaka_as_heiban", rn - rf, bn - bf, cn - cf),
        ):
            if metric != "boundary" and any(
                p.get("accent") is None for seq in (ref, left, right) for p in seq
            ):
                continue
            self.events[metric]["base"].add(gold, before, len(before))
            self.events[metric]["candidate"].add(gold, after, len(after))
        before, after = _spans(left), _spans(right)
        for span, gold in _spans(ref).items():
            b, c = before.get(span), after.get(span)
            if gold is None or b is None or c is None:
                nuclei["unscored"] += 1
            else:
                nuclei[_accent_eval.transition(b == gold, c == gold)] += 1

    def report(self) -> dict[str, Any]:
        result = {
            "sentences": self.sentences,
            "changed": {k: len(ids) for k, ids in self.changes.items()},
            "changed_ids": self.changes,
        }
        if self.labelled:
            result["common_mora_sentences"] = self.comparable
            result.update(self.transitions)
            result["events"] = {
                k: {stage: prf.result() for stage, prf in pair.items()}
                for k, pair in self.events.items()
            }
        return result


def evaluate(rows: list, base: Any, candidate: Any, targets: set[str], *, labelled: bool) -> dict:
    groups = {k: Group(labelled) for k in ("all", "outside")}
    ids = set()
    if not rows or not targets or "" in targets:
        raise ValueError("expected nonempty corpus and training surfaces")
    for row in rows:
        key, text = row["id"], row["text"]
        if not isinstance(key, str) or not key or key in ids or not isinstance(text, str):
            raise ValueError("expected distinct string IDs and text")
        ids.add(key)
        left, right = base.analyze(text), candidate.analyze(text)
        groups["all"].add(row, left, right)
        if not any(t in text for t in targets):
            groups["outside"].add(row, left, right)
    return {k: g.report() for k, g in groups.items()}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--train", type=Path, required=True, help="training file defining surfaces")
    parser.add_argument("--model", choices=("prons_pitch", "readings_pitch"), default="prons_pitch")
    parser.add_argument("--base", type=Path, help="default: locally cached standard model")
    parser.add_argument("--candidate", type=Path, required=True)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--jsut-dir", type=Path, help="local jsut-label checkout")
    group.add_argument("--regression", type=Path, help="unlabelled JSONL with id and text")
    args = parser.parse_args()
    targets = {row.surface for row in load_examples(args.train, allow_accent=True)}
    if args.jsut_dir:
        rows, corpus = jsut_label.load(local_dir=args.jsut_dir)
        if corpus["sha256"] != {
            "basic5000.yaml": "9879f4157f057630e095d6397a10ecbd7b459231b5eb009b7f64a4e7c8caef70",
            "katakana.yaml": "04736f800638821484b87e032024071ad2079d95a555be3dba41eb8bf6325b89",
        }:
            parser.error(f"expected unmodified jsut-label {jsut_label.COMMIT} files")
    else:
        rows = [json.loads(line) for line in args.regression.read_bytes().splitlines()]
        corpus = {"sha256": digest(args.regression)}
    with (
        Analyzer(args.model, model_path=args.base, offline=True) as base,
        Analyzer(args.model, model_path=args.candidate, offline=True) as model,
    ):
        if not (base.model_info.has_pitch_accent and model.model_info.has_pitch_accent):
            raise ValueError("both models must have pitch information")
        results = evaluate(rows, base, model, targets, labelled=bool(args.jsut_dir))
        results.update(
            corpus=corpus,
            model=args.model,
            python=platform.python_version(),
            sha256={
                "base": digest(Path(base.model_info.path)),
                "candidate": digest(args.candidate),
                "train": digest(args.train),
            },
        )
    print(json.dumps(results, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
