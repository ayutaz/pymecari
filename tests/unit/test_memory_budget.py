"""Advisory plans, nested headroom and CLI output/checkpoint compatibility."""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from pymecari import _memory, _parallel, cli


@pytest.fixture
def fake(monkeypatch: pytest.MonkeyPatch, make_analyzer: Callable[..., Any]) -> Callable[..., None]:
    def install(interrupt_at: str | None = None) -> None:
        def delay(text: str) -> None:
            if text == interrupt_at:
                raise KeyboardInterrupt

        def factory(model: str = "prons_pitch", **_: Any) -> Any:
            return make_analyzer(model, delay=delay)

        monkeypatch.setattr(cli, "Analyzer", factory)
        monkeypatch.setattr(_parallel, "_launcher", _parallel._InlineHandle)
        monkeypatch.setattr(_parallel, "_prepare_model", lambda args: None)

    return install


@pytest.mark.parametrize(
    ("value", "expected"),
    [("1024", 1024), ("1.5GiB", 3 << 29), (" 128 mib ", 128 << 20), ("1KiB", 1024)],
)
def test_parse_memory(value: str, expected: int) -> None:
    assert _memory.parse_bytes(value) == expected


@pytest.mark.parametrize("value", ["0", "-1", "nan", "1GB", "", "1.5", "4MB", "-1GiB"])
def test_bad_memory_value(value: str) -> None:
    with pytest.raises(ValueError, match=r"memory budget|positive bytes"):
        _memory.parse_bytes(value)


@pytest.mark.parametrize(
    ("files", "membership", "expected"),
    [
        ({"memory.max": "max", "memory.current": "400"}, "0::/", (None, None)),
        ({"memory.max": "1000", "memory.current": "400"}, "0::/", (1000, 600)),
        ({"memory.max": "1000", "memory.current": "1200"}, "0::/", (1000, 0)),
        (
            {
                "memory.max": "1000",
                "a/memory.max": "700",
                "a/memory.current": "100",
                "memory.current": "800",
            },
            "0::/a",
            (700, 200),
        ),
        (
            {"a/memory.max": "700", "a/memory.current": "100", "a/b/memory.max": "max"},
            "0::/a/b",
            (700, 600),
        ),
        (
            {
                "memory/memory.limit_in_bytes": "1000",
                "memory/memory.usage_in_bytes": "100",
                "memory/pod/memory.limit_in_bytes": "700",
                "memory/pod/memory.usage_in_bytes": "600",
            },
            "8:memory:/pod",
            (700, 100),
        ),
        ({"memory/memory.limit_in_bytes": str(1 << 63)}, "8:memory:/", (None, None)),
        ({"memory.max": "1000", "memory.current": "bad"}, "0::/unseen", (1000, 1000)),
        ({"memory.max": "1000", "memory.current": "bad"}, "0::/../../etc", (1000, 1000)),
    ],
)
def test_cgroup_headroom(
    tmp_path: Path, files: dict[str, str], membership: str, expected: tuple[int | None, int | None]
) -> None:
    mount = tmp_path / "cgroup"
    for name, content in files.items():
        path = mount / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, "ascii")
    proc = tmp_path / "membership"
    proc.write_text(membership, "ascii")
    assert _memory.cgroup_memory(mount, proc) == expected


def _plan(**overrides: Any) -> _memory.Plan:
    args = {
        "budget": 1 << 30,
        "workers": 8,
        "batch_size": 1024,
        "model_bytes": 200 << 20,
        "auto_workers": True,
        "model_shared": True,
        "full_result": False,
        "arrow_output": True,
        "row_group_size": 10000,
        "cache": False,
    }
    return _memory.plan(**{**args, **overrides})


def test_plan_reduces_workers_and_batch_without_exceeding_estimate() -> None:
    p = _plan()
    assert 1 <= p.workers < 8
    assert 1 <= p.batch_size <= 1024
    assert p.estimated_bytes <= p.budget_bytes
    assert p.report()["advisory_only"] is True
    larger = _plan(budget=4 << 30)
    assert larger.workers >= p.workers
    assert larger.batch_size >= p.batch_size


