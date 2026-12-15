"""Run every benchmark and write JSON + Markdown to --out.

  PYTHONPATH=src python benchmarks/run_all.py --out benchmarks/results [--quick] [--wheel dist/x.whl]

Outputs (in --out):
  bench_pymecari.json / .md      performance of the four pymecari models
  compare_openjtalk.json / .md   speed and memory vs pyopenjtalk / pyopenjtalk-plus
  eval_accuracy.json / .md       pronunciation and accent accuracy
  summary.json                   everything above in one file (the combined Markdown goes to stdout;
                                 CI concatenates the *.md files itself)

Exit status is non-zero when a requested part failed completely, so CI notices.
Use --skip to leave parts out (e.g. --skip compare,eval on runners without network).
"""

from __future__ import annotations

import argparse
import sys
import time
import traceback
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))

import _common as C  # noqa: E402
import bench_pymecari  # noqa: E402
import compare_openjtalk  # noqa: E402
import eval_accuracy  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--quick", action="store_true", help="smaller corpora and fewer repetitions (CI smoke)")
    ap.add_argument("--wheel", help="wheel path, for the wheel size")
    ap.add_argument("--skip", default="", help="comma-separated: bench,compare,eval")
    ap.add_argument("--datasets", default="hard,jsut")
    ap.add_argument("--python", help="interpreter that can import pymecari (default: this one)")
    ap.add_argument("--pythonpath", default="auto")
    ap.add_argument("--venv-base", type=Path, default=C.DEFAULT_VENV_BASE)
    ap.add_argument("--no-install", action="store_true", help="do not create pyopenjtalk venvs")
    a = ap.parse_args()
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")  # Markdown is Japanese
    skip = {s.strip() for s in a.skip.split(",") if s.strip()}
    pythonpath = a.pythonpath or None
    if not a.wheel:
        # CI downloads the wheel artifact to _wheel/ (see .github/workflows/benchmark.yml).
        found = sorted((C.REPO_ROOT / "_wheel").glob("*.whl"))
        if found:
            a.wheel = str(found[0])
    out: Path = a.out
    out.mkdir(parents=True, exist_ok=True)

    summary: dict[str, Any] = {"environment": C.environment_info(), "quick": a.quick, "parts": {}}
    md = ["# pymecari ベンチマーク結果", "",
          f"計測日時 (UTC): {summary['environment']['timestamp_utc']}", ""]
    failed: list[str] = []

    def part(name: str, fn, render) -> None:
        if name in skip:
            summary["parts"][name] = {"skipped": True}
            return
        t0 = time.perf_counter()
        try:
            res = fn()
            summary["parts"][name] = {"elapsed_s": time.perf_counter() - t0, "result": res}
            md.append(render(res))
            if _part_failed(name, res):
                failed.append(name)
        except Exception as e:
            summary["parts"][name] = {"error": f"{type(e).__name__}: {e}", "traceback": traceback.format_exc()}
            md.append(f"## {name}\n\n失敗: `{type(e).__name__}: {e}`\n")
            failed.append(name)

    part("bench", lambda: bench_pymecari.run(out, quick=a.quick, wheel=a.wheel, python=a.python,
                                             pythonpath=pythonpath), bench_pymecari.to_markdown)
    part("compare", lambda: compare_openjtalk.run(out, quick=a.quick, venv_base=a.venv_base,
                                                  install=not a.no_install, python=a.python,
                                                  pythonpath=pythonpath), compare_openjtalk.to_markdown)
    part("eval", lambda: eval_accuracy.run(out, quick=a.quick, datasets=a.datasets.split(","),
                                           venv_base=a.venv_base, install=not a.no_install, python=a.python,
                                           pythonpath=pythonpath), eval_accuracy.to_markdown)

    summary["failed_parts"] = failed
    C.write_json(out / "summary.json", summary)
    if failed:
        md.append(f"**失敗した項目**: {', '.join(failed)}\n")
    print("\n".join(md))
    return 1 if failed else 0


def _part_failed(name: str, res: dict[str, Any]) -> bool:
    if res.get("error"):
        return True
    if name == "bench":
        return not any(e.get("run", {}).get("ok") for e in res.get("models", {}).values())
    if name == "compare":
        return not any(e.get("summary") for t in res.get("tasks", {}).values() for e in t.values())
    if name == "eval":
        return not any("pron_strict" in s for d in res.get("datasets", {}).values()
                       for s in d.get("systems", {}).values())
    return False


if __name__ == "__main__":
    sys.exit(main())
