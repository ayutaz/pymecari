"""Available-memory detection and advisory preprocessing budgets (no RSS enforcement).

Standard library only. No probing or network activity at import time. Estimates
reserve interpreter, model and buffer space, count a mapped model once, and bound
the chosen worker/batch counts. Arbitrarily wide Arrow columns, long records,
native allocators and other processes can exceed estimates; this is not an OS limit.
"""

from __future__ import annotations

import ctypes
import os
import re
import subprocess
import sys
from dataclasses import asdict, dataclass
from decimal import Decimal
from pathlib import Path
from typing import Any, cast

from ._cpu import _along, _read

# Planning allowances, not benchmark measurements or allocation guarantees.
_MiB = 1 << 20
_PROCESS_ALLOWANCE = 96 * _MiB
_ARROW_ALLOWANCE = 32 * _MiB
_PRON_ROW_ALLOWANCE = 2048
_RESULT_ROW_ALLOWANCE = 16384
_UNLIMITED = 1 << 60  # cgroup v1 uses a near-LONG_MAX sentinel


def parse_bytes(value: str) -> int:
    """Positive bytes, or a binary KiB/MiB/GiB/TiB quantity, e.g. ``1.5GiB``."""
    match = re.fullmatch(r"\s*(\d+(?:\.\d+)?)\s*(B|KiB|MiB|GiB|TiB)?\s*", value, re.I)
    if match is None:
        raise ValueError("use positive bytes or KiB/MiB/GiB/TiB, e.g. 2GiB")
    unit = (match[2] or "b").lower()
    quantity = Decimal(match[1]) * (1024 ** ("b", "kib", "mib", "gib", "tib").index(unit))
    if quantity != quantity.to_integral_value():
        raise ValueError("memory budget must be a whole number of bytes")
    size = int(quantity)
    if size < 1:
        raise ValueError("memory budget must be positive")
    return size


def _number(path: Path) -> int | None:
    try:
        n = int((_read(path) or "").strip())
    except ValueError:
        return None
    return n if 0 <= n < _UNLIMITED else None


def cgroup_memory(
    root: str | os.PathLike[str] = "/sys/fs/cgroup",
    proc_cgroup: str | os.PathLike[str] = "/proc/self/cgroup",
) -> tuple[int | None, int | None]:
    """(smallest limit, smallest current headroom) across nested cgroup v1/v2.

    Subtract each group's own current usage, including sibling usage at a parent.
    'max', v1 unlimited sentinels and unreadable counters are ignored. If usage is
    unavailable, a finite limit remains a conservative cap on host availability.
    """
    v2 = v1 = None
    for line in (_read(Path(proc_cgroup)) or "").splitlines():
        fields = line.split(":", 2)
        if len(fields) != 3:  # noqa: PLR2004 - hierarchy:controllers:path
            continue
        if fields[0] == "0" and not fields[1]:
            v2 = fields[2]
        elif "memory" in fields[1].split(","):
            v1 = fields[2]
    mount = Path(root)
    limits: list[int] = []
    headroom: list[int] = []
    for base, path, limit_file, used_file in (
        (mount, v2, "memory.max", "memory.current"),
        (mount / "memory", v1, "memory.limit_in_bytes", "memory.usage_in_bytes"),
    ):
        for directory in _along(base, path):
            limit = _number(directory / limit_file)
            if limit is None:
                continue
            used = _number(directory / used_file)
            limits.append(limit)
            headroom.append(limit if used is None else max(0, limit - used))
    return (min(limits) if limits else None, min(headroom) if headroom else None)


