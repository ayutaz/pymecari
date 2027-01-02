"""Paired, offline Python CPU comparison. Write only aggregates, never sentences.

The CI workflow pins the benchmark inputs, upstream scorer and both models.
Only first choices are used. Convert kana to the scorer's representation after
timing. chibi-yomi read_tokens skips its downstream speech synthesis features.
"""

import json
import os
import platform
from pathlib import Path
from statistics import median
from time import perf_counter_ns

import chibi_yomi
import torch
from chibi_yomi import evaluate as scoring
from chibi_yomi.prepare.evalsets import jsut

import pymecari

JSUT_SIZE, JKYB_SIZE = 1000, 13536
BATCH = 64
KATAKANA = {v: v + 96 for v in range(0x3041, 0x3097)}


def tokens(result):
    parts = []
    for phrase in result.accent_phrases:
        seq = list(phrase.moras)
        if phrase.accent_type:
            seq.insert(phrase.accent_type, "'")
        parts.append("".join(seq).translate(KATAKANA))
    return "/".join(parts)


def parse(text):
    return scoring.analysis_of(text) if text else None


def score_jsut(rows, outputs):
    gold = [scoring.jsut_analysis(r["symbols"]) for r in rows]
    scored = {k: [parse(o) for o in values] for k, values in outputs.items()}
    right = {
        k: {i for i, x in enumerate(a) if scoring.same_reading(x, gold[i])}
        for k, a in scored.items()
    }
    common = set.intersection(*right.values())
    spans = []
    for i in common:
        shared = set(scoring.phrases(gold[i]))
        for values in scored.values():
            shared.intersection_update(scoring.phrases(values[i]))
        spans.extend((i, a, b) for a, b in shared)
    assert spans
    return {
        "rows": len(gold),
        "correct": {k: len(v) for k, v in right.items()},
        "strict": {
            k: sum(x is not None and x.moras == g.moras for x, g in zip(v, gold, strict=True))
            for k, v in scored.items()
        },
        "common_sentences": len(common),
        "common_phrases": len(spans),
        "correct_phrases": {
            k: sum(a[i].pitch[s:t] == gold[i].pitch[s:t] for i, s, t in spans)
            for k, a in scored.items()
        },
        "unreadable": {k: v.count(None) for k, v in scored.items()},
        "upstream_table": scoring.jsut_table(rows, outputs),
    }


def score_jkyb(rows, outputs):
    report = {"rows": len(rows)}
    for k, values in outputs.items():
        analyses = [parse(o) for o in values]
        report[k] = {
            "correct": sum(
                scoring.jkyb_right(scoring.normalized(a.moras) if a else [], r)
                for a, r in zip(analyses, rows, strict=True)
            ),
            "unreadable": analyses.count(None),
        }
    report["upstream_table"] = scoring.jkyb_table(rows, outputs)
    return report


def measure(texts, single, batch):
    for key in single:
        for text in texts[:20]:
            single[key](text)
        batch[key](texts[:BATCH])
    runs = []
    for order in (list(single), list(reversed(single)), list(single), list(reversed(single))):
        for key in order:
            times = []
            for text in texts:
                start = perf_counter_ns()
                single[key](text)
                times.append((perf_counter_ns() - start) / 1e6)
            start = perf_counter_ns()
            for offset in range(0, len(texts), BATCH):
                part = texts[offset : offset + BATCH]
                if len(batch[key](part)) != len(part):
                    raise RuntimeError("Missing batch results")
            rate = len(texts) * 1e9 / (perf_counter_ns() - start)
            runs.append(
                {
                    "engine": key,
                    "serial_rows_s": len(times)*1000/sum(times),
                    "p50_ms": median(times),
                    "p95_ms": sorted(times)[949],
                    "batch_rows_s": rate,
                }
            )
    return runs


def main():
    os.sched_setaffinity(0, {min(os.sched_getaffinity(0))})
    torch.set_num_threads(1)
    torch.set_num_interop_threads(1)
    js, _ = jsut(".")
    jk = [json.loads(line) for line in Path("jkyb.jsonl").read_text(encoding="utf8").splitlines()]
    assert len(js) == JSUT_SIZE
    assert len(jk) == JKYB_SIZE
    meta = {
        "cpu": next(
            line.split(":", 1)[1].strip()
            for line in Path("/proc/cpuinfo").read_text().splitlines()
            if line.startswith("model name")
        ),
        "platform": platform.platform(),
        "python": platform.python_version(),
        "torch": torch.__version__,
        "pymecari": pymecari.__version__,
        "sha": os.environ.get("GITHUB_SHA"),
        "threads": 1,
        "batch": BATCH,
    }
    ch = chibi_yomi.load("model", device="cpu")
    ch.set_dictionary(chibi_yomi.WORDS)
    with pymecari.Analyzer("prons_pitch", offline=True) as me:
        single = {"pymecari": me.analyze, "chibi": lambda t: ch.read_tokens([t])[0]}
        batch = {
            "pymecari": lambda ts: me.analyze_batch(ts, num_threads=1),
            "chibi": ch.read_tokens,
        }
        for name, rows, score in (("jsut", js, score_jsut), ("jkyb", jk, score_jkyb)):
            texts = [r["text"] for r in rows]
            preds = {"pymecari": [], "chibi": []}
            missing = 0
            for offset in range(0, len(texts), BATCH):
                part = texts[offset : offset + BATCH]
                m = batch["pymecari"](part)
                c = batch["chibi"](part)
                assert len(m) == len(c) == len(part)
                missing += sum(
                    phrase.accent_type is None for item in m for phrase in item.accent_phrases
                )
                preds["pymecari"].extend(tokens(item) for item in m)
                preds["chibi"].extend(item[1] for item in c)
            meta[name] = score(rows, preds)
            meta[name]["missing_accent_phrases_pymecari"] = missing
            print(name, meta[name])
        meta["timings"] = measure([r["text"] for r in js], single, batch)
        print(meta["timings"])
    Path("paired.json").write_text(
        json.dumps(meta, indent=2, ensure_ascii=False) + "\n", encoding="utf8"
    )


if __name__ == "__main__":
    main()
