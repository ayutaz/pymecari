"""Verify native Analyzer fork/spawn lifecycle on a built POSIX runtime.

This is an opt-in integration probe. It requires a local native library and a
model path, and deliberately uses no pytest fixtures or downloaded assets.
"""

from __future__ import annotations

import argparse
import multiprocessing as mp
import os
from pathlib import Path
from typing import Any

from pymecari import Analyzer

_INHERITED: Analyzer | None = None


def _result_summary(result: Any) -> dict[str, Any]:
    data = result.to_dict()
    return {"pron": data.get("pron"), "text": data.get("text")}


def _inherited_child(queue: Any) -> None:
    try:
        assert _INHERITED is not None
        queue.put(("accepted", _result_summary(_INHERITED.analyze("東京"))))
    except BaseException as exc:
        queue.put(("error", type(exc).__name__, str(exc)))


def _fresh_child(model: str, queue: Any) -> None:
    try:
        with Analyzer(model_path=model, offline=True) as analyzer:
            queue.put(("ok", _result_summary(analyzer.analyze("東京"))))
    except BaseException as exc:
        queue.put(("error", type(exc).__name__, str(exc)))


def _run_child(ctx: Any, target: Any, args: tuple[Any, ...], timeout: float) -> Any:
    queue = ctx.Queue()
    process = ctx.Process(target=target, args=(*args, queue))
    process.start()
    process.join(timeout)
    if process.is_alive():
        process.kill()
        process.join(5)
        raise RuntimeError(f"{ctx.get_start_method()} child exceeded {timeout:g}s")
    if process.exitcode != 0:
        raise RuntimeError(f"{ctx.get_start_method()} child exited with {process.exitcode}")
    return queue.get(timeout=3)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", required=True, type=Path)
    parser.add_argument("--timeout", type=float, default=20.0)
    args = parser.parse_args()
    if os.name == "nt":
        raise SystemExit("this probe requires POSIX fork support")
    if not args.model.is_file():
        raise SystemExit(f"model not found: {args.model}")

    global _INHERITED  # noqa: PLW0603
    _INHERITED = Analyzer(model_path=args.model, offline=True)
    print(f"parent={_result_summary(_INHERITED.analyze('東京'))}")
    warmed = _INHERITED.analyze_batch(["東京", "大阪", "京都", "奈良"], num_threads=4)
    print(f"parent_batch={[_result_summary(item) for item in warmed]}")
    inherited = _run_child(mp.get_context("fork"), _inherited_child, (), args.timeout)
    fresh_fork = _run_child(mp.get_context("fork"), _fresh_child, (str(args.model),), args.timeout)
    fresh_spawn = _run_child(
        mp.get_context("spawn"), _fresh_child, (str(args.model),), args.timeout
    )
    print(f"fork_inherited={inherited}")
    print(f"fork_fresh={fresh_fork}")
    print(f"spawn_fresh={fresh_spawn}")
    _INHERITED.close()
    if inherited[0] != "error" or inherited[1] != "PymecariError":
        return 1
    if fresh_fork[0] != "ok" or fresh_spawn[0] != "ok":
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
