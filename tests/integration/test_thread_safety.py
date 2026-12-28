"""Thread-safety stress tests: concurrent batch calls, close() while busy, cancellation
of analyze_iter (break / KeyboardInterrupt) and the lifetime of shared analyzers.

They also run on the free-threaded builds (3.13t-3.15t), where nothing serializes
the Python code around the native calls. Each test is bounded to a few seconds.
"""

from __future__ import annotations

import _thread
import itertools
import threading
import time
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from typing import TYPE_CHECKING, Any

import pytest

if TYPE_CHECKING:
    from pymecari import Analyzer
    from pymecari.types import AnalysisResult

TEXTS = [
    "今日はいい天気です。",
    "鉛筆を二本ください",
    "2026年12月15日午前10時30分",
    "Pythonでmecariを使う😀",
    "",
    "東京都千代田区丸の内1-1-1",
    "吾輩は猫である。名前はまだ無い。" * 5,
    "𠮷野家で𩸽を食べた",
    "1,500円と$100",
    "夏目漱石と芥川龍之介",
] * 3

#: Seconds the busy threads run before close() / the interrupt.
BUSY = 0.3
#: Upper bound for anything to finish after close() / cancellation.
DEADLINE = 30.0


def _pool_threads() -> list[threading.Thread]:
    """Worker threads started by pymecari (analyze_iter / analyze_batch pipelines)."""
    return [t for t in threading.enumerate() if t.name.startswith("pymecari")]


def _wait_no_pool_threads(before: set[threading.Thread]) -> None:
    deadline = time.monotonic() + DEADLINE
    while time.monotonic() < deadline:
        if not [t for t in _pool_threads() if t not in before]:
            return
        time.sleep(0.01)
    raise AssertionError(f"pymecari worker threads left running: {_pool_threads()}")


def test_concurrent_batch_calls(
    get_analyzer: Callable[[str], Analyzer],
    snapshot: Callable[[AnalysisResult], Any],
) -> None:
    """Different batch APIs on one Analyzer at the same time give the per-text results."""
    analyzer = get_analyzer("prons_pitch")
    expected = [snapshot(analyzer.analyze(t)) for t in TEXTS]
    prons = [analyzer.analyze(t).pron for t in TEXTS]
    accents = [list(analyzer.analyze(t).accent_phrases) for t in TEXTS]
    g2p = [analyzer.g2p(t) for t in TEXTS]
    jobs = ["batch", "iter", "iter-pron", "reading", "accent", "g2p", "analyze", "reading-1"]
    barrier = threading.Barrier(len(jobs), timeout=DEADLINE)

    def job(kind: str) -> None:
        barrier.wait()
        for _ in range(3):
            if kind == "batch":
                got = [snapshot(r) for r in analyzer.analyze_batch(TEXTS, num_threads=3)]
                assert got == expected
            elif kind == "iter":
                got = [snapshot(r) for r in analyzer.analyze_iter(TEXTS, batch_size=7)]
                assert got == expected
            elif kind == "iter-pron":
                assert list(analyzer.analyze_iter(TEXTS, num_threads=2, output="pron")) == prons
            elif kind == "reading":
                assert analyzer.reading_batch(TEXTS, num_threads=4) == prons
            elif kind == "accent":
                assert analyzer.accent_batch(TEXTS, num_threads=2) == accents
            elif kind == "g2p":
                assert analyzer.g2p_batch(TEXTS, num_threads=2) == g2p
            elif kind == "analyze":
                assert [snapshot(analyzer.analyze(t)) for t in TEXTS] == expected
            else:
                assert [analyzer.reading(t) for t in TEXTS] == prons

    with ThreadPoolExecutor(max_workers=len(jobs)) as pool:
        for fut in [pool.submit(job, kind) for kind in jobs]:
            fut.result(timeout=DEADLINE)


