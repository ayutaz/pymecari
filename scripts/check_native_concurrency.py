"""Integration probes for native lifecycle and concurrency.

Run from the isolated WSL checkout after building the native library.  This is
intentionally a standalone probe rather than a release test: every child has a
timeout and only the child created by the probe is terminated on timeout.
"""

from __future__ import annotations

import multiprocessing as mp
import os
import threading
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Any

from pymecari import Analyzer, PronAligner, TenjiConverter
from pymecari.errors import PymecariError

ROOT = Path(os.environ["PYMECARI_TEST_MODEL_DIR"])
ANALYZER_MODEL = ROOT / "mecari_prons_pitch.bin"
ALIGNER_MODEL = ROOT / "mecari_pron_aligner.bin"
TENJI_MODEL = ROOT / "mecari_tenji.bin"
WHITESPACE_MODEL = ROOT / "ja_tenji_whitespace.bin"
if not WHITESPACE_MODEL.exists():
    WHITESPACE_MODEL = Path(os.environ["PYMECARI_TENJI_MODEL_DIR"]) / "ja_tenji_whitespace.bin"


_INHERITED: Analyzer | None = None


def summary(result: Any) -> str:
    """Use UTF-8 hex so Windows console code pages cannot hide corruption."""
    return str(result.to_dict()["pron"]).encode("utf-8").hex()


def _child_fresh(model: str, queue: Any) -> None:
    try:
        with Analyzer(model_path=model, offline=True) as analyzer:
            queue.put(("ok", summary(analyzer.analyze("東京"))))
    except BaseException as exc:
        queue.put(("error", type(exc).__name__, str(exc)))


def _child_inherited(queue: Any) -> None:
    try:
        assert _INHERITED is not None
        queue.put(("accepted", summary(_INHERITED.analyze("東京"))))
    except BaseException as exc:
        queue.put(("error", type(exc).__name__, str(exc)))


def run_child(ctx: Any, target: Callable[..., None], args: tuple[Any, ...]) -> Any:
    queue = ctx.Queue()
    process = ctx.Process(target=target, args=(*args, queue))
    process.start()
    process.join(20)
    if process.is_alive():
        process.kill()
        process.join(5)
        raise RuntimeError(f"{ctx.get_start_method()} child timed out")
    if process.exitcode != 0:
        raise RuntimeError(f"{ctx.get_start_method()} child exit={process.exitcode}")
    return queue.get(timeout=3)


def close_race(
    factory: Callable[[], Any],
    call: Callable[[Any], Any],
    label: str,
    rounds: int = 3,
) -> dict[str, int]:
    completed = rejected = 0
    for _ in range(rounds):
        resource = factory()
        started = threading.Event()

        def work(started: threading.Event = started, resource: Any = resource) -> str:
            nonlocal completed, rejected
            started.set()
            try:
                for _ in range(80):
                    call(resource)
                return "completed"
            except PymecariError:
                return "rejected"

        with ThreadPoolExecutor(max_workers=8, thread_name_prefix=f"{label}-race") as pool:
            futures = [pool.submit(work) for _ in range(8)]
            if not started.wait(5):
                raise RuntimeError(f"{label}: worker did not start")
            time.sleep(0.01)
            resource.close()
            for future in as_completed(futures, timeout=20):
                result = future.result()
                if result == "completed":
                    completed += 1
                else:
                    rejected += 1
    return {"completed": completed, "rejected_after_close": rejected}


def concurrent_calls(factory: Callable[[], Any], call: Callable[[Any], Any], label: str) -> int:
    resource = factory()
    try:
        with ThreadPoolExecutor(max_workers=8, thread_name_prefix=label) as pool:
            futures = [pool.submit(call, resource) for _ in range(32)]
            return sum(1 for future in as_completed(futures, timeout=20) if future.result())
    finally:
        resource.close()


def subinterpreter_probe() -> str:
    try:
        import _xxsubinterpreters as sub  # noqa: PLC0415
    except ImportError:
        return "unavailable"
    interpreter = sub.create()
    result_path = Path(__file__).with_name(f"subinterpreter-result-{os.getpid()}.txt")
    result_path.unlink(missing_ok=True)
    code = f"""
from pymecari import Analyzer
from pathlib import Path as _Path
try:
    with Analyzer(model_path={str(ANALYZER_MODEL)!r}, offline=True) as _a:
        _r = _a.analyze('東京').to_dict()['pron']
        _Path({str(result_path)!r}).write_text('ok:' + bytes(str(_r), 'utf-8').hex())
except BaseException as _e:
    _Path({str(result_path)!r}).write_text('error:' + type(_e).__name__ + ':' + str(_e))
"""
    try:
        try:
            sub.run_string(interpreter, code)
        except BaseException as exc:
            return f"error:{type(exc).__name__}:{exc}"
        return result_path.read_text() if result_path.is_file() else "error:no-result"
    finally:
        sub.destroy(interpreter)
        result_path.unlink(missing_ok=True)


def main() -> None:
    global _INHERITED  # noqa: PLW0603
    _INHERITED = Analyzer(model_path=ANALYZER_MODEL, offline=True)
    if "fork" in mp.get_all_start_methods():
        print("fork_inherited", run_child(mp.get_context("fork"), _child_inherited, ()))
    else:
        print("fork_inherited unavailable")
    if "forkserver" in mp.get_all_start_methods():
        print(
            "forkserver_fresh",
            run_child(mp.get_context("forkserver"), _child_fresh, (str(ANALYZER_MODEL),)),
        )
    else:
        print("forkserver_fresh unavailable")
    print("spawn_fresh", run_child(mp.get_context("spawn"), _child_fresh, (str(ANALYZER_MODEL),)))
    _INHERITED.close()

    print(
        "analyzer_concurrent",
        concurrent_calls(
            lambda: Analyzer(model_path=ANALYZER_MODEL, offline=True),
            lambda resource: bool(resource.analyze("東京").to_dict()["pron"]),
            "analyzer",
        ),
    )
    print(
        "analyzer_close_race",
        close_race(
            lambda: Analyzer(model_path=ANALYZER_MODEL, offline=True),
            lambda resource: resource.analyze("東京" * 40),
            "analyzer",
        ),
    )
    print(
        "aligner_concurrent",
        concurrent_calls(
            lambda: PronAligner(model_path=ALIGNER_MODEL, offline=True),
            lambda resource: bool(resource.to_pron("東京", "とうきょう")),
            "aligner",
        ),
    )
    print(
        "aligner_close_race",
        close_race(
            lambda: PronAligner(model_path=ALIGNER_MODEL, offline=True),
            lambda resource: resource.align("東京", "とーきょー"),
            "aligner",
        ),
    )
    print(
        "tenji_concurrent",
        concurrent_calls(
            lambda: TenjiConverter(
                mecari_model_path=TENJI_MODEL,
                whitespace_model_path=WHITESPACE_MODEL,
                offline=True,
            ),
            lambda resource: bool(resource.japanese_to_tenji("東京の23区").output),
            "tenji",
        ),
    )
    print(
        "tenji_close_race",
        close_race(
            lambda: TenjiConverter(
                mecari_model_path=TENJI_MODEL,
                whitespace_model_path=WHITESPACE_MODEL,
                offline=True,
            ),
            lambda resource: resource.japanese_to_tenji("東京の23区"),
            "tenji",
        ),
    )
    print("subinterpreter", subinterpreter_probe())


if __name__ == "__main__":
    main()
