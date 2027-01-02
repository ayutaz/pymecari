"""Optional CPU baselines, measured on the same host as compare_chibi.py.

Yomogi supplies spellings, so only its JKYB target scores are comparable.
The Open JTalk packages use the same import name. Run them in separate
processes with the upstream package installed in a separate target.
"""

import argparse
import importlib.metadata
import json
import os
import re
from pathlib import Path
from statistics import median

import torch
from chibi_yomi import evaluate as scorer
from chibi_yomi.prepare.evalsets import jsut
from compare_chibi import BATCH, JKYB_SIZE, JSUT_SIZE, KATAKANA, measure, score_jkyb

import pymecari

KANA = re.compile(r"[^ァ-ヺー]")


def reader(name):
    if name == "haqumei":
        from haqumei import Haqumei  # noqa: PLC0415

        return Haqumei().g2k
    if name == "yomogi":
        from yomogi import Yomogi  # noqa: PLC0415

        return Yomogi().read
    import pyopenjtalk  # noqa: PLC0415

    isolated = Path(pyopenjtalk.__file__).resolve().is_relative_to(Path("original").resolve())
    if (name == "pyopenjtalk") != isolated:
        raise RuntimeError("Wrong Open JTalk distribution")
    return lambda text: pyopenjtalk.g2p(text, kana=True)


def plain(s):
    return KANA.sub("", s.translate(KATAKANA))


def run(name, js, jk):
    read = reader(name)
    texts = [r["text"] for r in js]
    out = {"version": importlib.metadata.version(name)}
    if name != "yomogi":
        values = [scorer.analysis_of(plain(read(t))) for t in texts]
        out["jsut"] = {
            "correct": sum(
                scorer.same_reading(x, scorer.jsut_analysis(r["symbols"]))
                for x, r in zip(values, js, strict=True)
            ),
            "strict": sum(
                x is not None and x.moras == scorer.jsut_analysis(r["symbols"]).moras
                for x, r in zip(values, js, strict=True)
            ),
            "unreadable": values.count(None),
        }
    out["jkyb"] = score_jkyb(jk, {name: [plain(read(r["text"])) for r in jk]})
    out["timings"] = measure(texts, {name: read}, {name: lambda ts: [read(t) for t in ts]})
    return out


def scaling(js, cpus):
    from time import perf_counter_ns  # noqa: PLC0415

    available = sorted(cpus)
    texts = [r["text"] for r in js]
    report = {}
    expected = None
    with pymecari.Analyzer("prons_pitch", offline=True) as model:
        for n in sorted({1, min(2, len(available)), min(4, len(available))}):
            os.sched_setaffinity(0, set(available[:n]))
            model.analyze_batch(texts[:BATCH], num_threads=n)
            rates = []
            for _ in range(4):
                start = perf_counter_ns()
                results = []
                for i in range(0, len(texts), BATCH):
                    results.extend(model.analyze_batch(texts[i : i + BATCH], num_threads=n))
                rates.append(len(texts) * 1e9 / (perf_counter_ns() - start))
                if expected is None:
                    expected = results
                assert results == expected
            report[n] = {"rates": rates, "median": median(rates)}
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "name", choices=["pyopenjtalk", "pyopenjtalk-plus", "haqumei", "yomogi", "scaling"]
    )
    name = parser.parse_args().name
    cpus = os.sched_getaffinity(0)
    os.sched_setaffinity(0, {min(cpus)})
    torch.set_num_threads(1)
    torch.set_num_interop_threads(1)
    js, _ = jsut(".")
    jk = [json.loads(line) for line in Path("jkyb.jsonl").read_text(encoding="utf8").splitlines()]
    assert len(js) == JSUT_SIZE
    assert len(jk) == JKYB_SIZE
    data = scaling(js, cpus) if name == "scaling" else run(name, js, jk)
    output = Path("reports") / (name + ".json")
    output.parent.mkdir(exist_ok=True)
    output.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf8")
    print(name, data)


if __name__ == "__main__":
    main()
