"""Accuracy evaluation of pronunciation and pitch accent.

Systems: pymecari (`prons` for pronunciation only, `prons_pitch` for pronunciation +
accent), pyopenjtalk, pyopenjtalk-plus. Each system predicts in its own process
(OpenJTalk variants in their own venvs); scoring happens here.

Metrics
  pronunciation : sentence exact-match rate; mora error rate
                  (sum of mora-level Levenshtein distances / sum of reference moras).
                  Two normalisations: strict (kana only, ヲ→オ, ヅ→ズ, ヂ→ジ) and
                  loose (strict + long vowels written as vowels: ー/エイ/オウ).
  accent        : accent phrase boundary P/R/F1 and accent nucleus P/R/F1.
                  Hypothesis moras are aligned to reference moras (Levenshtein), and a
                  boundary / nucleus counts as correct when it lands on the aligned position.
                  Two conditions:
                    distinguish     : phrase-final nucleus (odaka) and heiban are different
                    odaka_as_heiban : nuclei on the last mora of a phrase are dropped on
                                      both sides (for data that cannot tell them apart)
                  Accent is also reported on the subset whose strict pronunciation matches.

Datasets
  hard : benchmarks/data/hard_readings.tsv (self-made, in this repository)
  jsut : JSUT basic5000 labels from sarulab-speech/jsut-label, downloaded at run time
  ita  : ITA corpus (mmorise/ita-corpus, public domain, 424 sentences, pronunciation only), downloaded at run time
         (not redistributed). See docs/BENCHMARKS.md for the license.

  PYTHONPATH=src python benchmarks/eval_accuracy.py --out benchmarks/results [--quick] [--datasets hard,jsut]
"""

from __future__ import annotations

import argparse
import json
import sys
import tempfile
from pathlib import Path
from typing import Any

if __package__:
    from . import _common as C
    from . import datasets as D
else:
    import _common as C
    import datasets as D

WORKER = str(Path(__file__).resolve().parent / "_worker.py")

SYSTEMS: dict[str, dict[str, Any]] = {
    "pymecari:prons_pitch": {"backend": "pymecari", "model": "prons_pitch", "accent": True},
    "pymecari:prons": {"backend": "pymecari", "model": "prons", "accent": False},
    "pyopenjtalk": {"backend": "pyopenjtalk", "accent": True},
    "pyopenjtalk-plus": {"backend": "pyopenjtalk-plus", "accent": True},
}


# ---------------------------------------------------------------------------
# Scoring
# ---------------------------------------------------------------------------


def _accent_struct(phrases: list[dict[str, Any]]) -> tuple[list[str], set[int], set[int], set[int]]:
    """Flatten phrases to (moras, boundary positions, nucleus positions, phrase-final nucleus positions)."""
    moras: list[str] = []
    bounds: set[int] = set()
    nuclei: set[int] = set()
    final_nuclei: set[int] = set()
    for ph in phrases:
        ms = [C.normalize_pron(m) or m for m in ph["moras"]]
        if not ms:
            continue
        start = len(moras)
        if start > 0:
            bounds.add(start)
        acc = ph.get("accent")
        if acc and 0 < acc <= len(ms):
            pos = start + acc - 1
            nuclei.add(pos)
            if acc == len(ms):
                final_nuclei.add(pos)
        moras.extend(ms)
    return moras, bounds, nuclei, final_nuclei


class PRF:
    def __init__(self) -> None:
        self.tp = self.n_hyp = self.n_ref = 0

    def add(self, ref: set[int], hyp_mapped: set[int], n_hyp: int) -> None:
        self.tp += len(ref & hyp_mapped)
        self.n_hyp += n_hyp
        self.n_ref += len(ref)

    def result(self) -> dict[str, Any]:
        p = self.tp / self.n_hyp if self.n_hyp else None
        r = self.tp / self.n_ref if self.n_ref else None
        f = 2 * p * r / (p + r) if p and r else (0.0 if p is not None and r is not None else None)
        return {"precision": p, "recall": r, "f1": f, "tp": self.tp, "n_hyp": self.n_hyp, "n_ref": self.n_ref}


