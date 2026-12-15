"""Repeated load/close must not leak model memory."""

from __future__ import annotations

import gc
import os
import sys
from pathlib import Path

import pytest

MODEL = "prons_pitch"
ROUNDS = 5
# Each load decompresses hundreds of MB; a leak of one model would exceed this.
MAX_GROWTH_BYTES = 200 * 1024 * 1024


def _rss_linux() -> int | None:
    try:
        fields = Path("/proc/self/statm").read_text().split()
    except OSError:
        return None
    return int(fields[1]) * os.sysconf("SC_PAGE_SIZE")


def _rss_macos() -> int | None:
    # mach task_info(MACH_TASK_BASIC_INFO): no subprocess, so it works even when
    # PATH has been stripped (scripts/ci/install_test.py keeps only the venv on PATH).
    try:
        import ctypes
        import ctypes.util

        class MachTaskBasicInfo(ctypes.Structure):
            _fields_ = [
                ("virtual_size", ctypes.c_uint64),
                ("resident_size", ctypes.c_uint64),
                ("resident_size_max", ctypes.c_uint64),
                ("user_time", ctypes.c_int32 * 2),
                ("system_time", ctypes.c_int32 * 2),
                ("policy", ctypes.c_int32),
                ("suspend_count", ctypes.c_int32),
            ]

        mach_task_basic_info = 20
        libc = ctypes.CDLL(ctypes.util.find_library("c") or "/usr/lib/libSystem.B.dylib")
        task = ctypes.c_uint32.in_dll(libc, "mach_task_self_")
        info = MachTaskBasicInfo()
        count = ctypes.c_uint32(ctypes.sizeof(info) // ctypes.sizeof(ctypes.c_uint32))
        libc.task_info.argtypes = [
            ctypes.c_uint32,
            ctypes.c_int32,
            ctypes.POINTER(MachTaskBasicInfo),
            ctypes.POINTER(ctypes.c_uint32),
        ]
        libc.task_info.restype = ctypes.c_int32
        if libc.task_info(task, mach_task_basic_info, ctypes.byref(info), ctypes.byref(count)) != 0:
            return None
        return int(info.resident_size)
    except (OSError, AttributeError, ValueError):
        return None


def _rss_windows() -> int | None:
    try:
        import ctypes
        from ctypes import wintypes

        class ProcessMemoryCounters(ctypes.Structure):
            _fields_ = [
                ("cb", wintypes.DWORD),
                ("PageFaultCount", wintypes.DWORD),
                ("PeakWorkingSetSize", ctypes.c_size_t),
                ("WorkingSetSize", ctypes.c_size_t),
                ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
                ("QuotaPagedPoolUsage", ctypes.c_size_t),
                ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
                ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                ("PagefileUsage", ctypes.c_size_t),
                ("PeakPagefileUsage", ctypes.c_size_t),
            ]

        counters = ProcessMemoryCounters()
        counters.cb = ctypes.sizeof(counters)
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        psapi = ctypes.WinDLL("psapi", use_last_error=True)
        kernel32.GetCurrentProcess.restype = wintypes.HANDLE
        psapi.GetProcessMemoryInfo.argtypes = [
            wintypes.HANDLE,
            ctypes.POINTER(ProcessMemoryCounters),
            wintypes.DWORD,
        ]
        psapi.GetProcessMemoryInfo.restype = wintypes.BOOL
        ok = psapi.GetProcessMemoryInfo(
            kernel32.GetCurrentProcess(), ctypes.byref(counters), counters.cb
        )
        return int(counters.WorkingSetSize) if ok else None
    except (OSError, AttributeError, ValueError):
        return None


def current_rss() -> int | None:
    """Current (not peak) resident set size in bytes, or None if unknown."""
    if sys.platform.startswith("linux"):
        return _rss_linux()
    if sys.platform == "darwin":
        return _rss_macos()
    if sys.platform == "win32":
        return _rss_windows()
    return None


@pytest.mark.slow
@pytest.mark.model(MODEL)
def test_repeated_load_close_does_not_leak() -> None:
    from pymecari import Analyzer

    if current_rss() is None:
        pytest.skip(f"cannot measure the current RSS on {sys.platform}")

    text = "今日はいい天気です。" * 20
    samples: list[int] = []
    for _ in range(ROUNDS):
        analyzer = Analyzer(MODEL)
        assert analyzer.analyze(text).tokens
        analyzer.close()
        del analyzer
        gc.collect()
        rss = current_rss()
        assert rss is not None
        samples.append(rss)

    first = samples[0]
    growth = [s - first for s in samples[1:]]
    mib = [round(s / 2**20, 1) for s in samples]
    assert max(growth) < MAX_GROWTH_BYTES, f"RSS after each round (MiB): {mib}"
