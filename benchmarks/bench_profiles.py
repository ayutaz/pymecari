"""Linux CPU measurements on the installed candidate, including mixed cache reuse."""

import hashlib
import json
import platform
import resource
from contextlib import ExitStack
from time import perf_counter

from pymecari import Analyzer, ContextDictionary, ContextRule
from pymecari._cpu import cpu_report
from pymecari._memory import memory_report
from pymecari.profiles import inspect_rules


SIZE = 10_000


def main():
    results = {
        "system": platform.platform(),
        "processor": platform.processor(),
        "python": platform.python_version(),
        "cpu": cpu_report(),
        "memory": memory_report(),
    }
    loaded = {}
    with ExitStack() as stack:
        for name in ("prons_pitch", "readings_pitch", "prons", "readings"):
            start = perf_counter()
            analyzer = stack.enter_context(Analyzer(name, offline=True))
            ready = perf_counter()
            analyzer.analyze("朝の空気は冷たい。")
            loaded[name] = {
                "load": ready - start,
                "first": perf_counter() - ready,
                "process_peak_kib": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
            }
    results["models"] = loaded
    start = perf_counter()
    rules = ContextDictionary(
        [ContextRule(f"X{i:05}", "えっくす") for i in range(SIZE)] + [ContextRule("X09999", "ばつ")]
    )
    built = perf_counter()
    issues = inspect_rules(rules)["issues"]
    inspected = perf_counter()
    text = "".join(f"X{i:05}。" for i in range(SIZE))
    matches = rules.explain(text)
    if len(matches) != SIZE or matches[-1].override is not None or len(issues) != 1:
        raise ValueError("unexpected dictionary coverage or conflict resolution")
    results["dictionary"] = {
        "compile": built - start,
        "inspect": inspected - built,
        "lookup": perf_counter() - inspected,
        "characters": len(text),
    }
    with Analyzer("prons_pitch", offline=True) as analyzer:
        for unique in (1, 100, 1000):
            texts = [f"商品番号は{i % unique}です。" for i in range(1000)]
            start = perf_counter()
            expected = analyzer.reading_batch(texts, num_threads=1)
            baseline = perf_counter()
            keys = list(dict.fromkeys(texts))
            table = dict(zip(keys, analyzer.reading_batch(keys, num_threads=1), strict=True))
            actual = [table[t] for t in texts]
            elapsed = perf_counter() - baseline
            if expected != actual:
                raise ValueError("duplicate expansion changed output")
            results[f"unique_{unique}"] = {
                "baseline": baseline - start,
                "deduplicated": elapsed,
                "sha256": hashlib.sha256(json.dumps(actual).encode()).hexdigest(),
            }
    print(json.dumps(results, indent=2))


if __name__ == "__main__":
    main()
