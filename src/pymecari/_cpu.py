"""CPU budget: how many CPUs this process may use, and how to split them.

pymecari is an unofficial, community-maintained binding for Google Mecari.

The budget is the CPU affinity mask (``os.process_cpu_count`` /
``os.sched_getaffinity``: Slurm, taskset, cpusets) capped by the CPU quota of the
process's cgroup (``docker --cpus``, Kubernetes CPU limits, systemd ``CPUQuota``),
cgroup v2 (``cpu.max``) or v1 (``cpu.cfs_quota_us`` / ``cpu.cfs_period_us``).
``PYMECARI_NUM_THREADS`` overrides it (see :func:`pymecari.analyzer.usable_cpu_count`).
"""

from __future__ import annotations

import math
import os
from pathlib import Path
from typing import Any

#: Most threads one analysis uses by default (``Analyzer``'s ``num_threads=None``).
MAX_DEFAULT_THREADS = 32
#: Threads per worker that ``pymecari preprocess --workers auto`` aims for. Measured on
#: one machine only (24 logical CPUs: 4 processes x 6 threads was the fastest split
#: for full results; docs/DATASET_PREPROCESSING.md section 4).
AUTO_THREADS_PER_WORKER = 6

_CGROUP_ROOT = "/sys/fs/cgroup"
_PROC_CGROUP = "/proc/self/cgroup"
#: Where cgroup v1 mounts the ``cpu`` controller (the name depends on the distribution).
_V1_CPU_MOUNTS = ("cpu,cpuacct", "cpu", "cpuacct,cpu")


def _read(path: Path) -> str | None:
    try:
        with open(path, encoding="ascii") as f:
            return f.read()
    except (OSError, ValueError):
        return None


def _v2_quota(directory: Path) -> float | None:
    """``cpu.max`` of one cgroup v2 directory, in CPUs (None: unlimited or unreadable)."""
    text = _read(directory / "cpu.max")
    if text is None:
        return None
    parts = text.split()
    if len(parts) < 2 or parts[0] == "max":  # noqa: PLR2004 - "quota period"
        return None
    try:
        quota, period = int(parts[0]), int(parts[1])
    except ValueError:
        return None
    return quota / period if quota > 0 and period > 0 else None


def _v1_quota(directory: Path) -> float | None:
    """``cpu.cfs_quota_us`` / ``cpu.cfs_period_us`` of one cgroup v1 directory, in CPUs."""
    quota_text = _read(directory / "cpu.cfs_quota_us")
    period_text = _read(directory / "cpu.cfs_period_us")
    if quota_text is None or period_text is None:
        return None
    try:
        quota, period = int(quota_text.strip()), int(period_text.strip())
    except ValueError:
        return None
    return quota / period if quota > 0 and period > 0 else None  # -1: unlimited


def _own_cgroups(proc_cgroup: Path) -> tuple[str | None, str | None]:
    """The process's cgroup v2 path and cgroup v1 ``cpu`` path (``/proc/self/cgroup``)."""
    text = _read(proc_cgroup)
    v2: str | None = None
    v1: str | None = None
    for line in (text or "").splitlines():
        parts = line.split(":", 2)
        if len(parts) != 3:  # noqa: PLR2004 - hierarchy:controllers:path
            continue
        hierarchy, controllers, path = parts
        if hierarchy == "0" and controllers == "":
            v2 = path
        elif "cpu" in controllers.split(","):
            v1 = path
    return v2, v1


def _along(mount: Path, cgroup_path: str | None) -> list[Path]:
    """``mount/cgroup_path`` and each ancestor up to ``mount`` (limits nest).

    When the path does not exist under the mount (a container that sees its own
    cgroup at the mount point), only the mount itself is used.
    """
    dirs: list[Path] = []
    if cgroup_path:
        rel = cgroup_path.strip("/")
        here = mount / rel if rel else mount
        if rel and ".." not in Path(rel).parts and here.is_dir():
            while here != mount and mount in here.parents:
                dirs.append(here)
                here = here.parent
    dirs.append(mount)
    return dirs