def test_explicit_workers_fail_instead_of_silently_reducing() -> None:
    with pytest.raises(ValueError, match="estimated minimum"):
        _plan(auto_workers=False, workers=32)
    with pytest.raises(ValueError, match="advisory estimate"):
        _plan(budget=1)


def test_shared_model_is_counted_once_and_cache_has_larger_buffers() -> None:
    shared = _plan(budget=4 << 30)
    private = _plan(budget=4 << 30, model_shared=False)
    assert shared.workers == private.workers
    assert shared.estimated_bytes < private.estimated_bytes
    cache = _plan(cache=True)
    assert cache.batch_size <= _plan().batch_size


def test_info_exposes_detected_memory(capsys: pytest.CaptureFixture[str]) -> None:
    assert cli.main(["info"]) == 0
    info = json.loads(capsys.readouterr().out)
    assert info["memory"]["advisory_only"] is True
    value = info["memory"]["available_bytes"]
    assert value is None or value >= 0


def test_cli_budget_keeps_bytes_and_can_change_on_resume(
    tmp_path: Path,
    fake: Callable[..., list[str]],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr(_memory, "memory_report", lambda: {"available_bytes": 16 << 30})
    src, single, out = tmp_path / "in.txt", tmp_path / "single.jsonl", tmp_path / "out.jsonl"
    src.write_text("".join(f"文{i}\n" for i in range(30)), "utf-8")
    common = ["preprocess", str(src), "--batch-size", "1048576", "--checkpoint-every", "2"]
    fake()
    assert cli.main([*common, "-o", str(single)]) == 0
    fake(interrupt_at="文17")
    assert cli.main([*common, "-o", str(out), "--memory-limit", "384MiB"]) == 130
    fake()
    assert cli.main([*common, "-o", str(out), "--memory-limit", "512MiB", "--resume"]) == 0
    assert out.read_bytes() == single.read_bytes()
    meta = json.loads(cli._meta_path(out).read_text("utf-8"))
    assert meta["memory_plan"]["batch_size"] < 1048576
    assert "not an OS limit" in capsys.readouterr().err


def test_auto_workers_use_memory_before_creating_outputs(
    tmp_path: Path, fake: Callable[..., list[str]], monkeypatch: pytest.MonkeyPatch
) -> None:
    fake()
    monkeypatch.setattr(_parallel, "usable_cpu_count", lambda: 128)
    monkeypatch.setattr(_memory, "memory_report", lambda: {"available_bytes": 640 << 20})
    src, out = tmp_path / "in.txt", tmp_path / "out.jsonl"
    src.write_text("あ\n" * 30, "utf-8")
    assert cli.main(["preprocess", str(src), "-o", str(out), "--workers", "auto"]) == 0
    meta = json.loads(cli._meta_path(out).read_text("utf-8"))
    assert meta["parallel"]["workers"] < 128 // 6
    assert meta["parallel"]["memory_plan"]["advisory_only"] is True
    other = tmp_path / "other.jsonl"
    assert (
        cli.main(
            [
                "preprocess",
                str(src),
                "-o",
                str(other),
                "--workers",
                "32",
                "--memory-limit",
                "256MiB",
            ]
        )
        == 2
    )
    assert not other.exists()
    assert not _parallel.parts_dir(other).exists()


def test_unknown_available_memory_retains_cpu_plan(
    fake: Callable[..., list[str]], monkeypatch: pytest.MonkeyPatch
) -> None:
    fake()
    monkeypatch.setattr(_memory, "memory_report", lambda: {"available_bytes": None})
    args = cli.build_parser().parse_args(["preprocess", "in", "-o", "out"])
    assert cli._plan_memory(args, 4, auto=True) is None