def score(refs: list[dict[str, Any]], preds: dict[str, dict[str, Any]], with_accent: bool) -> dict[str, Any]:
    out: dict[str, Any] = {}
    errors = sum(1 for r in refs if "error" in preds.get(r["id"], {"error": "missing"}))
    out["n"] = len(refs)
    out["prediction_errors"] = errors
    mismatched_ids: list[str] = []
    examples: list[dict[str, str]] = []
    for mode in ("strict", "loose"):
        exact = 0
        dist = 0
        ref_moras = 0
        for r in refs:
            p = preds.get(r["id"], {})
            ref = C.split_moras(C.normalize_pron(r["pron"], mode))
            hyp = C.split_moras(C.normalize_pron(p.get("pron", ""), mode))
            d, _ = C.edit_alignment(ref, hyp)
            dist += d
            ref_moras += len(ref)
            if d == 0:
                exact += 1
            elif mode == "strict":
                mismatched_ids.append(r["id"])
                if len(examples) < 400:
                    examples.append({"id": r["id"], "text": r["text"], "ref": "".join(ref), "hyp": "".join(hyp)})
        out[f"pron_{mode}"] = {
            "sentence_exact": exact / len(refs) if refs else None,
            "exact_count": exact,
            "mora_error_rate": dist / ref_moras if ref_moras else None,
            "mora_edits": dist,
            "ref_moras": ref_moras,
        }
    # Set comparisons require every ID even when example text is truncated.
    out["pron_mismatch_ids"] = mismatched_ids
    out["pron_mismatches"] = examples
    if not with_accent:
        return out

    acc_refs = [r for r in refs if r.get("phrases")]
    for subset in ("all", "pron_match"):
        res: dict[str, Any] = {}
        bnd = PRF()
        nuc = {"distinguish": PRF(), "odaka_as_heiban": PRF()}
        phrase_total = phrase_exact = phrase_exact_oh = 0
        n_sent = 0
        for r in acc_refs:
            p = preds.get(r["id"], {})
            if "phrases" not in p:
                continue
            rm, rb, rn, rf = _accent_struct(r["phrases"])
            hm, hb, hn, hf = _accent_struct(p["phrases"])
            if subset == "pron_match" and rm != hm:
                continue
            n_sent += 1
            _, pairs = C.edit_alignment(rm, hm)
            h2r = {j: i for i, j in pairs if i is not None and j is not None}
            mapb = {h2r[j] for j in hb if j in h2r}
            bnd.add(rb, mapb, len(hb))
            nuc["distinguish"].add(rn, {h2r[j] for j in hn if j in h2r}, len(hn))
            nuc["odaka_as_heiban"].add(rn - rf, {h2r[j] for j in hn - hf if j in h2r}, len(hn - hf))
            # Phrase-level: reference phrase with identical span and accent type in the hypothesis.
            rspans = _spans(r["phrases"])
            hspans = {}
            for (s, e, a) in _spans(p["phrases"]):
                if s in h2r and (e - 1) in h2r:
                    hspans[(h2r[s], h2r[e - 1] + 1)] = (a, 0 if a == e - s else a)
            for (s, e, a) in rspans:
                phrase_total += 1
                h = hspans.get((s, e))
                if h is not None and h[0] == a:
                    phrase_exact += 1
                if h is not None and h[1] == (0 if a == e - s else a):
                    phrase_exact_oh += 1
        res["sentences"] = n_sent
        res["boundary"] = bnd.result()
        res["nucleus_distinguish"] = nuc["distinguish"].result()
        res["nucleus_odaka_as_heiban"] = nuc["odaka_as_heiban"].result()
        res["phrase_span_and_type_accuracy"] = phrase_exact / phrase_total if phrase_total else None
        res["phrase_span_and_type_accuracy_odaka_as_heiban"] = (
            phrase_exact_oh / phrase_total if phrase_total else None)
        res["phrases"] = phrase_total
        out[f"accent_{subset}"] = res
    out["accent_ref_sentences"] = len(acc_refs)
    return out