@pytest.mark.model("prons")
def test_close_while_batch_and_iter_run() -> None:
    """close() while analyze_batch / analyze_iter / reading() run in other threads:
    in-flight work ends, later calls raise PymecariError, no crash, hang or leak."""
    from pymecari import Analyzer
    from pymecari.errors import PymecariError

    before = set(_pool_threads())
    analyzer = Analyzer("prons")
    kinds = ["batch", "iter", "iter-pron", "reading", "analyze", "reading-batch"]
    started = threading.Barrier(len(kinds) + 1, timeout=DEADLINE)
    unexpected: list[BaseException] = []
    ready = {kind: threading.Event() for kind in kinds}

    def worker(kind: str) -> None:
        started.wait()
        progress = ready[kind]
        try:
            while True:
                if kind == "batch":
                    assert len(analyzer.analyze_batch(TEXTS, num_threads=2)) == len(TEXTS)
                elif kind == "iter":
                    for r in analyzer.analyze_iter(itertools.cycle(TEXTS), batch_size=8):
                        assert r.text in TEXTS
                        progress.set()
                elif kind == "iter-pron":
                    stream = analyzer.analyze_iter(
                        itertools.cycle(TEXTS), num_threads=2, batch_size=8, output="pron"
                    )
                    for p in stream:
                        assert isinstance(p, str)
                        progress.set()
                elif kind == "reading":
                    assert isinstance(analyzer.reading(TEXTS[0]), str)
                elif kind == "reading-batch":
                    assert len(analyzer.reading_batch(TEXTS, num_threads=3)) == len(TEXTS)
                else:
                    assert analyzer.analyze(TEXTS[1]).text == TEXTS[1]
                progress.set()
        except PymecariError:
            return
        except BaseException as exc:
            unexpected.append(exc)

    threads = [threading.Thread(target=worker, args=(k,), daemon=True) for k in kinds]
    for th in threads:
        th.start()
    started.wait()
    # A barrier only synchronizes entry. On a loaded runner, the first
    # successful batch can take longer than the entire stress interval.
    deadline = time.monotonic() + DEADLINE
    stalled = [
        kind
        for kind, event in ready.items()
        if not event.wait(max(0.0, deadline - time.monotonic()))
    ]
    time.sleep(BUSY)
    analyzer.close()
    for th in threads:
        th.join(timeout=DEADLINE)
    assert not [th for th in threads if th.is_alive()], "a call hangs after close()"
    assert not unexpected, unexpected
    assert not stalled, f"no result before deadline: {stalled}"
    _wait_no_pool_threads(before)
    for call in (
        lambda: analyzer.analyze("今日"),
        lambda: analyzer.reading("今日"),
        lambda: analyzer.analyze_batch(["今日"]),
        lambda: list(analyzer.analyze_iter(["今日"])),
    ):
        with pytest.raises(PymecariError):
            call()


def _endless(texts: list[str]) -> Iterator[str]:
    return itertools.cycle(texts)


def test_analyze_iter_break_cancels(get_analyzer: Callable[[str], Analyzer]) -> None:
    """Leaving an endless analyze_iter() early stops its worker; the analyzer stays usable."""
    analyzer = get_analyzer("prons_pitch")
    before = set(_pool_threads())
    for output in ("result", "pron"):
        stream = analyzer.analyze_iter(_endless(TEXTS), num_threads=4, batch_size=64, output=output)
        for i, _ in enumerate(stream):
            if i == 100:
                break
        stream.close()
        _wait_no_pool_threads(before)
    # Several streams abandoned at the same time from different threads.
    barrier = threading.Barrier(4, timeout=DEADLINE)

    def abandon(n: int) -> int:
        barrier.wait()
        stream = analyzer.analyze_iter(_endless(TEXTS), num_threads=2, batch_size=16)
        got = list(itertools.islice(stream, n))
        stream.close()
        return len(got)

    with ThreadPoolExecutor(max_workers=4) as pool:
        assert list(pool.map(abandon, [1, 10, 50, 200])) == [1, 10, 50, 200]
    _wait_no_pool_threads(before)
    assert analyzer.reading_batch(TEXTS[:3]) == [analyzer.reading(t) for t in TEXTS[:3]]


def test_analyze_iter_keyboard_interrupt(get_analyzer: Callable[[str], Analyzer]) -> None:
    """Ctrl+C (KeyboardInterrupt in the main thread) while consuming an endless
    analyze_iter() propagates promptly and cancels the pending native work."""
    if threading.current_thread() is not threading.main_thread():
        pytest.fail("this test must run in the main thread")
    analyzer = get_analyzer("prons_pitch")
    before = set(_pool_threads())
    seen = 0
    timer = threading.Timer(BUSY, _thread.interrupt_main)
    t0 = time.monotonic()
    interrupted = False

    # In a function of its own: in CPython 3.13+ an interrupt raised at the backward jump of a
    # loop whose body ends in an `if` skips the except clause of the same frame.
    def consume() -> None:
        nonlocal seen
        for _ in analyzer.analyze_iter(_endless(TEXTS), num_threads=4, batch_size=256):
            seen += 1
            if seen == 1:
                # This case targets cancellation during consumption. A cold
                # first batch can take longer than BUSY on a loaded runner.
                timer.start()
            if time.monotonic() - t0 > DEADLINE:
                return  # the interrupt never came: fail below, not hang

    try:
        consume()
    except KeyboardInterrupt:
        interrupted = True
    finally:
        timer.cancel()
        if timer.ident is not None:
            timer.join()
    assert interrupted
    assert seen > 0
    assert time.monotonic() - t0 < DEADLINE
    _wait_no_pool_threads(before)
    assert analyzer.analyze(TEXTS[0]).text == TEXTS[0]


