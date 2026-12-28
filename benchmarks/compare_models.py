"""Compare Mecari model releases and pymecari builds on data with reference answers.

A *system* is a Python interpreter with some pymecari version installed (a venv) plus
a directory with one model release (``mecari_<model>.bin.xz``, loaded by
``model_path``). Comparing four systems separates the two causes of a change:

    old code + old model    old code + new model    (model effect, old code)
    new code + old model    new code + new model    (model effect, new code)

and ``old code -> new code`` with the same model is the effect of pymecari itself
(expected to be zero: pymecari does not change the inference).

    python benchmarks/compare_models.py \\
      --system 020_m1212=/venv020/bin/python,/cache/models/models-20261212 \\
      --system 020_m1217=/venv020/bin/python,/cache/models/models-20261217 \\
      --system dev_m1212=/venvdev/bin/python,/cache/models/models-20261212 \\
      --system dev_m1217=/venvdev/bin/python,/cache/models/models-20261217 \\
      --pair 020_m1212,020_m1217 --pair dev_m1212,dev_m1217 --pair 020_m1217,dev_m1217 \\
      --out benchmarks/results/models

Datasets: ``hard`` (benchmarks/data/hard_readings.tsv, with categories), ``jsut``
(JSUT basic5000 labels, downloaded at run time; see docs/BENCHMARKS.md for the license
and the caveat that Mecari may have been trained on it) and ``tests``
(tests/data/test_sentences.tsv: no reference answers, so only the number of changed
predictions is reported, per category).

Metrics (eval_accuracy.score, plus a phoneme error rate): sentence exact match and
mora error rate of the pronunciation, phoneme error rate (pymecari.phonemes.kana_to_phonemes
on both sides), accent phrase boundary and nucleus F1, phrase span + accent type
accuracy. For each ``--pair A,B`` the sentences whose prediction differs are
classified against the reference: fixed (A wrong, B right), broken (A right, B wrong),
still wrong, or both right (a different but equally correct prediction, e.g. accent
only where the reference has none).
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))

import _common as C
import datasets as D
import eval_accuracy as E

sys.path.insert(0, str(C.REPO_ROOT / "src"))
from pymecari.phonemes import kana_to_phonemes

WORKER = str(Path(__file__).resolve().parent / "_worker.py")
TEST_SENTENCES = C.REPO_ROOT / "tests" / "data" / "test_sentences.tsv"
MODELS = {"prons_pitch": True, "prons": False}  # model -> scored with accent
EXAMPLES = 15


def load_tests() -> list[dict[str, Any]]:
    """The 391 test sentences, unescaped exactly as for the golden outputs."""
    sys.path.insert(0, str(C.REPO_ROOT / "tests" / "integration"))
    import golden_outputs  # noqa: PLC0415

    categories = {}
    for line in TEST_SENTENCES.read_text(encoding="utf-8").splitlines():
        cols = line.split("\t")
        if len(cols) >= 3 and not line.startswith("#"):  # noqa: PLR2004
            categories[cols[0]] = cols[1]
    return [
        {"id": sid, "text": text, "category": categories.get(sid)}
        for sid, text in golden_outputs.load_sentences(TEST_SENTENCES)
    ]


def predict(
    py: str, model_file: Path, model: str, items: list[dict[str, Any]], tmp: Path
) -> dict[str, Any]:
    inp = tmp / "in.jsonl"
    with open(inp, "w", encoding="utf-8") as f:
        for it in items:
            f.write(json.dumps({"id": it["id"], "text": it["text"]}, ensure_ascii=False) + "\n")
    out = tmp / "out.jsonl"
    env = {k: v for k, v in os.environ.items() if k not in ("PYTHONPATH", "PYMECARI_NATIVE_LIB")}
    cmd = [
        py,
        WORKER,
        "predict",
        "--backend",
        "pymecari",
        "--model",
        model,
        "--model-path",
        str(model_file),
        "--inp",
        str(inp),
        "--out",
        str(out),
    ]
    res = C.run_worker(cmd, env=env)
    if not res.get("ok"):
        raise SystemExit(
            f"compare_models: {py} {model_file}: {res.get('error')}\n{res.get('stderr_tail')}"
        )
    preds = {}
    for line in out.read_text(encoding="utf-8").splitlines():
        d = json.loads(line)
        preds[d["id"]] = d
    return {"preds": preds, "describe": res.get("describe")}


def phoneme_error_rate(items: list[dict[str, Any]], preds: dict[str, Any]) -> dict[str, Any]:
    edits = total = 0
    for it in items:
        ref = kana_to_phonemes(C.normalize_pron(it["pron"], "strict"))
        hyp = kana_to_phonemes(C.normalize_pron(preds.get(it["id"], {}).get("pron", ""), "strict"))
        d, _ = C.edit_alignment(ref, hyp)
        edits += d
        total += len(ref)
    return {
        "phoneme_error_rate": edits / total if total else None,
        "edits": edits,
        "ref_phonemes": total,
    }


def pron_ok(it: dict[str, Any], pred: dict[str, Any]) -> bool:
    return C.normalize_pron(it["pron"], "strict") == C.normalize_pron(
        pred.get("pron", ""), "strict"
    )


def accent_ok(it: dict[str, Any], pred: dict[str, Any]) -> bool | None:
    if not it.get("phrases") or "phrases" not in pred:
        return None
    ref = [(tuple(p["moras"]), p.get("accent") or 0) for p in it["phrases"]]
    hyp = [(tuple(p["moras"]), p.get("accent") or 0) for p in pred["phrases"]]
    return ref == hyp


def correct(it: dict[str, Any], pred: dict[str, Any], with_accent: bool) -> bool:
    ok = pron_ok(it, pred)
    if with_accent:
        a = accent_ok(it, pred)
        if a is not None:
            ok = ok and a
    return ok


def same(pa: dict[str, Any], pb: dict[str, Any]) -> bool:
    return pa.get("pron") == pb.get("pron") and pa.get("phrases") == pb.get("phrases")


def compare_pair(
    items: list[dict[str, Any]],
    pa: dict[str, Any],
    pb: dict[str, Any],
    *,
    with_accent: bool,
    has_ref: bool,
) -> dict[str, Any]:
    changed = [it for it in items if not same(pa.get(it["id"], {}), pb.get(it["id"], {}))]
    out: dict[str, Any] = {"changed": len(changed), "n": len(items)}
    by_cat = Counter(it.get("category") or "-" for it in changed)
    out["changed_by_category"] = dict(sorted(by_cat.items()))
    if not has_ref:
        out["examples"] = [_example(it, pa, pb) for it in changed[:EXAMPLES]]
        return out
    classes: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for it in changed:
        a_ok = correct(it, pa.get(it["id"], {}), with_accent)
        b_ok = correct(it, pb.get(it["id"], {}), with_accent)
        cls = {
            (False, True): "fixed",
            (True, False): "broken",
            (False, False): "still_wrong",
            (True, True): "both_right",
        }[(a_ok, b_ok)]
        classes[cls].append(it)
    out["classes"] = {
        k: len(classes.get(k, [])) for k in ("fixed", "broken", "still_wrong", "both_right")
    }
    out["examples"] = {k: [_example(it, pa, pb) for it in v[:EXAMPLES]] for k, v in classes.items()}
    return out


def _example(it: dict[str, Any], pa: dict[str, Any], pb: dict[str, Any]) -> dict[str, Any]:
    def show(p: dict[str, Any]) -> str:
        if p.get("phrases"):
            return " / ".join(
                "".join(ph["moras"]) + f":{ph.get('accent') or 0}" for ph in p["phrases"]
            )
        return p.get("pron", "")

    ex = {
        "id": it["id"],
        "category": it.get("category"),
        "text": it["text"],
        "a": show(pa.get(it["id"], {})),
        "b": show(pb.get(it["id"], {})),
    }
    if "pron" in it:
        ref = {"pron": it["pron"], "phrases": it.get("phrases")}
        ex["ref"] = show(ref)
    return ex


def main() -> int:  # noqa: PLR0912
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--system", action="append", required=True, metavar="NAME=PYTHON,MODEL_DIR")
    ap.add_argument("--pair", action="append", default=[], metavar="A,B")
    ap.add_argument("--datasets", default="hard,jsut,tests")
    ap.add_argument("--models", default=",".join(MODELS))
    ap.add_argument("--jsut-dir", type=Path)
    ap.add_argument("--out", type=Path, required=True)
    args = ap.parse_args()

    systems: dict[str, tuple[str, Path]] = {}
    for s in args.system:
        name, _, rest = s.partition("=")
        py, _, model_dir = rest.partition(",")
        systems[name] = (py, Path(model_dir))
    pairs = [tuple(p.split(",", 1)) for p in args.pair]
    for a, b in pairs:
        if a not in systems or b not in systems:
            raise SystemExit(f"compare_models: unknown system in --pair {a},{b}")

    data: dict[str, tuple[list[dict[str, Any]], bool]] = {}
    for ds in args.datasets.split(","):
        if ds == "tests":
            data[ds] = (load_tests(), False)
        else:
            items, _meta = D.load(ds, jsut_dir=args.jsut_dir)
            data[ds] = (items, True)

    report: dict[str, Any] = {
        "environment": C.environment_info(),
        "systems": {k: {"python": v[0], "model_dir": str(v[1])} for k, v in systems.items()},
        "results": {},
    }
    tmp = Path(tempfile.mkdtemp(prefix="compare-models-"))
    for model in args.models.split(","):
        with_accent = MODELS[model]
        preds: dict[str, dict[str, dict[str, Any]]] = {}
        for ds, (items, _) in data.items():
            for name, (py, model_dir) in systems.items():
                r = predict(py, model_dir / f"mecari_{model}.bin.xz", model, items, tmp)
                preds.setdefault(ds, {})[name] = r["preds"]
                report["systems"][name].setdefault("describe", r["describe"])
                print(
                    f"[compare_models] {model} {ds} {name}: {len(r['preds'])} predictions",
                    file=sys.stderr,
                )
        mres: dict[str, Any] = {}
        for ds, (items, has_ref) in data.items():
            dres: dict[str, Any] = {"scores": {}, "pairs": {}}
            if has_ref:
                for name in systems:
                    sc = E.score(items, preds[ds][name], with_accent)
                    sc.pop("pron_mismatches", None)
                    sc.pop("pron_mismatch_ids", None)
                    sc["phonemes"] = phoneme_error_rate(items, preds[ds][name])
                    cats: dict[str, list[dict[str, Any]]] = defaultdict(list)
                    for it in items:
                        if it.get("category"):
                            cats[it["category"]].append(it)
                    sc["by_category"] = {
                        c: {
                            "n": len(v),
                            "pron_exact": sum(
                                pron_ok(it, preds[ds][name].get(it["id"], {})) for it in v
                            ),
                        }
                        for c, v in sorted(cats.items())
                    }
                    dres["scores"][name] = sc
            for a, b in pairs:
                dres["pairs"][f"{a} -> {b}"] = compare_pair(
                    items, preds[ds][a], preds[ds][b], with_accent=with_accent, has_ref=has_ref
                )
            mres[ds] = dres
        report["results"][model] = mres

    args.out.mkdir(parents=True, exist_ok=True)
    C.write_json(args.out / "compare_models.json", report)
    (args.out / "compare_models.md").write_text(to_markdown(report), encoding="utf-8")
    print(to_markdown(report))
    return 0


def _pct(v: Any) -> str:
    return "—" if v is None else f"{100 * v:.2f}"


def to_markdown(rep: dict[str, Any]) -> str:
    out: list[str] = ["# Model comparison", ""]
    out.append("| system | python | model dir | pymecari |")
    out.append("|---|---|---|---|")
    for name, s in rep["systems"].items():
        ver = (s.get("describe") or {}).get("version")
        out.append(f"| {name} | `{s['python']}` | `{s['model_dir']}` | {ver} |")
    for model, mres in rep["results"].items():
        for ds, dres in mres.items():
            out += ["", f"## {model} / {ds}", ""]
            if dres["scores"]:
                hdr = (
                    "| system | exact % | MER % | PER % "
                    "| boundary F1 % | nucleus F1 % | phrase acc % |"
                )
                out += [hdr, "|---|---:|---:|---:|---:|---:|---:|"]
                for name, sc in dres["scores"].items():
                    acc = sc.get("accent_all") or {}
                    out.append(
                        f"| {name} | {_pct(sc['pron_strict']['sentence_exact'])} "
                        f"| {_pct(sc['pron_strict']['mora_error_rate'])} "
                        f"| {_pct(sc['phonemes']['phoneme_error_rate'])} "
                        f"| {_pct((acc.get('boundary') or {}).get('f1'))} "
                        f"| {_pct((acc.get('nucleus_distinguish') or {}).get('f1'))} "
                        f"| {_pct(acc.get('phrase_span_and_type_accuracy'))} |"
                    )
                cats = sorted({c for sc in dres["scores"].values() for c in sc["by_category"]})
                if cats:
                    names = list(dres["scores"])
                    out += [
                        "",
                        "| category | n | " + " | ".join(names) + " |",
                        "|---|---:|" + "---:|" * len(names),
                    ]
                    for c in cats:
                        n = next(sc["by_category"][c]["n"] for sc in dres["scores"].values())
                        vals = [
                            str(dres["scores"][nm]["by_category"][c]["pron_exact"]) for nm in names
                        ]
                        out.append(f"| {c} | {n} | " + " | ".join(vals) + " |")
            for pname, pres in dres["pairs"].items():
                line = f"- **{pname}**: {pres['changed']} / {pres['n']} changed"
                if "classes" in pres:
                    line += " (" + ", ".join(f"{k} {v}" for k, v in pres["classes"].items()) + ")"
                if pres["changed_by_category"]:
                    line += "; by category: " + ", ".join(
                        f"{k} {v}" for k, v in pres["changed_by_category"].items()
                    )
                out.append(line)
                ex = pres.get("examples")
                groups = ex.items() if isinstance(ex, dict) else [("changed", ex or [])]
                for cls, rows in groups:
                    for e in rows[:5]:
                        ref = f" | ref {e['ref']}" if "ref" in e else ""
                        out.append(f"  - {cls}: `{e['id']}` {e['text']} — {e['a']} → {e['b']}{ref}")
    return "\n".join(out) + "\n"


if __name__ == "__main__":
    sys.exit(main())
