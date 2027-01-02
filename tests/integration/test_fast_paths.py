"""The native output formats / batch path (ABI v1 minor >= 1) give exactly the
results of the original JSON path.

The original path is forced with ``analyzer._fast = False`` on the same
Analyzer, so both use the same engine and model.
"""

from __future__ import annotations

import threading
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
    "㈱ＡＢＣの½は㍻ｶﾞｷﾞ",
    "",
    "   ",
    "東京都千代田区丸の内1-1-1",
    "吾輩は猫である。名前はまだ無い。" * 20,
    "𠮷野家で𩸽を食べた",
    "1,500円と$100",
    "夏目漱石と芥川龍之介",
] * 4

EXTRA = [
    "ｱｲｳ　ﾃｽﾄ\t改行なし",
    "「はい」と言った。",
    "A" * 3000,
    "あ" * 2000,
    "　先頭と末尾　",
    "é combining",
    "🇯🇵👨‍👩‍👧",
]


def _fast_available(analyzer: Analyzer) -> bool:
    return bool(getattr(analyzer, "_fast", False))


@pytest.fixture
def legacy(analyzer: Analyzer) -> Callable[[Callable[[], Any]], Any]:
    """Run a callable on the original (JSON) path of ``analyzer``."""
    if not _fast_available(analyzer):
        pytest.skip("native library without the batch API (ABI minor < 1)")
    lock = threading.Lock()

    def run(fn: Callable[[], Any]) -> Any:
        with lock:
            analyzer._fast = False  # type: ignore[attr-defined]
            try:
                return fn()
            finally:
                analyzer._fast = True  # type: ignore[attr-defined]

    return run


def test_analyze_fast_equals_legacy(
    analyzer: Analyzer,
    legacy: Callable[[Callable[[], Any]], Any],
    snapshot: Callable[[AnalysisResult], Any],
    invariants: Callable[[AnalysisResult, str], None],
) -> None:
    texts = TEXTS[:12] + EXTRA
    expected = legacy(lambda: [analyzer.analyze(t) for t in texts])
    for t, want in zip(texts, expected, strict=True):
        got = analyzer.analyze(t)
        assert got == want, t
        assert snapshot(got) == snapshot(want)
        invariants(got, t)


@pytest.mark.parametrize("num_threads", [1, 3, 16])
def test_batch_and_iter_equal_legacy(
    analyzer: Analyzer, legacy: Callable[[Callable[[], Any]], Any], num_threads: int
) -> None:
    texts = TEXTS + EXTRA
    expected = legacy(lambda: [analyzer.analyze(t) for t in texts])
    assert analyzer.analyze_batch(texts, num_threads=num_threads) == expected
    got = list(analyzer.analyze_iter(iter(texts), num_threads=num_threads, batch_size=5))
    assert got == expected
    prons = list(analyzer.analyze_iter(texts, num_threads=num_threads, batch_size=7, output="pron"))
    assert prons == [r.pron for r in expected]
    assert analyzer.reading_batch(texts, num_threads=num_threads) == [r.pron for r in expected]


def test_shortcuts_equal_legacy(
    analyzer: Analyzer, legacy: Callable[[Callable[[], Any]], Any]
) -> None:
    texts = TEXTS[:12] + EXTRA
    want_pron = legacy(lambda: [analyzer.reading(t) for t in texts])
    want_g2p = legacy(lambda: [analyzer.g2p(t) for t in texts])
    want_acc = legacy(lambda: [analyzer.accent(t) for t in texts])
    assert [analyzer.reading(t) for t in texts] == want_pron
    assert [analyzer.pronunciation(t) for t in texts] == want_pron
    assert analyzer.pronunciation_batch(texts) == want_pron
    assert analyzer.g2p_batch(texts, num_threads=4) == want_g2p
    assert analyzer.accent_batch(texts, num_threads=4) == want_acc


@pytest.mark.model("prons")
def test_pronunciation_preserves_context_across_calls(analyzer: Analyzer) -> None:
    """A shared surface need not have the same reading in another sentence."""
    texts = [
        "人気のない夜道",
        "人気の映画",
        "一日で終わる。",
        "四月一日に始まる。",
        "今日は㈱ＡＢＣに行く。",
        "　㍻とｶﾞｷﾞと𠮷野家　",
        "",
        "  ",
        "東京都に行った。" * 48,
    ]
    expected = [analyzer.analyze(t).pron for t in texts]
    assert [analyzer.pronunciation(t) for t in reversed(texts)] == expected[::-1]
    with ThreadPoolExecutor(max_workers=4) as pool:
        assert list(pool.map(analyzer.pronunciation, texts * 8)) == expected * 8


