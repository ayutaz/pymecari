"""Disk-backed review index for large preprocessing outputs.

The regular dictionary review helpers intentionally stream their input but keep
the review result in a JSONL/Parquet output.  This module adds an opt-in SQLite
sidecar for datasets that need repeated paging and incremental decisions.  When
an Analyzer is provided, each row is scored by both ``analyze_nbest`` and
``analyze_ambiguity`` while the source remains streamed. Scores are retained as
model output, never treated as calibrated confidence values.
"""

from __future__ import annotations

import hashlib
import json
import os
import sqlite3
import tempfile
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from .review import read_rows

SCHEMA_VERSION = 1
STATUSES = ("pending", "approved", "rejected", "deferred")
DEFAULT_PAGE_SIZE = 100
MAX_PAGE_SIZE = 10_000
MAX_CANDIDATES = 64
_JSON = json.dumps


def _json(value: Any) -> str | None:
    if value is None:
        return None
    return _JSON(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def _source_hash(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _fingerprint(value: Any) -> str:
    """Return a stable digest for resume-critical configuration."""

    payload = _JSON(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _check_fingerprint(index: ReviewIndex, key: str, value: str, resume: bool) -> None:
    previous = index.get_meta(key)
    if previous and resume and previous != value:
        label = key.removesuffix("_fingerprint").replace("_", " ")
        index.close()
        raise ValueError(f"review index {label} differs; use --replace for a new review")


@contextmanager
def _close_on_error(index: ReviewIndex) -> Iterator[None]:
    try:
        yield
    except BaseException:
        index.close()
        raise


def _validate_replace_target(source: Path, destination: Path) -> None:
    if source.resolve() == destination.resolve():
        raise ValueError("source and review database must be different files")
    if destination.is_symlink() or not destination.is_file():
        raise ValueError("--replace requires an existing regular pymecari SQLite sidecar")
    _validate_database(destination)


def _validate_database(destination: Path) -> None:
    with destination.open("rb") as stream:
        if stream.read(16) != b"SQLite format 3\x00":
            raise ValueError("--replace refuses a non-SQLite destination")
    try:
        connection = sqlite3.connect(destination)
        try:
            row = connection.execute(
                "SELECT value FROM review_meta WHERE key='schema_version'"
            ).fetchone()
        finally:
            connection.close()
    except sqlite3.DatabaseError as exc:
        raise ValueError("--replace refuses an invalid SQLite destination") from exc
    if row is None or str(row[0]) != str(SCHEMA_VERSION):
        raise ValueError("--replace refuses a non-pymecari SQLite destination")


def _flagged(row: Mapping[str, Any]) -> tuple[bool, str | None]:
    if row.get("error"):
        return True, "error"
    ambiguity = row.get("ambiguity")
    if isinstance(ambiguity, Mapping):
        if ambiguity.get("spans") or ambiguity.get("truncated"):
            return True, "ambiguity"
    elif ambiguity not in (None, False, [], ""):
        return True, "ambiguity"
    candidates = row.get("candidates")
    if isinstance(candidates, (list, tuple)) and len(candidates) > 1:
        readings = {
            item.get("pron") or item.get("reading")
            for item in candidates
            if isinstance(item, Mapping)
        }
        if len(readings) > 1:
            return True, "multiple_candidates"
    return bool(row.get("review")), str(row.get("review_reason")) if row.get("review") else None


def _row_payload(row: Mapping[str, Any]) -> dict[str, Any]:
    flagged, reason = _flagged(row)
    return {
        "text": row.get("text"),
        "status": "pending" if flagged else "deferred",
        "reason": reason,
        # Raw candidate scores are retained inside ``candidates``.  They are
        # model scores, never calibrated confidence values.
        "confidence": None,
        "candidates": _json(row.get("candidates")),
        "ambiguity": _json(row.get("ambiguity")),
        "error": str(row.get("error")) if row.get("error") else None,
    }


class ReviewIndex:
    """An incremental, stable-id review index backed by one SQLite file."""

    def __init__(self, path: str | Path):
        self.path = Path(path)
        if self.path.is_symlink():
            raise ValueError("refusing a linked review database")
        if self.path.exists() and self.path.stat().st_size:
            _validate_database(self.path)
        self.db = sqlite3.connect(self.path, timeout=30)
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA foreign_keys=ON")
        self.db.execute("PRAGMA busy_timeout=30000")
        self._ensure_schema()

    def _ensure_schema(self) -> None:
        self.db.executescript(
            """
            CREATE TABLE IF NOT EXISTS review_meta (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS review_records (
                id TEXT PRIMARY KEY,
                ordinal INTEGER NOT NULL UNIQUE,
                text TEXT NOT NULL,
                status TEXT NOT NULL CHECK(status IN ('pending','approved','rejected','deferred')),
                reason TEXT,
                confidence REAL,
                candidates TEXT,
                ambiguity TEXT,
                error TEXT,
                updated_at TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS review_records_status_ordinal
                ON review_records(status, ordinal);
            CREATE TABLE IF NOT EXISTS review_seen (id TEXT PRIMARY KEY);
            """
        )
        existing = self.get_meta("schema_version")
        if existing is None:
            self.set_meta("schema_version", str(SCHEMA_VERSION))
        elif existing != str(SCHEMA_VERSION):
            raise ValueError(f"unsupported review index schema: {existing}")

    def close(self) -> None:
        self.db.close()

    def __enter__(self) -> ReviewIndex:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    def get_meta(self, key: str) -> str | None:
        row = self.db.execute("SELECT value FROM review_meta WHERE key=?", (key,)).fetchone()
        return None if row is None else str(row[0])

    def set_meta(self, key: str, value: str) -> None:
        self.db.execute(
            "INSERT INTO review_meta(key,value) VALUES(?,?) "
            "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
            (key, value),
        )
        self.db.commit()

    @classmethod
    def ingest(  # noqa: PLR0912, PLR0913, PLR0915
        cls,
        source: str | Path,
        database: str | Path,
        *,
        id_field: str = "id",
        text_field: str = "text",
        resume: bool = True,
        replace: bool = False,
        analyzer: Any | None = None,
        k: int = 5,
        num_threads: int | None = None,
        config: Mapping[str, Any] | None = None,
    ) -> ReviewIndex:
        """Stream *source* into a sidecar, preserving existing decisions on resume.

        Rows must have unique, non-empty string IDs and text. Completed rows
        retain their human decisions. Failed rows are retried. The source
        digest and configuration must match when resuming.
        """

        src, dest = Path(source), Path(database)
        if not src.is_file():
            raise FileNotFoundError(src)
        if isinstance(k, bool) or not isinstance(k, int) or not 1 <= k <= MAX_CANDIDATES:
            raise ValueError(f"k must be an integer from 1 through {MAX_CANDIDATES}")
        if dest.exists() and src.samefile(dest):
            raise ValueError("source and review database must be different files")
        if replace and dest.exists():
            _validate_replace_target(src, dest)
            resume = False
        dest.parent.mkdir(parents=True, exist_ok=True)
        source_digest = _source_hash(src)
        index = cls(dest)
        previous = index.get_meta("source_sha256")
        if previous and previous != source_digest and resume:
            index.close()
            raise ValueError("review index source differs; use --replace for a new review")
        if not resume:
            index.db.execute("DELETE FROM review_records")
            index.db.execute("DELETE FROM review_meta WHERE key != 'schema_version'")
            index.db.commit()
        model_info = getattr(analyzer, "model_info", None) if analyzer is not None else None
        model_to_dict = getattr(model_info, "to_dict", None)
        identity = model_to_dict() if callable(model_to_dict) else model_info
        if isinstance(identity, dict) and not identity.get("sha256") and identity.get("path"):
            with _close_on_error(index):
                identity = {**identity, "sha256": _source_hash(Path(identity["path"]))}
        if isinstance(identity, dict) and identity.get("sha256"):
            # Moving a verified cache leaves the model contents unchanged.
            identity = {key: value for key, value in identity.items() if key != "path"}
        model_fingerprint = _fingerprint(identity)
        config_fingerprint = _fingerprint(
            {
                "parameters": {"k": k, "num_threads": num_threads},
                "fields": [id_field, text_field],
                "analyze": analyzer is not None,
                "config": dict(config) if config else {},
            }
        )
        _check_fingerprint(index, "model_fingerprint", model_fingerprint, resume)
        _check_fingerprint(index, "config_fingerprint", config_fingerprint, resume)
        index.set_meta("source_sha256", source_digest)
        index.set_meta("source", str(src.name))
        index.set_meta("id_field", id_field)
        index.set_meta("text_field", text_field)
        index.set_meta("model_fingerprint", model_fingerprint)
        index.set_meta("config_fingerprint", config_fingerprint)
        index.set_meta("candidate_count", str(k))
        index.set_meta(
            "analysis_mode", "analyze_nbest+analyze_ambiguity" if analyzer else "precomputed"
        )
        # A checkpoint is only marked complete after the final source row.  A
        # bounded commit interval lets a killed process be rerun without
        # keeping the whole input transaction in memory.
        index.set_meta("complete", "0")
        with _close_on_error(index), index.db:
            index.db.execute("DELETE FROM review_seen")
            for number, raw in enumerate(read_rows(src, all_columns=True), 1):
                if not isinstance(raw, Mapping):
                    raise ValueError(f"row {number}: expected an object")
                key, text = raw.get(id_field), raw.get(text_field)
                if not isinstance(key, str) or not key:
                    raise ValueError(f"row {number}: expected a non-empty string {id_field!r}")
                try:
                    index.db.execute("INSERT INTO review_seen(id) VALUES(?)", (key,))
                except sqlite3.IntegrityError:
                    raise ValueError(f"row {number}: duplicate id {key!r}") from None
                if not isinstance(text, str):
                    raise ValueError(f"row {number}: expected a string {text_field!r}")
                old = index.db.execute(
                    "SELECT status, ordinal, error FROM review_records WHERE id=?", (key,)
                ).fetchone()
                if old is not None and resume and old["error"] is None:
                    if number % 256 == 0:
                        index.db.commit()
                    continue
                enriched = dict(raw)
                enriched["text"] = text
                if analyzer is not None:
                    try:
                        candidates = analyzer.analyze_nbest(text, k=k)
                        summarize = getattr(analyzer, "_ambiguity_from_candidates", None)
                        ambiguity = (
                            summarize(text, candidates)
                            if callable(summarize)
                            else analyzer.analyze_ambiguity(text, k=k)
                        )
                        enriched["candidates"] = [candidate.to_dict() for candidate in candidates]
                        enriched["ambiguity"] = ambiguity.to_dict()
                    except Exception as exc:  # model failures are reviewable rows
                        enriched["error"] = f"{type(exc).__name__}: {exc}"
                payload = _row_payload(enriched)
                status = old["status"] if old is not None and resume else payload["status"]
                index.db.execute(
                    """INSERT INTO review_records
                    (id,ordinal,text,status,reason,confidence,candidates,ambiguity,error,updated_at)
                    VALUES (?,?,?,?,?,?,?,?,?,?)
                    ON CONFLICT(id) DO UPDATE SET text=excluded.text, reason=excluded.reason,
                      confidence=excluded.confidence,candidates=excluded.candidates,
                      ambiguity=excluded.ambiguity,error=excluded.error,updated_at=excluded.updated_at""",
                    (
                        key,
                        number,
                        text,
                        status,
                        payload["reason"],
                        payload["confidence"],
                        payload["candidates"],
                        payload["ambiguity"],
                        payload["error"],
                        _now(),
                    ),
                )
                if number % 256 == 0:
                    index.db.commit()
            index.db.execute(
                "INSERT INTO review_meta(key,value) VALUES('complete','1') "
                "ON CONFLICT(key) DO UPDATE SET value='1'"
            )
            index.db.execute("DELETE FROM review_seen")
        index.db.commit()
        return index

    def page(
        self, *, offset: int = 0, limit: int = DEFAULT_PAGE_SIZE, status: str | None = None
    ) -> list[dict[str, Any]]:
        if offset < 0 or limit <= 0 or limit > MAX_PAGE_SIZE:
            raise ValueError("offset must be non-negative and limit must be between 1 and 10000")
        if status is not None and status not in STATUSES:
            raise ValueError(f"unknown review status: {status}")
        where, params = ("WHERE status=?", [status]) if status else ("", [])
        rows = self.db.execute(
            f"SELECT * FROM review_records {where} ORDER BY ordinal LIMIT ? OFFSET ?",
            (*params, limit, offset),
        )
        return [dict(row) for row in rows]

    def set_status(self, record_id: str, status: str) -> None:
        if status not in STATUSES:
            raise ValueError(f"unknown review status: {status}")
        with self.db:
            cursor = self.db.execute(
                "UPDATE review_records SET status=?,updated_at=? WHERE id=?",
                (status, _now(), record_id),
            )
            if cursor.rowcount != 1:
                raise KeyError(record_id)

    def summary(self) -> dict[str, Any]:
        rows = self.db.execute(
            "SELECT status,COUNT(*) AS count FROM review_records GROUP BY status"
        )
        counts = {status: 0 for status in STATUSES}
        counts.update({str(row["status"]): row["count"] for row in rows})
        return {
            "schema_version": SCHEMA_VERSION,
            "source_sha256": self.get_meta("source_sha256"),
            "complete": self.get_meta("complete") == "1",
            "records": sum(counts.values()),
            "statuses": counts,
        }

    def export(self, destination: str | Path, *, status: str | None = "pending") -> int:
        dest = Path(destination)
        if dest.exists():
            raise FileExistsError(dest)
        total = 0
        with tempfile.TemporaryDirectory(dir=dest.parent or Path(".")) as folder:
            staged = Path(folder) / dest.name
            with staged.open("w", encoding="utf-8", newline="\n") as stream:
                where, params = ("WHERE status=?", [status]) if status else ("", [])
                rows = self.db.execute(
                    f"SELECT * FROM review_records {where} ORDER BY ordinal", params
                )
                for record in rows:
                    stream.write(
                        _JSON(dict(record), ensure_ascii=False, separators=(",", ":")) + "\n"
                    )
                    total += 1
            os.link(staged, dest)
        return total


def create_index(*args: Any, **kwargs: Any) -> ReviewIndex:
    """Functional alias for :meth:`ReviewIndex.ingest`."""

    return ReviewIndex.ingest(*args, **kwargs)


__all__ = ["SCHEMA_VERSION", "STATUSES", "ReviewIndex", "create_index"]
