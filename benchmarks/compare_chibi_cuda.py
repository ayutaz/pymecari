"""Evaluate the pinned chibi-yomi Python reader on one CUDA device.

Use the input URLs and hashes of compare-chibi.yml. The environment must
provide chibi_yomi, torch, the JSUT label tree, jkyb.jsonl and model/.
Only aggregate results are written.
"""

import json
import platform
from pathlib import Path
from statistics import median
from time import perf_counter_ns

import chibi_yomi
import torch
from chibi_yomi import evaluate as scorer
from chibi_yomi.prepare.evalsets import jsut

BATCH = 64
JSUT_SIZE = 1000
JKYB_SIZE = 13536


def measure(reader, texts):
    for text in texts[:20]:
        reader.read_tokens([text])
    reader.read_tokens(texts[:BATCH])
    runs = []
    for _ in range(4):
        times = []
        torch.cuda.synchronize()
        for t in texts:
            start = perf_counter_ns()
            reader.read_tokens([t])
            torch.cuda.synchronize()
            times.append((perf_counter_ns() - start) / 1e6)
        start = perf_counter_ns()
        for i in range(0, len(texts), BATCH):
            ts = texts[i : i + BATCH]
            assert len(reader.read_tokens(ts)) == len(ts)
        torch.cuda.synchronize()
        runs.append(
            {
                "p50_ms": median(times),
                "p95_ms": sorted(times)[949],
                "batch_rows_s": len(texts) * 1e9 / (perf_counter_ns() - start),
            }
        )
    return runs


def evaluate():
    torch.set_num_threads(1)
    torch.set_num_interop_threads(1)
    js, _ = jsut(".")
    jk = [json.loads(line) for line in Path("jkyb.jsonl").read_text(encoding="utf8").splitlines()]
    assert len(js) == JSUT_SIZE
    assert len(jk) == JKYB_SIZE
    reader = chibi_yomi.load("model", device="cuda")
    reader.set_dictionary(chibi_yomi.WORDS)
    assert next(reader.model.parameters()).is_cuda
    info = {
        "gpu": torch.cuda.get_device_name(0),
        "torch": str(torch.__version__),
        "cuda": torch.version.cuda,
        "python": platform.python_version(),
        "cpu": next(
            line.split(":", 1)[1].strip()
            for line in Path("/proc/cpuinfo").read_text().splitlines()
            if line.startswith("model name")
        ),
        "os": platform.system(),
        "batch": BATCH,
        "threads": 1,
        "dtype": str(next(reader.model.parameters()).dtype),
    }
    for name, rows in (("jsut", js), ("jkyb", jk)):
        print("PHASE " + name, flush=True)
        out = reader.read_tokens([r["text"] for r in rows], batch=BATCH)
        analyses = [scorer.analysis_of(x[1]) if x[1] else None for x in out]
        if name == "jsut":
            ok = sum(
                scorer.same_reading(x, scorer.jsut_analysis(r["symbols"]))
                for x, r in zip(analyses, rows, strict=True)
            )
        else:
            ok = sum(
                scorer.jkyb_right(scorer.normalized(x.moras) if x else [], r)
                for x, r in zip(analyses, rows, strict=True)
            )
        info[name] = {"correct": ok, "rows": len(rows), "unreadable": analyses.count(None)}
    print("PHASE latency", flush=True)
    info["timings"] = measure(reader, [r["text"] for r in js])
    return info


if __name__ == "__main__":
    summary = json.dumps(evaluate(), separators=(",", ":"))
    for offset in range(0, len(summary), 192):
        print(f"GPU_PART{offset} {summary[offset : offset + 192]}", flush=True)
    print("END_GPU", flush=True)