def _windows_available() -> int | None:
    class MemoryStatus(ctypes.Structure):
        _fields_ = [
            ("length", ctypes.c_uint32),
            ("load", ctypes.c_uint32),
            ("total_phys", ctypes.c_uint64),
            ("avail_phys", ctypes.c_uint64),
            ("total_page", ctypes.c_uint64),
            ("avail_page", ctypes.c_uint64),
            ("total_virtual", ctypes.c_uint64),
            ("avail_virtual", ctypes.c_uint64),
            ("avail_extended", ctypes.c_uint64),
        ]

    status = MemoryStatus()
    status.length = ctypes.sizeof(status)
    kernel = cast(Any, ctypes).WinDLL("kernel32", use_last_error=True)
    query = kernel.GlobalMemoryStatusEx
    query.argtypes = [ctypes.POINTER(MemoryStatus)]
    query.restype = ctypes.c_int
    return int(status.avail_phys) if query(ctypes.byref(status)) else None


def host_available() -> int | None:  # noqa: PLR0911 - OS-specific probe exits
    """Available physical memory, excluding swap; None if not observable."""
    if sys.platform == "win32":
        return _windows_available()
    elif sys.platform.startswith("linux"):
        for line in (_read(Path("/proc/meminfo")) or "").splitlines():
            if line.startswith("MemAvailable:"):
                try:
                    return max(0, int(line.split()[1]) * 1024)
                except (ValueError, IndexError):
                    return None
        return None
    elif sys.platform == "darwin":
        try:
            result = subprocess.run(
                ["/usr/bin/vm_stat"], capture_output=True, text=True, check=True, timeout=5
            )
            match = re.search(r"page size of (\d+) bytes", result.stdout)
            if match:
                pages = sum(
                    int(n)
                    for n in re.findall(
                        r"Pages (?:free|inactive|speculative):\s*(\d+)", result.stdout
                    )
                )
                return pages * int(match[1])
        except (OSError, subprocess.SubprocessError):
            return None
        return None
    else:
        return None


def memory_report() -> dict[str, Any]:
    """Current host/cgroup headroom and the smaller available value (bytes)."""
    host = host_available()
    limit, headroom = cgroup_memory()
    values = [v for v in (host, headroom) if v is not None]
    return {
        "host_available_bytes": host,
        "cgroup_limit_bytes": limit,
        "cgroup_available_bytes": headroom,
        "available_bytes": min(values) if values else None,
        "advisory_only": True,
    }


@dataclass(frozen=True)
class Plan:
    workers: int
    batch_size: int
    budget_bytes: int
    estimated_bytes: int
    model_shared: bool

    def report(self) -> dict[str, Any]:
        return {**asdict(self), "advisory_only": True}


def plan(  # noqa: PLR0913
    *,
    budget: int,
    workers: int,
    batch_size: int,
    model_bytes: int,
    auto_workers: bool,
    model_shared: bool,
    full_result: bool,
    arrow_output: bool,
    row_group_size: int,
    cache: bool,
) -> Plan:
    """Cap auto workers and batch size using explicit, conservative allowances.

    Explicit worker counts are never silently reduced. If even one estimated
    record per worker cannot fit, fail before creating outputs. No record data
    is sampled; the result is a startup heuristic, not a proof of memory bounds.
    """
    row = _RESULT_ROW_ALLOWANCE if full_result else _PRON_ROW_ALLOWANCE
    inflight = 8 if cache else 2  # cache lookup chunk / native pipeline
    fixed = _PROCESS_ALLOWANCE + (model_bytes if model_shared else 0)
    if arrow_output:
        fixed += _ARROW_ALLOWANCE + row * row_group_size
    private = _PROCESS_ALLOWANCE + (0 if model_shared else model_bytes)
    if arrow_output:
        private += _ARROW_ALLOWANCE
    per_row = row * inflight
    capacity = max(0, (budget - fixed) // (private + per_row))
    if auto_workers:
        workers = min(workers, max(1, capacity))
    if capacity < workers:
        raise ValueError(
            "memory budget is below the estimated minimum for "
            f"{workers} workers; use fewer --workers or a larger --memory-limit "
            "(this is an advisory estimate, not an OS memory limit)"
        )
    size = min(batch_size, (budget - fixed - private * workers) // (per_row * workers))
    return Plan(
        workers, max(1, size), budget, fixed + workers * (private + size * per_row), model_shared
    )
