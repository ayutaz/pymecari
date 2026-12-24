#!/usr/bin/env python3
"""Opt-in, read-only monitor for upstream Mecari and model releases.

The normal audit in :mod:`scripts.audit_upstream` is intentionally offline.
This command is a separate network operation for maintainers.  It compares a
fixed inventory/model manifest with GitHub's public API and only writes the
requested JSON report; it never changes pins, downloads models, or publishes
anything.

Exit status is 0 when all checks are complete and unchanged, 1 when a complete
check found upstream drift, and 2 when a check could not be completed.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.error
import urllib.request
from collections import defaultdict
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

SCHEMA_VERSION = 1
DEFAULT_SOURCE_REPO = "google/mecari"
DEFAULT_API_ROOT = "https://api.github.com"
MAX_RESPONSE_BYTES = 4 * 1024 * 1024
SHA1_HEX_LENGTH = 40
SHA256_HEX_LENGTH = 64


class MonitorError(RuntimeError):
    """A network or manifest error that prevents a complete check."""


def _load_json(path: Path) -> dict[str, Any]:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise MonitorError(f"cannot read JSON manifest {path.name}: {exc}") from exc
    if not isinstance(value, dict):
        raise MonitorError(f"JSON manifest {path.name} must contain an object")
    return value


def _request_json(url: str, *, timeout: float) -> Any:
    headers = {
        "Accept": "application/vnd.github+json",
        "User-Agent": "pymecari-upstream-monitor/1",
        "X-GitHub-Api-Version": "2022-11-28",
    }
    token = os.environ.get("GITHUB_TOKEN")
    if token:
        headers["Authorization"] = f"Bearer {token}"
    request = urllib.request.Request(url, headers=headers)
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            body = response.read(MAX_RESPONSE_BYTES + 1)
    except urllib.error.HTTPError as exc:
        raise MonitorError(f"GitHub API HTTP {exc.code}") from exc
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise MonitorError(f"GitHub API request failed: {type(exc).__name__}") from exc
    if len(body) > MAX_RESPONSE_BYTES:
        raise MonitorError("GitHub API response exceeded size limit")
    try:
        return json.loads(body.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise MonitorError("GitHub API returned invalid JSON") from exc


def _api_url(api_root: str, path: str) -> str:
    return api_root.rstrip("/") + "/" + path.lstrip("/")


def _asset_map(release: Any) -> dict[str, dict[str, Any]]:
    if not isinstance(release, dict) or not isinstance(release.get("assets"), list):
        raise MonitorError("release response has no valid assets list")
    result: dict[str, dict[str, Any]] = {}
    for asset in release["assets"]:
        if isinstance(asset, dict) and isinstance(asset.get("name"), str):
            result[asset["name"]] = asset
    return result


def _expected_revision(snapshot: dict[str, Any], repo: str) -> str:
    upstream = snapshot.get("upstream")
    if not isinstance(upstream, dict):
        raise MonitorError("snapshot has no upstream object")
    revision = upstream.get("revision")
    if not isinstance(revision, str) or len(revision) != SHA1_HEX_LENGTH:
        raise MonitorError("snapshot upstream.revision must be a full 40-character SHA")
    snapshot_repo = snapshot.get("upstream_repo")
    if snapshot_repo is not None and snapshot_repo != repo:
        raise MonitorError("snapshot upstream_repo does not match --repo")
    return revision


def _source_specs(
    snapshot: dict[str, Any], manifest: dict[str, Any], repo: str, branch: str
) -> list[dict[str, str]]:
    """Return explicit source pins, retaining compatibility with old manifests."""

    configured = manifest.get("sources")
    if configured is None:
        return [{"project": repo, "branch": branch, "revision": _expected_revision(snapshot, repo)}]
    if not isinstance(configured, list) or not configured:
        raise MonitorError("model manifest sources must be a non-empty list")
    result: list[dict[str, str]] = []
    for source in configured:
        if not isinstance(source, dict):
            raise MonitorError("model manifest source is not an object")
        project = source.get("project")
        source_branch = source.get("branch", branch)
        revision = source.get("revision")
        if not all(
            isinstance(value, str) and value for value in (project, source_branch, revision)
        ):
            raise MonitorError("model manifest source requires project, branch, and revision")
        if len(revision) != SHA1_HEX_LENGTH:
            raise MonitorError(f"source {project} revision must be a full 40-character SHA")
        result.append({"project": project, "branch": source_branch, "revision": revision})
    return sorted(result, key=lambda item: (item["project"], item["branch"]))


def _latest_release_tags(
    manifest: dict[str, Any], groups: dict[tuple[str, str], list[dict[str, Any]]]
) -> dict[str, str]:
    configured = manifest.get("latest_release_tags")
    if configured is not None:
        if not isinstance(configured, dict) or not all(
            isinstance(key, str) and isinstance(value, str) and value
            for key, value in configured.items()
        ):
            raise MonitorError("latest_release_tags must map project names to tags")
        return dict(sorted(configured.items()))
    # Legacy manifests have no explicit latest marker.  Model release tags are
    # date based, so lexical max is deterministic and does not select a source
    # release such as v0.1.0 by accident.
    tags: dict[str, list[str]] = defaultdict(list)
    for project, tag in groups:
        tags[project].append(tag)
    return {project: max(values) for project, values in sorted(tags.items())}


def check_updates(  # noqa: PLR0912, PLR0913, PLR0915
    snapshot: dict[str, Any],
    manifest: dict[str, Any],
    *,
    repo: str = DEFAULT_SOURCE_REPO,
    branch: str = "main",
    api_root: str = DEFAULT_API_ROOT,
    timeout: float = 15.0,
    fetch_json=_request_json,
) -> dict[str, Any]:
    """Check GitHub without mutating local state.

    ``fetch_json`` is injectable so tests can use a local deterministic API
    fixture and never require network access.
    """

    assets = manifest.get("assets")
    if not isinstance(assets, list) or not assets:
        raise MonitorError("model manifest has no assets")
    groups: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
    for item in assets:
        if not isinstance(item, dict):
            raise MonitorError("model manifest contains a non-object asset")
        project = item.get("project")
        tag = item.get("tag")
        filename = item.get("filename")
        if not all(isinstance(value, str) and value for value in (project, tag, filename)):
            raise MonitorError("model asset requires project, tag, and filename")
        # Tenji and other projects are checked through the same read-only API,
        # but are never silently treated as Mecari assets.
        groups[(project, tag)].append(item)
    sources = _source_specs(snapshot, manifest, repo, branch)
    latest_tags = _latest_release_tags(manifest, groups)

    report: dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        "checked_at": datetime.now(UTC).isoformat(),
        "status": "ok",
        "source": {
            "api_root": api_root,
            "repository": repo,
            "branch": branch,
            "read_only": True,
        },
        "expected": {
            "upstream_revision": next(
                source["revision"] for source in sources if source["project"] == repo
            ),
            "sources": sources,
            "latest_release_tags": latest_tags,
        },
        "observed": {},
        "checks": [],
        "errors": [],
    }

    def fail(message: str) -> None:
        report["errors"].append(message)
        report["status"] = "error"

    for source in sources:
        project = source["project"]
        source_branch = source["branch"]
        expected_revision = source["revision"]
        try:
            commit_url = _api_url(api_root, f"repos/{project}/commits/{source_branch}")
            commit = fetch_json(commit_url, timeout=timeout)
            observed_revision = commit.get("sha") if isinstance(commit, dict) else None
            if not isinstance(observed_revision, str) or len(observed_revision) != SHA1_HEX_LENGTH:
                raise MonitorError("commit response has no full SHA")
            if project == repo:
                report["observed"]["upstream_revision"] = observed_revision
            revision_state = "unchanged" if observed_revision == expected_revision else "changed"
            report["checks"].append(
                {
                    "kind": "revision",
                    "endpoint": commit_url,
                    "project": project,
                    "branch": source_branch,
                    "status": revision_state,
                    "expected": expected_revision,
                    "observed": observed_revision,
                }
            )
            if revision_state == "changed":
                report["status"] = "drift"
        except MonitorError as exc:
            fail(f"{project}@{source_branch}: {exc}")

    for project, expected_tag in latest_tags.items():
        try:
            latest_url = _api_url(api_root, f"repos/{project}/releases/latest")
            latest = fetch_json(latest_url, timeout=timeout)
            observed_tag = latest.get("tag_name") if isinstance(latest, dict) else None
            if not isinstance(observed_tag, str) or not observed_tag:
                raise MonitorError("latest release response has no tag_name")
            release_state = "unchanged" if observed_tag == expected_tag else "changed"
            report["checks"].append(
                {
                    "kind": "latest_release",
                    "endpoint": latest_url,
                    "project": project,
                    "status": release_state,
                    "expected": expected_tag,
                    "observed": observed_tag,
                }
            )
            if release_state == "changed":
                report["status"] = "drift"
        except MonitorError as exc:
            fail(f"{project}@latest: {exc}")

    for (project, tag), expected_assets in sorted(groups.items()):
        try:
            release_url = _api_url(api_root, f"repos/{project}/releases/tags/{tag}")
            release = fetch_json(release_url, timeout=timeout)
            observed_assets = _asset_map(release)
            release_result: dict[str, Any] = {
                "kind": "release_assets",
                "endpoint": release_url,
                "project": project,
                "tag": tag,
                "status": "unchanged",
                "assets": [],
            }
            for expected in sorted(expected_assets, key=lambda item: item["filename"]):
                filename = expected["filename"]
                observed = observed_assets.get(filename)
                if observed is None:
                    raise MonitorError(f"release {project}@{tag} is missing asset {filename}")
                expected_size = expected.get("size")
                actual_size = observed.get("size")
                digest = observed.get("digest")
                expected_sha = expected.get("sha256") or expected.get("bin_sha256")
                if not isinstance(actual_size, int) or not isinstance(expected_size, int):
                    raise MonitorError(f"asset {filename} has no numeric size")
                if not isinstance(digest, str) or not digest.startswith("sha256:"):
                    raise MonitorError(f"asset {filename} has no GitHub SHA-256 digest")
                observed_sha = digest.removeprefix("sha256:").lower()
                if not isinstance(expected_sha, str) or len(expected_sha) != SHA256_HEX_LENGTH:
                    raise MonitorError(f"asset {filename} has no expected SHA-256")
                state = "unchanged"
                if actual_size != expected_size or observed_sha != expected_sha.lower():
                    state = "changed"
                    release_result["status"] = "drift"
                    report["status"] = "drift"
                release_result["assets"].append(
                    {
                        "filename": filename,
                        "status": state,
                        "expected_size": expected_size,
                        "observed_size": actual_size,
                        "expected_sha256": expected_sha.lower(),
                        "observed_sha256": observed_sha,
                    }
                )
            report["checks"].append(release_result)
        except MonitorError as exc:
            fail(f"{project}@{tag}: {exc}")
    return report


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--snapshot", type=Path, required=True, help="fixed offline inventory JSON")
    parser.add_argument(
        "--manifest", type=Path, required=True, help="verified model asset manifest JSON"
    )
    parser.add_argument("--output", type=Path, required=True, help="JSON report path")
    parser.add_argument("--repo", default=DEFAULT_SOURCE_REPO)
    parser.add_argument("--branch", default="main")
    parser.add_argument("--api-root", default=DEFAULT_API_ROOT, help=argparse.SUPPRESS)
    parser.add_argument("--timeout", type=float, default=15.0)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    try:
        report = check_updates(
            _load_json(args.snapshot),
            _load_json(args.manifest),
            repo=args.repo,
            branch=args.branch,
            api_root=args.api_root,
            timeout=args.timeout,
        )
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(
            json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
    except MonitorError as exc:
        print(f"check_upstream_updates: {exc}", file=sys.stderr)
        return 2
    print(json.dumps({"status": report["status"], "output": str(args.output)}, ensure_ascii=False))
    return 0 if report["status"] == "ok" else (1 if report["status"] == "drift" else 2)


if __name__ == "__main__":
    raise SystemExit(main())