def test_iter_errors(analyzer: Analyzer, legacy: Callable[[Callable[[], Any]], Any]) -> None:
    from pymecari.errors import AnalysisError

    bad = "a\ud800b"  # lone surrogate: cannot be encoded to UTF-8
    with pytest.raises((AnalysisError, UnicodeError, ValueError)):
        list(analyzer.analyze_iter(["ok", bad, "ok"]))
    with pytest.raises(TypeError):
        list(analyzer.analyze_iter(["ok", 1]))  # type: ignore[list-item]


@pytest.mark.parametrize("size", [1, 2, 3, 1024])
def test_row_errors_do_not_discard_valid_neighbors(analyzer, legacy, size):
    from pymecari.errors import AnalysisError

    rows = ["東京", "大阪", "\ud800", "神戸"]
    expected = [analyzer.analyze(t) for t in ("東京", "大阪", "神戸")]

    def check():
        items = list(analyzer.analyze_iter(rows, batch_size=size, on_error="return"))
        assert items[:2] == expected[:2]
        assert isinstance(items[2], AnalysisError)
        assert items[2].status is None
        assert items[3:] == expected[2:]
        stream = analyzer.g2p_iter(rows, batch_size=size)
        assert next(stream) == analyzer.g2p("東京")
        assert next(stream) == analyzer.g2p("大阪")
        with pytest.raises(AnalysisError, match=r"texts\[2\]"):
            next(stream)

    check()
    legacy(check)


@pytest.mark.parametrize("size", [1, 2, 3])
def test_stream_error_after_valid_prefix(analyzer, legacy, size):
    def source():
        yield "東京"
        yield "大阪"
        raise OSError("reading row 3")

    def check():
        for rows, error, match in [
            (source(), OSError, "reading row 3"),
            (["東京", "大阪", None], TypeError, r"texts\[2\]"),
        ]:
            stream = analyzer.g2p_iter(rows, batch_size=size)
            assert next(stream) == analyzer.g2p("東京")
            assert next(stream) == analyzer.g2p("大阪")
            with pytest.raises(error, match=match):
                next(stream)

    check()
    legacy(check)


@pytest.mark.model("prons_pitch")
@pytest.mark.parametrize("mode", ["skip", "record"])
@pytest.mark.parametrize("cached", [False, True])
def test_preprocess_bad_utf8_with_native_batch(tmp_path, mode, cached, get_analyzer):
    import json

    from pymecari import cli

    src, dest = tmp_path / "in.jsonl", tmp_path / "out.jsonl"
    src.write_bytes(
        b'{"id":1,"text":"a"}\n{"id":2,"text":"\\ud800"}\n'
        b'{"id":3,"text":"\xff"}\n{"id":4,"text":"b"}\n'
    )
    args = [
        "preprocess",
        str(src),
        "-o",
        str(dest),
        "--on-error",
        mode,
        "--model",
        "prons_pitch",
        "--model-path",
        str(get_analyzer("prons_pitch").model_info.path),
    ]
    if cached:
        args += ["--cache", str(tmp_path / "cache.db")]
    assert cli.main(args) == 0
    rows = [
        json.loads(line.decode("utf-8", "surrogateescape"))
        for line in dest.read_bytes().splitlines()
    ]
    assert [row["id"] for row in rows if "pron" in row] == [1, 4]
    assert [row["id"] for row in rows if row.get("error")] == ([2, 3] if mode == "record" else [])


def test_iter_is_lazy_and_closes(
    analyzer: Analyzer, legacy: Callable[[Callable[[], Any]], Any]
) -> None:
    pulled = 0

    def source() -> Iterator[str]:
        nonlocal pulled
        for i in range(1_000_000):
            pulled += 1
            yield f"テスト{i}です。"

    it = analyzer.analyze_iter(source(), num_threads=2, batch_size=16, output="pron")
    first = [next(it) for _ in range(20)]
    assert first[0]
    it.close()  # type: ignore[attr-defined]
    assert pulled <= 16 * 3  # at most a couple of batches were read ahead


def test_iter_argument_errors(
    analyzer: Analyzer, legacy: Callable[[Callable[[], Any]], Any]
) -> None:
    for bad in (0, -1, True, 1.5):
        with pytest.raises(ValueError, match="batch_size"):
            analyzer.analyze_iter(["a"], batch_size=bad)  # type: ignore[arg-type]
        with pytest.raises(ValueError, match="num_threads"):
            analyzer.analyze_iter(["a"], num_threads=bad)  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="output"):
        analyzer.analyze_iter(["a"], output="json")  # type: ignore[arg-type]
    assert list(analyzer.analyze_iter([])) == []
