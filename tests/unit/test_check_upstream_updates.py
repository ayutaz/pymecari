"""Offline tests for the opt-in upstream monitor."""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "check_upstream_updates.py"
spec = importlib.util.spec_from_file_location("check_upstream_updates", SCRIPT)
assert spec is not None
assert spec.loader is not None
monitor = importlib.util.module_from_spec(spec)
spec.loader.exec_module(monitor)


def _inputs() -> tuple[dict, dict]:
    snapshot = {"upstream": {"revision": "a" * 40}}
    manifest = {
        "assets": [
            {
                "project": "google/mecari",
                "tag": "models-test",
                "filename": "mecari_readings.bin",
                "size": 3,
                "sha256": "b" * 64,
            }
        ]
    }
    return snapshot, manifest


def _responses(*, sha: str = "a" * 40, digest: str | None = "b" * 64) -> dict[str, dict]:
    return {
        "/commits/main": {"sha": sha},
        "/releases/latest": {"tag_name": "models-test"},
        "/releases/tags/models-test": {
            "assets": [
                {
                    "name": "mecari_readings.bin",
                    "size": 3,
                    **({"digest": f"sha256:{digest}"} if digest is not None else {}),
                }
            ]
        },
    }


def _fetch(responses: dict[str, dict]):
    def fetch(url: str, *, timeout: float):
        del timeout
        for suffix, value in sorted(responses.items(), key=lambda item: len(item[0]), reverse=True):
            if url.endswith(suffix):
                return value
        raise monitor.MonitorError("unexpected fixture URL")

    return fetch


def test_unchanged_report_is_complete_and_read_only() -> None:
    snapshot, manifest = _inputs()
    report = monitor.check_updates(
        snapshot,
        manifest,
        api_root="https://fixture.invalid",
        fetch_json=_fetch(_responses()),
    )
    assert report["status"] == "ok"
    assert all(check["status"] == "unchanged" for check in report["checks"])
    assert report["source"]["read_only"] is True
    assert report["errors"] == []


def test_revision_or_asset_drift_is_reported_without_mutation() -> None:
    snapshot, manifest = _inputs()
    responses = _responses(sha="c" * 40, digest="d" * 64)
    report = monitor.check_updates(snapshot, manifest, fetch_json=_fetch(responses))
    assert report["status"] == "drift"
    assert report["observed"]["upstream_revision"] == "c" * 40
    assert any(check["status"] == "changed" for check in report["checks"])


def test_latest_release_drift_is_reported() -> None:
    snapshot, manifest = _inputs()
    responses = _responses()
    responses["/releases/latest"] = {"tag_name": "models-newer"}
    report = monitor.check_updates(snapshot, manifest, fetch_json=_fetch(responses))
    assert report["status"] == "drift"
    latest = [check for check in report["checks"] if check["kind"] == "latest_release"]
    assert latest[0]["status"] == "changed"


def test_explicit_tenji_source_is_checked() -> None:
    snapshot, manifest = _inputs()
    tenji_sha = "c" * 40
    manifest["sources"] = [
        {"project": "google/mecari", "branch": "main", "revision": "a" * 40},
        {"project": "google/tenji", "branch": "main", "revision": tenji_sha},
    ]
    manifest["latest_release_tags"] = {
        "google/mecari": "models-test",
        "google/tenji": "models-tenji-test",
    }
    responses = _responses()
    responses["repos/google/tenji/commits/main"] = {"sha": tenji_sha}
    responses["repos/google/tenji/releases/latest"] = {"tag_name": "models-tenji-test"}
    report = monitor.check_updates(snapshot, manifest, fetch_json=_fetch(responses))
    assert report["status"] == "ok"
    assert any(
        check["project"] == "google/tenji" and check["kind"] == "revision"
        for check in report["checks"]
    )


def test_missing_digest_is_an_incomplete_error() -> None:
    snapshot, manifest = _inputs()
    report = monitor.check_updates(snapshot, manifest, fetch_json=_fetch(_responses(digest=None)))
    assert report["status"] == "error"
    assert "no GitHub SHA-256 digest" in report["errors"][0]


def test_http_failure_is_explicit_error() -> None:
    snapshot, manifest = _inputs()

    def fail(_url: str, *, timeout: float):
        del timeout
        raise monitor.MonitorError("GitHub API HTTP 503")

    report = monitor.check_updates(snapshot, manifest, fetch_json=fail)
    assert report["status"] == "error"
    assert report["errors"]
    assert "503" in report["errors"][0]


def test_manifest_requires_full_snapshot_sha() -> None:
    _snapshot, manifest = _inputs()
    with pytest.raises(monitor.MonitorError, match="full 40-character SHA"):
        monitor.check_updates({"upstream": {"revision": "short"}}, manifest, fetch_json=_fetch({}))
