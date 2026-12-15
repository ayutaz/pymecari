"""Concurrent use of one Analyzer."""

from __future__ import annotations

import threading
import time
from collections.abc import Callable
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
    "㈱ＡＢＣの½は㍻ｶﾞｷﾞ",
    "",
    "   ",
    "東京都千代田区丸の内1-1-1",
    "吾輩は猫である。名前はまだ無い。" * 20,
    "𠮷野家で𩸽を食べた",
    "1,500円と$100",
    "夏目漱石と芥川龍之介",
] * 4

THREADS = 8


@pytest.mark.parametrize("model", ["prons_pitch", "readings"])
def test_many_threads_match_single_thread(
    get_analyzer: Callable[[str], Analyzer],
    snapshot: Callable[[AnalysisResult], Any],
    model: str,
) -> None:
    analyzer = get_analyzer(model)
    expected = [snapshot(analyzer.analyze(t)) for t in TEXTS]
    barrier = threading.Barrier(THREADS)

    def worker(offset: int) -> list[Any]:
        barrier.wait()
        order = TEXTS[offset:] + TEXTS[:offset]  # different order per thread
        got = [snapshot(analyzer.analyze(t)) for t in order]
        return got[len(TEXTS) - offset :] + got[: len(TEXTS) - offset]

    with ThreadPoolExecutor(max_workers=THREADS) as pool:
        results = list(pool.map(worker, range(THREADS)))
    for got in results:
        assert got == expected


@pytest.mark.parametrize("num_threads", [None, 1, 4])
def test_analyze_batch_matches_analyze(
    get_analyzer: Callable[[str], Analyzer],
    snapshot: Callable[[AnalysisResult], Any],
    num_threads: int | None,
) -> None:
    analyzer = get_analyzer("prons_pitch")
    expected = [snapshot(analyzer.analyze(t)) for t in TEXTS]
    batch = analyzer.analyze_batch(TEXTS, num_threads=num_threads)
    assert isinstance(batch, list)
    assert [r.text for r in batch] == TEXTS
    assert [snapshot(r) for r in batch] == expected


def test_analyze_batch_empty(get_analyzer: Callable[[str], Analyzer]) -> None:
    assert get_analyzer("prons_pitch").analyze_batch([], num_threads=4) == []


def test_analyze_batch_accepts_iterables(get_analyzer: Callable[[str], Analyzer]) -> None:
    analyzer = get_analyzer("prons_pitch")
    texts = ("今日", "明日", "明後日")
    batch = analyzer.analyze_batch((t for t in texts), num_threads=2)
    assert [r.text for r in batch] == list(texts)


@pytest.mark.model("prons")
def test_close_while_analyzing() -> None:
    """close() racing with in-flight analyze() neither crashes nor deadlocks."""
    from pymecari import Analyzer
    from pymecari.errors import PymecariError

    analyzer = Analyzer("prons")
    text = "吾輩は猫である。名前はまだ無い。" * 10
    started = threading.Barrier(THREADS + 1)
    unexpected: list[BaseException] = []
    counts = [0] * THREADS

    def worker(index: int) -> None:
        started.wait()
        try:
            while True:
                result = analyzer.analyze(text)
                assert result.text == text
                counts[index] += 1
        except PymecariError:
            return
        except BaseException as exc:
            unexpected.append(exc)

    threads = [threading.Thread(target=worker, args=(i,), daemon=True) for i in range(THREADS)]
    for th in threads:
        th.start()
    started.wait()
    time.sleep(0.3)
    analyzer.close()
    for th in threads:
        th.join(timeout=60)
    assert not any(th.is_alive() for th in threads), "analyze() hangs after close()"
    assert not unexpected, unexpected
    assert sum(counts) > 0
    with pytest.raises(PymecariError):
        analyzer.analyze(text)
