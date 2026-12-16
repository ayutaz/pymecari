"""Install-and-inference check for one environment; prints one JSON line.

Run by in_container.sh after installing a wheel; needs the models in the cache
(PYMECARI_CACHE_DIR) and works offline. Exit status 0 means every check passed:

* the expected pronunciation of a fixed sentence (prons_pitch),
* analyze_batch / analyze_iter / reading_batch equal per-text analyze(),
* the fast path equals the original JSON path (internal switch ``_fast``),
* 8 Python threads sharing one Analyzer get the same results (free-threaded builds too).
"""

from __future__ import annotations

import json
import platform
import sys
import threading
import time

import pymecari
from pymecari import Analyzer, _native

TEXTS = [
    "今日はいい天気です。",
    "東京都千代田区丸の内1-1-1",
    "Pythonでmecariを使う😀",
    "",
    "㈱ＡＢＣの½は㍻ｶﾞｷﾞ",
] * 8


def os_release() -> str:
    try:
        with open("/etc/os-release", encoding="utf-8") as f:
            pairs = dict(line.rstrip().split("=", 1) for line in f if "=" in line)
        return pairs.get("PRETTY_NAME", "").strip('"')
    except OSError:
        return platform.platform()


def check(model: str, expect: str | None) -> dict[str, object]:
    t0 = time.perf_counter()
    a = Analyzer(model)
    res: dict[str, object] = {"init_s": round(time.perf_counter() - t0, 3)}
    single = [a.analyze(t) for t in TEXTS]
    res["pron"] = single[0].pron
    res["batch_eq"] = a.analyze_batch(TEXTS, num_threads=4) == single
    res["iter_eq"] = list(a.analyze_iter(iter(TEXTS), num_threads=3, batch_size=7)) == single
    res["pron_eq"] = a.reading_batch(TEXTS, num_threads=2) == [r.pron for r in single]
    a._fast = False  # type: ignore[attr-defined]
    res["legacy_eq"] = [a.analyze(t) for t in TEXTS] == single
    a._fast = True  # type: ignore[attr-defined]
    if expect is not None:
        res["expected_pron"] = single[0].pron == expect
    errors: list[str] = []

    def worker() -> None:
        try:
            for _ in range(5):
                if [a.analyze(t) for t in TEXTS[:10]] != single[:10]:
                    errors.append("mismatch")
        except Exception as exc:
            errors.append(repr(exc))

    threads = [threading.Thread(target=worker) for _ in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    res["threads_ok"] = not errors
    res["model_file"] = (a.model_info.path or "").rsplit("/", 1)[-1]
    a.close()
    return res


def main() -> int:
    info = _native.build_info()
    out: dict[str, object] = {
        "python": sys.version.split()[0],
        "impl": platform.python_implementation(),
        "gil_enabled": getattr(sys, "_is_gil_enabled", lambda: True)(),
        "machine": platform.machine(),
        "libc": "-".join(platform.libc_ver()),
        "os_release": os_release(),
        "pymecari": pymecari.__version__,
        "native": {k: info.get(k) for k in ("compiler", "cxx_stdlib", "pymecari_native_version")},
        "abi_minor": _native.abi_minor_version(),
    }
    ok = True
    for model, expect in (("prons_pitch", "きょーわいーてんきです"), ("readings", None)):
        res = check(model, expect)
        checks = [v for k, v in res.items() if k.endswith(("_eq", "_ok")) or k == "expected_pron"]
        ok = ok and all(checks)
        out[model] = res
    out["ok"] = ok
    print(json.dumps(out, ensure_ascii=False))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
