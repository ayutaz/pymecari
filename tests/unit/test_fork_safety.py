"""Fork-safety checks for process-owned shared analyzers.

The production multiprocessing path uses ``spawn``.  These tests cover the
separate POSIX case where an application forks after importing pymecari or
after creating a shared Analyzer.  A child must discard the inherited shared
registry before it touches the inherited lock.
"""

from __future__ import annotations

import multiprocessing
import os
import threading
from typing import Any

import pytest

from pymecari import _native as native_mod
from pymecari import analyzer as analyzer_mod


class _FakeAnalyzer:
    """Small process-tagged stand-in; no model or native library is needed."""

    def __init__(self, model: str) -> None:
        self.model = model
        self.created_pid = os.getpid()
        self.closed = False

    def close(self) -> None:
        self.closed = True


_fork_engine_holder: dict[str, Any] = {}


def _child_engine_probe(queue: Any) -> None:
    try:
        _fork_engine_holder["engine"]._enter()
    except BaseException as exc:
        queue.put((type(exc).__name__, str(exc)))
    else:
        queue.put(("unexpected", "inherited engine was accepted"))


def _child_library_probe(queue: Any) -> None:
    try:
        native_mod.load_library()
    except BaseException as exc:
        queue.put((type(exc).__name__, str(exc)))
    else:
        queue.put(("ok", "library loaded"))


def _child_get_shared(queue: Any) -> None:
    """Fork target; the parent monkeypatches Analyzer before forking."""
    try:
        analyzer = analyzer_mod.get_shared_analyzer("prons")
        queue.put(("ok", analyzer.created_pid, os.getpid()))
    except BaseException as exc:  # report failures instead of hanging the parent
        queue.put(("error", type(exc).__name__, str(exc)))


@pytest.mark.skipif(os.name == "nt", reason="the fork start method is POSIX-only")
def test_shared_analyzer_fork_replaces_inherited_lock_and_registry(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A child can lazily create its own shared Analyzer even if the parent lock is held."""
    monkeypatch.setattr(analyzer_mod, "Analyzer", _FakeAnalyzer)
    monkeypatch.setattr(analyzer_mod, "_shared", {})
    analyzer_mod.get_shared_analyzer("prons")
    parent_pid = os.getpid()

    # If the child inherited the old lock, get_shared_analyzer() would block
    # forever.  The at-fork callback must replace it without acquiring it.
    inherited_lock = analyzer_mod._shared_lock
    inherited_lock.acquire()
    ctx = multiprocessing.get_context("fork")
    queue = ctx.Queue()
    process = ctx.Process(target=_child_get_shared, args=(queue,))
    try:
        process.start()
    finally:
        inherited_lock.release()
    process.join(5)
    if process.is_alive():
        process.kill()
        process.join(5)
        pytest.fail("fork child did not return; inherited shared lock was not reset")

    assert process.exitcode == 0
    result = queue.get(timeout=2)
    assert result[0] == "ok", result
    assert result[1] == result[2]  # child-created Analyzer belongs to the child
    assert result[1] != parent_pid


@pytest.mark.skipif(os.name == "nt", reason="the fork start method is POSIX-only")
def test_native_engine_fork_rejects_inherited_locked_wrapper() -> None:
    """The child resets a copied wrapper lock and rejects the parent handle."""
    engine = native_mod.NativeEngine.__new__(native_mod.NativeEngine)
    engine._owner_pid = os.getpid()
    engine._handle = 1
    engine._closed = False
    engine._inflight = 0
    engine._keepalive = ()
    engine._lock = threading.Lock()
    _fork_engine_holder["engine"] = engine
    engine._lock.acquire()
    ctx = multiprocessing.get_context("fork")
    queue = ctx.Queue()
    process = ctx.Process(target=_child_engine_probe, args=(queue,))
    try:
        process.start()
    finally:
        engine._lock.release()
    process.join(5)
    if process.is_alive():
        process.kill()
        process.join(5)
        pytest.fail("fork child did not return; inherited native wrapper lock was used")
    assert process.exitcode == 0
    result = queue.get(timeout=2)
    assert result[0] == "PymecariError", result
    assert "process boundary" in result[1]
    _fork_engine_holder.clear()


@pytest.mark.skipif(os.name == "nt", reason="the fork start method is POSIX-only")
def test_library_loader_resets_lock_after_fork(monkeypatch: pytest.MonkeyPatch) -> None:
    """A fork during lazy loading cannot inherit a permanently locked gate."""
    monkeypatch.setattr(native_mod, "_lib", None)
    monkeypatch.setattr(native_mod, "_candidate_paths", lambda: [])
    native_mod._lib_lock.acquire()
    ctx = multiprocessing.get_context("fork")
    queue = ctx.Queue()
    process = ctx.Process(target=_child_library_probe, args=(queue,))
    try:
        process.start()
    finally:
        native_mod._lib_lock.release()
    process.join(5)
    if process.is_alive():
        process.kill()
        process.join(5)
        pytest.fail("fork child did not return; inherited library lock was used")
    assert process.exitcode == 0
    result = queue.get(timeout=2)
    assert result[0] == "NativeLibraryError", result
    assert "could not load" in result[1]
