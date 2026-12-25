"""Reconcile the native reports with final wheel bytes, then inventory and query OSV."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import urllib.request
import zipfile
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path

from ..generate_sbom import generate_sbom
from .check_dist import release_set_errors
from .native_inputs import LIBRARIES, license_inventory

CATALOG = Path(__file__).with_name("native_catalog.json")
OSV = "https://api.osv.dev/v1/querybatch"


def digest(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def check_wheel(path: Path, report: dict, catalog: dict, revision: str) -> list[str]:
    """Reject drift in source, links, license contents or packaged native library."""
    if (
        report["name"] != path.name
        or report["source_sha"] != revision
        or report["sha256"] != digest(path)
    ):
        raise ValueError(f"{path.name}: mismatched source or wheel")
    if (
        report["module_sha256"] not in catalog["modules"]
        or report["lock_sha256"] != catalog["lock"]
    ):
        raise ValueError("review changed module or lockfile before updating native_catalog.json")
    objects = report["configured_inputs"]
    counts = Counter(
        p.split("/external/", 1)[1].split("/")[0] if "/external/" in p else "workspace"
        for p in objects
    )
    if not counts or len(set(objects)) != len(objects) or dict(counts) != report["repositories"]:
        raise ValueError("inconsistent link inputs")
    known = catalog["repositories"]
    if unknown := counts.keys() - known.keys():
        raise ValueError(f"unreviewed dependencies: {sorted(unknown)}")
    required = set(known)
    if path.name.endswith(("-win_arm64.whl", "-win_amd64.whl")):
        required.discard("zlib+")
    if counts.keys() != required:
        raise ValueError("configured repository set differs from reviewed platform")
    with zipfile.ZipFile(path) as archive:
        (binary,) = [
            n for n in archive.namelist() if n in {"pymecari/_lib/" + lib for lib in LIBRARIES}
        ]
        if (
            report["target"] != "//pymecari_native:" + binary.split("/")[-1]
            or hashlib.sha256(archive.read(binary)).hexdigest() != report["wheel_library_sha256"]
        ):
            raise ValueError("packaged native library mismatch")
        bundled = license_inventory(report, archive)
        if bundled != report["bundled_license_sha256"] or any(
            not sha or sha != known[repo]["notice"] for repo, sha in bundled.items()
        ):
            raise ValueError("bundled license mismatch")
    return sorted(known[repo]["component"]["name"] for repo in counts)


def reconcile(dist: Path, inventory: dict, inputs: Path, revision: str) -> dict:
    catalog = json.loads(CATALOG.read_bytes())
    names = [entry["name"] for entry in inventory["artifacts"]]
    errors = release_set_errors(names)
    if errors or inventory["source_sha"] != revision:
        raise ValueError(f"invalid release set or revision: {errors}")
    archives = {item["name"]: item["sha256"] for item in inventory["artifacts"]}
    if any(Path(name).name != name or digest(dist / name) != sha for name, sha in archives.items()):
        raise ValueError("archive digest mismatch")
    mappings = {}
    for evidence in sorted(inputs.glob("native-inputs-*/native-inputs.json")):
        report = json.loads(evidence.read_bytes())
        name = report["name"]
        if name not in archives or not name.endswith(".whl") or name in mappings:
            raise ValueError("duplicate or unknown wheel report")
        mappings[name] = {
            "sha256": archives[name],
            "graph_sha256": digest(evidence),
            "components": check_wheel(dist / name, report, catalog, revision),
        }
    if set(mappings) != {n for n in names if n.endswith(".whl")}:
        raise ValueError("missing wheel report")
    return {
        "source_sha": revision,
        "components": [v["component"] for v in catalog["repositories"].values()],
        "artifact_components": mappings,
        "native_graph_resolved": False,
        "unresolved": [
            "Configured inputs only: review header-only code, toolchain and linker retention",
            "Source archive build closure and non-commit Bazel versions require separate review",
        ],
    }


def queries(manifest: dict, builds: dict) -> list[dict]:
    result = [
        {"commit": c["version"]}
        for c in manifest["components"]
        if re.fullmatch("[0-9a-f]{40}", c["version"])
    ]
    pairs = {(k, v) for versions in builds.values() for k, v in versions.items()}
    for name, version in sorted(pairs):
        result.append({"package": {"name": name, "ecosystem": "PyPI"}, "version": version})
    return result


def query_osv(batch: list[dict]) -> list[dict]:
    request = urllib.request.Request(
        OSV,
        data=json.dumps({"queries": batch}).encode(),
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(request, timeout=60) as response:
        return json.load(response)["results"]


def scan(batch: list[dict]) -> list[dict]:
    """Store every page next to its query. Reject partial and malformed responses."""
    pages = []
    seen = set()
    while batch:
        for item in batch:
            key = json.dumps(item, sort_keys=True)
            if key in seen:
                raise ValueError("repeated OSV query or page token")
            seen.add(key)
        results = query_osv(batch)
        if not isinstance(results, list) or len(results) != len(batch):
            raise ValueError("incomplete OSV response")
        following = []
        for query, result in zip(batch, results, strict=True):
            if not isinstance(result, dict) or set(result) - {"vulns", "next_page_token"}:
                raise ValueError("unexpected OSV response")
            if not isinstance(result.get("vulns", []), list) or any(
                not finding.get("id") for finding in result.get("vulns", [])
            ):
                raise ValueError("malformed OSV findings")
            pages.append({"query": query, "result": result})
            if token := result.get("next_page_token"):
                if not isinstance(token, str) or token == query.get("page_token"):
                    raise ValueError("invalid OSV page token")
                following.append(dict(query, page_token=token))
        batch = following
    return pages


def write(path: Path, data: dict) -> None:
    path.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n", encoding="utf8")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source-sha", required=True)
    parser.add_argument("--dist", type=Path, default=Path("dist"))
    parser.add_argument("--inputs", type=Path, default=Path("inputs"))
    parser.add_argument("--audit", type=Path, default=Path("audit.json"))
    parser.add_argument("--output", type=Path, default=Path("evidence"))
    args = parser.parse_args()
    inventory = json.loads(args.audit.read_bytes())
    manifest = reconcile(args.dist, inventory, args.inputs, args.source_sha)
    args.output.mkdir(parents=True, exist_ok=True)
    write(args.output / "components.json", manifest)
    builds = {}
    for directory in [*sorted(args.inputs.glob("native-inputs-*")), args.inputs / "sdist-inputs"]:
        record = json.loads((directory / "backend.json").read_bytes())
        if record["source_sha"] != args.source_sha or not all(
            record["packages"].get(k) for k in ("setuptools", "setuptools-scm", "wheel")
        ):
            raise ValueError("missing isolated build versions or mismatched revision")
        if set(record["packages"]) != {"setuptools", "setuptools-scm", "wheel"}:
            raise ValueError("unexpected backend package")
        builds[directory.name] = record["packages"]
    write(args.output / "builds.json", builds)
    document = generate_sbom(
        artifact_report=inventory,
        component_manifest=manifest,
        source_sha=args.source_sha,
        build_tools=[],
        test_commands=[],
        runtime=[],
    )
    write(args.output / "configured.spdx.json", document)
    print(
        "::warning::Configured inputs only. Complete native SBOM and advisory review remain required before approval."
    )
    pages = scan(queries(manifest, builds))
    write(
        args.output / "osv.json",
        {
            "endpoint": OSV,
            "source_sha": args.source_sha,
            "checked_at": datetime.now(UTC).isoformat(),
            "pages": pages,
            "scope": "Isolated Python build tools and configured native Git commit pins only",
        },
    )
    findings = sorted({v["id"] for p in pages for v in p["result"].get("vulns", [])})
    if findings:
        print(
            f"::warning::{len(findings)} unique advisory IDs require review before approval. See osv.json."
        )


if __name__ == "__main__":
    main()
