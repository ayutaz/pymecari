"""CPU budget: cgroup quotas, workers x threads (pymecari._cpu), ``pymecari info``."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from pymecari import _cpu, cli


@pytest.mark.parametrize(
    ("budget", "workers", "threads", "expected", "warns"),
    [
        (24, None, None, (4, 6), False),
        (8, None, None, (1, 8), False),
        (1, None, None, (1, 1), False),
        (32, None, None, (5, 6), False),
        (24, None, 3, (8, 3), False),
        (24, 4, None, (4, 6), False),
        (24, 3, None, (3, 8), False),
        (200, 2, None, (2, 32), False),  # the 32-thread cap per worker
        (8, 4, 4, (4, 4), True),
        (4, 8, None, (8, 1), True),
    ],
)
def test_plan_workers(
    budget: int,
    workers: int | None,
    threads: int | None,
    expected: tuple[int, int],
    warns: bool,
) -> None:
    w, t, warning = _cpu.plan_workers(budget, workers, threads)
    assert (w, t) == expected
    assert (warning is not None) == warns


def _cgroup_tree(tmp_path: Path, files: dict[str, str], proc: str) -> tuple[Path, Path]:
    root = tmp_path / "cgroup"
    root.mkdir()
    for rel, content in files.items():
        f = root / rel
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(content, encoding="ascii")
    proc_file = tmp_path / "proc_cgroup"
    proc_file.write_text(proc, encoding="ascii")
    return root, proc_file


@pytest.mark.parametrize(
    ("files", "proc", "quota"),
    [
        ({}, "", None),
        ({"cpu.max": "max 100000\n"}, "0::/\n", None),
        ({"cpu.max": "250000 100000\n"}, "0::/\n", 2.5),
        ({"cpu.max": "garbage"}, "0::/\n", None),
        # nested: the smallest limit along the path counts
        (
            {"a/cpu.max": "400000 100000", "a/b/cpu.max": "max 100000", "a/b/c/cpu.max": "x"},
            "0::/a/b/c\n",
            4.0,
        ),
        ({"a/cpu.max": "400000 100000", "a/b/cpu.max": "150000 100000"}, "0::/a/b\n", 1.5),
        # the path is not visible (container with the host's cgroup path): the mount itself
        ({"cpu.max": "300000 100000"}, "0::/docker/abc\n", 3.0),
        # cgroup v1
        (
            {"cpu,cpuacct/cpu.cfs_quota_us": "-1", "cpu,cpuacct/cpu.cfs_period_us": "100000"},
            "4:cpu,cpuacct:/\n",
            None,
        ),
        (
            {
                "cpu,cpuacct/k8s/pod/cpu.cfs_quota_us": "50000\n",
                "cpu,cpuacct/k8s/pod/cpu.cfs_period_us": "100000\n",
            },
            "12:memory:/k8s/pod\n4:cpu,cpuacct:/k8s/pod\n",
            0.5,
        ),
        (
            {"cpu/cpu.cfs_quota_us": "200000", "cpu/cpu.cfs_period_us": "100000"},
            "3:cpu:/elsewhere\n",
            2.0,
        ),
    ],
)
def test_cgroup_cpu_quota(
    tmp_path: Path, files: dict[str, str], proc: str, quota: float | None
) -> None:
    root, proc_file = _cgroup_tree(tmp_path, files, proc)
    assert _cpu.cgroup_cpu_quota(root, proc_file) == quota
    limit = _cpu.cgroup_cpu_limit(root, proc_file)
    assert limit == (None if quota is None else max(1, -(-int(quota * 10) // 10)))


def test_cgroup_path_cannot_escape_the_mount(tmp_path: Path) -> None:
    root, proc_file = _cgroup_tree(tmp_path, {"cpu.max": "100000 100000"}, "0::/../../etc\n")
    assert _cpu.cgroup_cpu_quota(root, proc_file) == 1.0


def test_info_reports_the_cpu_budget(capsys: pytest.CaptureFixture[str]) -> None:
    assert cli.main(["info"]) == 0
    info = json.loads(capsys.readouterr().out)
    cpu = info["cpu"]
    assert cpu["usable"] == info["usable_cpus"] >= 1
    assert set(cpu) >= {"affinity", "cgroup_quota", "default_threads", "preprocess_workers_auto"}