@pytest.mark.model("prons")
def test_shared_analyzers_across_threads() -> None:
    """get_shared_analyzer() gives one instance to concurrent first callers, and the
    module-level functions keep working while close_shared_analyzers() runs."""
    import pymecari
    from pymecari import close_shared_analyzers, get_shared_analyzer

    close_shared_analyzers()
    n = 8
    barrier = threading.Barrier(n, timeout=DEADLINE)

    def first(_: int) -> int:
        barrier.wait()
        return id(get_shared_analyzer("prons"))

    try:
        with ThreadPoolExecutor(max_workers=n) as pool:
            assert len(set(pool.map(first, range(n)))) == 1
        expected = pymecari.pronunciation(TEXTS[0])
        stop = threading.Event()
        errors: list[BaseException] = []
        calls = [0] * n

        def user(index: int) -> None:
            try:
                while not stop.is_set():
                    assert pymecari.pronunciation(TEXTS[0]) == expected
                    assert pymecari.analyze(TEXTS[1], model="prons").text == TEXTS[1]
                    calls[index] += 1
            except BaseException as exc:
                errors.append(exc)

        users = [threading.Thread(target=user, args=(i,), daemon=True) for i in range(n)]
        for th in users:
            th.start()
        deadline = time.monotonic() + BUSY * 2
        closes = 0
        while time.monotonic() < deadline and not errors:
            close_shared_analyzers()
            closes += 1
            time.sleep(0.05)
        stop.set()
        for th in users:
            th.join(timeout=DEADLINE)
        assert not [th for th in users if th.is_alive()]
        assert not errors, errors
        assert closes > 1
        assert all(calls), calls
    finally:
        close_shared_analyzers()


@pytest.mark.model("prons")
def test_module_functions_retry_when_shared_analyzer_closed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The window of the race above, made deterministic: close_shared_analyzers() runs
    between get_shared_analyzer() and the analysis. The call uses a new analyzer."""
    import pymecari
    from pymecari import close_shared_analyzers
    from pymecari.analyzer import get_shared_analyzer

    calls = 0

    def racing_get(model: str) -> Any:
        nonlocal calls
        calls += 1
        analyzer = get_shared_analyzer(model)
        if calls == 1:
            close_shared_analyzers()  # "another thread" closes it right now
        return analyzer

    try:
        expected = pymecari.pronunciation(TEXTS[0])
        monkeypatch.setattr(pymecari, "get_shared_analyzer", racing_get)
        assert pymecari.pronunciation(TEXTS[0]) == expected
        assert calls == 2
    finally:
        close_shared_analyzers()


@pytest.mark.parametrize("gil_disabled", [False, True])
def test_analyze_batch_paths_agree(
    get_analyzer: Callable[[str], Analyzer],
    snapshot: Callable[[AnalysisResult], Any],
    monkeypatch: pytest.MonkeyPatch,
    gil_disabled: bool,
) -> None:
    """analyze_batch() builds results on Python threads when the GIL is disabled and with
    the native batch otherwise; both give the per-text results, in order, and errors."""
    from pymecari import analyzer as analyzer_module
    from pymecari.errors import AnalysisError

    monkeypatch.setattr(analyzer_module, "_gil_disabled", lambda: gil_disabled)
    analyzer = get_analyzer("prons_pitch")
    texts = TEXTS * 7
    expected = [snapshot(analyzer.analyze(t)) for t in texts]
    for n in (1, 2, 8):
        assert [snapshot(r) for r in analyzer.analyze_batch(texts, num_threads=n)] == expected
    assert [list(p) for p in analyzer.accent_batch(texts, num_threads=4)] == [
        list(analyzer.analyze(t).accent_phrases) for t in texts
    ]
    before = set(_pool_threads())
    with pytest.raises(AnalysisError):
        analyzer.analyze_batch([*texts, "bad \ud800 surrogate", *texts], num_threads=4)
    _wait_no_pool_threads(before)