def _spans(phrases: list[dict[str, Any]]) -> list[tuple[int, int, int]]:
    spans = []
    pos = 0
    for ph in phrases:
        n = len(ph["moras"])
        if n == 0:
            continue
        spans.append((pos, pos + n, ph.get("accent") or 0))
        pos += n
    return spans


# ---------------------------------------------------------------------------
# Driver
# ---------------------------------------------------------------------------


def run(out_dir: Path, *, quick: bool = False, datasets: list[str] | None = None, systems: list[str] | None = None,
        venv_base: Path = C.DEFAULT_VENV_BASE, install: bool = True, python: str | None = None,
        pythonpath: str | None = "auto", jsut_dir: Path | None = None) -> dict[str, Any]:
    datasets = datasets or ["hard", "jsut"]
    systems = systems or list(SYSTEMS)
    python = python or sys.executable
    if pythonpath == "auto":
        pythonpath = C.default_pymecari_pythonpath()
    tmp = Path(tempfile.mkdtemp(prefix="pymecari-eval-"))

    result: dict[str, Any] = {"benchmark": "eval_accuracy", "environment": C.environment_info(),
                              "settings": {"quick": quick, "systems": systems, "datasets": datasets},
                              "datasets": {}}
    loaded: dict[str, list[dict[str, Any]]] = {}
    for ds in datasets:
        try:
            items, meta = D.load(ds, quick=quick, jsut_dir=jsut_dir)
            loaded[ds] = items
            result["datasets"][ds] = {"meta": meta, "systems": {}}
        except Exception as e:
            result["datasets"][ds] = {"error": f"{type(e).__name__}: {e}"}
            print(f"[eval_accuracy] dataset {ds}: {e}", file=sys.stderr)

    interp: dict[str, tuple[str, dict[str, str]]] = {}
    for sname in systems:
        b = SYSTEMS[sname]["backend"]
        if b == "pymecari":
            interp[sname] = (python, C.pymecari_env(pythonpath))
        else:
            try:
                interp[sname] = (str(C.ensure_ojt_venv(b, venv_base, install=install)), {})
            except Exception as e:
                for ds in loaded:
                    result["datasets"][ds]["systems"][sname] = {"error": f"{type(e).__name__}: {e}"}

    for ds, items in loaded.items():
        inp = tmp / f"{ds}.jsonl"
        with open(inp, "w", encoding="utf-8") as f:
            for it in items:
                f.write(json.dumps({"id": it["id"], "text": it["text"]}, ensure_ascii=False) + "\n")
        for sname in systems:
            if sname not in interp:
                continue
            spec = SYSTEMS[sname]
            py, env = interp[sname]
            outp = tmp / f"{ds}.{sname.replace(':', '_')}.jsonl"
            cmd = [py, WORKER, "predict", "--backend", spec["backend"], "--inp", str(inp), "--out", str(outp)]
            if spec.get("model"):
                cmd += ["--model", spec["model"]]
            w = C.run_worker(cmd, env=env)
            if not w.get("ok"):
                result["datasets"][ds]["systems"][sname] = {"error": w.get("error"), "stderr_tail": w.get("stderr_tail")}
                print(f"[eval_accuracy] {ds}/{sname}: failed: {w.get('error')}", file=sys.stderr)
                continue
            preds = {}
            with open(outp, encoding="utf-8") as f:
                for line in f:
                    d = json.loads(line)
                    preds[d["id"]] = d
            sc = score(items, preds, with_accent=spec["accent"])
            sc["describe"] = w.get("describe")
            sc["mora_count_mismatch"] = sum(1 for d in preds.values() if d.get("mora_count_mismatch"))
            result["datasets"][ds]["systems"][sname] = sc
            print(f"[eval_accuracy] {ds}/{sname}: exact={sc['pron_strict']['sentence_exact']:.4f} "
                  f"MER={sc['pron_strict']['mora_error_rate']:.4f}", file=sys.stderr)
            # Keep raw predictions next to the results for inspection.
            out_dir.mkdir(parents=True, exist_ok=True)
            (out_dir / "predictions").mkdir(exist_ok=True)
            (out_dir / "predictions" / outp.name).write_bytes(outp.read_bytes())

    out_dir.mkdir(parents=True, exist_ok=True)
    C.write_json(out_dir / "eval_accuracy.json", result)
    (out_dir / "eval_accuracy.md").write_text(to_markdown(result), encoding="utf-8")
    return result