def cgroup_cpu_quota(
    root: str | os.PathLike[str] = _CGROUP_ROOT,
    proc_cgroup: str | os.PathLike[str] = _PROC_CGROUP,
) -> float | None:
    """CPU quota of this process's cgroup, in CPUs (e.g. ``2.5``); None if unlimited/unknown.

    The smallest quota along the cgroup's path (cgroup v2 ``cpu.max``, or cgroup v1
    ``cpu.cfs_quota_us`` / ``cpu.cfs_period_us``). ``root`` and ``proc_cgroup`` exist
    for tests.
    """
    mount = Path(root)
    v2_path, v1_path = _own_cgroups(Path(proc_cgroup))
    quotas: list[float] = []
    for directory in _along(mount, v2_path):
        q = _v2_quota(directory)
        if q is not None:
            quotas.append(q)
    if not quotas:
        for name in _V1_CPU_MOUNTS:
            v1_mount = mount / name
            if not v1_mount.is_dir():
                continue
            for directory in _along(v1_mount, v1_path):
                q = _v1_quota(directory)
                if q is not None:
                    quotas.append(q)
            break
    return min(quotas) if quotas else None


def cgroup_cpu_limit(
    root: str | os.PathLike[str] = _CGROUP_ROOT,
    proc_cgroup: str | os.PathLike[str] = _PROC_CGROUP,
) -> int | None:
    """:func:`cgroup_cpu_quota` rounded up to whole CPUs (at least 1)."""
    quota = cgroup_cpu_quota(root, proc_cgroup)
    return None if quota is None else max(1, math.ceil(quota - 1e-9))


def affinity_cpu_count() -> int | None:
    """CPUs in this process's affinity mask (all CPUs where there is no mask)."""
    if hasattr(os, "process_cpu_count"):
        count: int | None = os.process_cpu_count()
        return count
    if hasattr(os, "sched_getaffinity"):
        return len(os.sched_getaffinity(0))
    return os.cpu_count()


def env_num_threads() -> int | None:
    """``PYMECARI_NUM_THREADS`` when it is a positive integer."""
    env = os.environ.get("PYMECARI_NUM_THREADS", "").strip()
    try:
        value = int(env)
    except ValueError:
        return None
    return value if value >= 1 else None


def plan_workers(
    budget: int, workers: int | None, threads: int | None
) -> tuple[int, int, str | None]:
    """Worker processes and threads per worker for ``budget`` CPUs.

    ``workers=None`` picks the count (``AUTO_THREADS_PER_WORKER`` threads each, or
    ``budget // threads`` when ``threads`` is given); ``threads=None`` splits the
    budget evenly between the workers (at most :data:`MAX_DEFAULT_THREADS` each).
    Returns ``(workers, threads, warning)``; ``warning`` is set when
    ``workers x threads`` exceeds the budget (oversubscription slows the run down).
    """
    budget = max(1, budget)
    if workers is None:
        per = threads if threads else AUTO_THREADS_PER_WORKER
        workers = max(1, budget // per)
    if threads is None:
        threads = max(1, min(MAX_DEFAULT_THREADS, budget // workers))
    warning = None
    if workers * threads > budget:
        warning = (
            f"{workers} workers x {threads} threads = {workers * threads} threads for "
            f"{budget} usable CPUs (oversubscribed: expect a slower run); "
            f"use fewer --workers or --threads, e.g. --threads {max(1, budget // workers)}"
        )
    return workers, threads, warning


def cpu_report() -> dict[str, Any]:
    """What the CPU budget is made of (``pymecari info``)."""
    from .analyzer import usable_cpu_count  # noqa: PLC0415 - avoid an import cycle

    usable = usable_cpu_count()
    workers, threads, _ = plan_workers(usable, None, None)
    return {
        "os_cpu_count": os.cpu_count(),
        "affinity": affinity_cpu_count(),
        "cgroup_quota": cgroup_cpu_quota(),
        "PYMECARI_NUM_THREADS": env_num_threads(),
        "usable": usable,
        "default_threads": min(MAX_DEFAULT_THREADS, usable),
        "preprocess_workers_auto": {"workers": workers, "threads": threads},
    }
