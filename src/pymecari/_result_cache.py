"""Persistent cache of processed records for ``pymecari preprocess --cache`` (SQLite).

A cache file maps ``(namespace, sha256(text))`` to the JSON of the output values of
one record. The namespace is a hash of everything the values depend on: the model
file (its SHA256), the requested fields and options, the user dictionary, the
pymecari version and the native library build. A run with different settings
therefore never reads entries written by another; they can share one file.

Only successful analyses are stored. The file uses SQLite's WAL mode, so several
processes may use it at the same time (writers wait for each other).
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
import time
from collections.abc import Iterable, Sequence
from pathlib import Path
from typing import Any

__all__ = ["ResultCache", "namespace_of"]

_SCHEMA = """
CREATE TABLE IF NOT EXISTS entries (
    ns BLOB NOT NULL,
    key BLOB NOT NULL,
    value TEXT NOT NULL,
    PRIMARY KEY (ns, key)
) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS namespaces (
    ns BLOB PRIMARY KEY,
    settings TEXT NOT NULL
) WITHOUT ROWID;
"""
#: Largest number of keys in one ``IN (...)`` query (SQLite's default variable limit is 32766).
_LOOKUP_CHUNK = 900
#: Seconds to wait for other processes (the connection's busy timeout, and the setup below).
_TIMEOUT = 60.0


def _setup(db: sqlite3.Connection, ns: bytes, settings: dict[str, Any]) -> None:
    """WAL mode, the schema and the namespace row.

    Switching a new file to WAL needs an exclusive lock and fails with "database is
    locked" at once, without the busy timeout, when another process opens the same
    new file at the same time (``preprocess --workers``): retry until it is done.
    """
    deadline = time.monotonic() + _TIMEOUT
    while True:
        try:
            db.execute("PRAGMA journal_mode=WAL")
            db.execute("PRAGMA synchronous=NORMAL")
            db.executescript(_SCHEMA)
            db.execute(
                "INSERT OR IGNORE INTO namespaces (ns, settings) VALUES (?, ?)",
                (ns, json.dumps(settings, sort_keys=True, ensure_ascii=False)),
            )
            return
        except sqlite3.OperationalError as exc:
            if "locked" not in str(exc) or time.monotonic() >= deadline:
                raise
            if db.in_transaction:
                db.rollback()
            time.sleep(0.05)


def namespace_of(settings: dict[str, Any]) -> bytes:
    """16-byte namespace id of ``settings`` (JSON-compatible)."""
    blob = json.dumps(settings, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(blob.encode("utf-8")).digest()[:16]


def text_key(text: str) -> bytes:
    """16-byte key of ``text`` (SHA-256 of its UTF-8, truncated)."""
    return hashlib.sha256(text.encode("utf-8", "surrogatepass")).digest()[:16]


class ResultCache:
    """One cache file opened for one namespace."""

    def __init__(self, path: str | Path, settings: dict[str, Any]) -> None:
        self.path = Path(path)
        self.ns = namespace_of(settings)
        self.hits = 0
        self.misses = 0
        self.stored = 0
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._db = sqlite3.connect(self.path, timeout=_TIMEOUT, isolation_level=None)
        try:
            _setup(self._db, self.ns, settings)
        except sqlite3.Error:
            self._db.close()
            raise
        self._pending: list[tuple[bytes, bytes, str]] = []

    def get_many(self, keys: Sequence[bytes]) -> dict[bytes, dict[str, Any]]:
        """Values of the cached ``keys`` (missing keys are absent)."""
        found: dict[bytes, dict[str, Any]] = {}
        unique = list(dict.fromkeys(keys))
        for i in range(0, len(unique), _LOOKUP_CHUNK):
            part = unique[i : i + _LOOKUP_CHUNK]
            marks = ",".join("?" * len(part))
            rows = self._db.execute(
                f"SELECT key, value FROM entries WHERE ns = ? AND key IN ({marks})",
                (self.ns, *part),
            )
            for key, value in rows:
                try:
                    record = json.loads(value)
                except (ValueError, TypeError, RecursionError) as exc:
                    raise sqlite3.DatabaseError("invalid JSON in a cached result") from exc
                if not isinstance(record, dict):
                    raise sqlite3.DatabaseError("expected an object in a cached result")
                found[bytes(key)] = record
        return found

    def count(self, hits: int, misses: int) -> None:
        self.hits += hits
        self.misses += misses

    def put(self, key: bytes, values: dict[str, Any]) -> None:
        """Queue ``values`` for ``key``; written by :meth:`flush`."""
        self._pending.append((self.ns, key, json.dumps(values, ensure_ascii=False)))

    def put_many(self, items: Iterable[tuple[bytes, dict[str, Any]]]) -> None:
        for key, values in items:
            self.put(key, values)

    def flush(self) -> None:
        """Write the queued entries in one transaction."""
        if not self._pending:
            return
        rows, self._pending = self._pending, []
        with self._db:
            self._db.execute("BEGIN IMMEDIATE")
            self._db.executemany(
                "INSERT OR IGNORE INTO entries (ns, key, value) VALUES (?, ?, ?)", rows
            )
        self.stored += len(rows)

    def close(self) -> None:
        try:
            self.flush()
        finally:
            self._db.close()

    def __enter__(self) -> ResultCache:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()