def _pct(v: Any) -> str:
    return "-" if v is None else f"{v * 100:.2f}"


def to_markdown(res: dict[str, Any]) -> str:
    lines = ["## 精度評価", ""]
    for ds, d in res["datasets"].items():
        if "error" in d:
            lines += [f"### {ds}", "", f"読み込みに失敗: {d['error']}", ""]
            continue
        meta = d["meta"]
        lines += [f"### {meta.get('title', ds)}", "",
                  f"- 文数: {meta.get('n')}、アクセント正解付き: {meta.get('n_accent')}",
                  f"- 出典: {meta.get('source')}", ""]
        rows = []
        for sname, sc in d["systems"].items():
            if "error" in sc:
                rows.append([sname, "失敗", "-", "-", "-"])
                continue
            rows.append([sname, _pct(sc["pron_strict"]["sentence_exact"]), _pct(sc["pron_strict"]["mora_error_rate"]),
                         _pct(sc["pron_loose"]["sentence_exact"]), _pct(sc["pron_loose"]["mora_error_rate"])])
        lines += ["読み（発音）", "",
                  C.md_table(["システム", "文完全一致 % (strict)", "モーラ誤り率 % (strict)",
                              "文完全一致 % (loose)", "モーラ誤り率 % (loose)"], rows), ""]
        if meta.get("n_accent"):
            for subset, title in (("all", "全文（モーラ整列あり）"), ("pron_match", "読みが一致した文のみ")):
                rows = []
                for sname, sc in d["systems"].items():
                    a = sc.get(f"accent_{subset}")
                    if not a:
                        continue
                    b, n1, n2 = a["boundary"], a["nucleus_distinguish"], a["nucleus_odaka_as_heiban"]
                    rows.append([sname, a["sentences"],
                                 f"{_pct(b['precision'])} / {_pct(b['recall'])} / {_pct(b['f1'])}",
                                 f"{_pct(n1['precision'])} / {_pct(n1['recall'])} / {_pct(n1['f1'])}",
                                 f"{_pct(n2['precision'])} / {_pct(n2['recall'])} / {_pct(n2['f1'])}",
                                 f"{_pct(a['phrase_span_and_type_accuracy'])} / "
                                 f"{_pct(a['phrase_span_and_type_accuracy_odaka_as_heiban'])}"])
                if rows:
                    lines += [f"アクセント: {title}（P / R / F1 %）", "",
                              C.md_table(["システム", "文数", "句境界", "核（尾高と平板を区別）",
                                          "核（句末核を平板と同一視）",
                                          "句単位の一致率 %（区別 / 同一視）"], rows), ""]
    return "\n".join(lines)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", type=Path, default=C.BENCH_DIR / "results")
    ap.add_argument("--quick", action="store_true")
    ap.add_argument("--datasets", default="hard,jsut")
    ap.add_argument("--systems", default=",".join(SYSTEMS))
    ap.add_argument("--venv-base", type=Path, default=C.DEFAULT_VENV_BASE)
    ap.add_argument("--no-install", action="store_true")
    ap.add_argument("--python")
    ap.add_argument("--pythonpath", default="auto")
    ap.add_argument("--jsut-dir", type=Path, help="local jsut-label checkout (skips the download)")
    a = ap.parse_args()
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    res = run(a.out, quick=a.quick, datasets=a.datasets.split(","), systems=a.systems.split(","),
              venv_base=a.venv_base, install=not a.no_install, python=a.python,
              pythonpath=a.pythonpath or None, jsut_dir=a.jsut_dir)
    print(to_markdown(res))


if __name__ == "__main__":
    main()
