#!/usr/bin/env python3
"""Generate a deterministic SPDX 2.3 JSON report for a pymecari build.

The input component manifest is deliberately explicit.  Missing native/Bazel
components make the resulting SPDX document incomplete; the script never
silently turns an archive inventory into a complete SBOM.
"""

from __future__ import annotations

import argparse
import json
import re
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

if __package__:
    from .ci.check_dist import release_set_errors
else:
    from ci.check_dist import release_set_errors

LOCAL_PATH = re.compile(
    r"(?:[A-Za-z]:)?[/\\](?:Users|home|private|\.cache)(?:[/\\][^\s,;]*)*", re.I
)


def _public_text(value: object) -> str:
    text = str(value)
    return LOCAL_PATH.sub("<local-path>", text)


def _spdx_id(prefix: str, value: str) -> str:
    safe = re.sub(r"[^A-Za-z0-9.-]+", "-", value).strip("-") or "component"
    return f"SPDXRef-{prefix}-{safe}"


def _sha256_checksum(value: str) -> list[dict[str, str]]:
    if not isinstance(value, str) or not re.fullmatch(r"[0-9a-fA-F]{64}", value):
        raise ValueError(f"expected a SHA-256 digest, got {value!r}")
    return [{"algorithm": "SHA256", "checksumValue": value.lower()}]


def _package(  # noqa: PLR0913
    *,
    spdx_id: str,
    name: str,
    version: str,
    license_name: str,
    checksum: str | None = None,
    source: str | None = None,
    supplier: str = "NOASSERTION",
) -> dict[str, Any]:
    package: dict[str, Any] = {
        "SPDXID": spdx_id,
        "name": _public_text(name),
        "versionInfo": _public_text(version),
        "downloadLocation": _public_text(source) if source else "NOASSERTION",
        "filesAnalyzed": False,
        "licenseConcluded": license_name or "NOASSERTION",
        "licenseDeclared": license_name or "NOASSERTION",
        "copyrightText": "NOASSERTION",
        "supplier": _public_text(supplier),
    }
    if checksum is not None:
        package["checksums"] = _sha256_checksum(checksum)
    return package


def _known(value: Any) -> bool:
    return isinstance(value, str) and value.strip().lower() not in {"", "unknown", "noassertion"}


def generate_sbom(  # noqa: PLR0913
    *,
    artifact_report: dict[str, Any],
    component_manifest: dict[str, Any],
    source_sha: str,
    build_tools: list[str],
    test_commands: list[str],
    runtime: list[str],
    complete_requested: bool = False,
) -> dict[str, Any]:
    if not re.fullmatch(r"[0-9a-fA-F]{40}", source_sha):
        raise ValueError("source_sha must be a full 40-character Git SHA")
    unresolved = component_manifest.get("unresolved", [])
    if not isinstance(unresolved, list) or not all(isinstance(item, str) for item in unresolved):
        raise ValueError("component manifest unresolved must be a list of strings")
    graph_resolved = component_manifest.get("native_graph_resolved", False) is True
    source_sha = source_sha.lower()
    for data in (component_manifest, artifact_report):
        if "source_sha" in data and data["source_sha"] != source_sha:
            raise ValueError("source_sha mismatch between build inputs")

    components = component_manifest.get("components", [])
    if not isinstance(components, list):
        raise ValueError("components must be a list")
    by_name: dict[str, str] = {}
    evidence = component_manifest.get("artifact_components", {})
    if not isinstance(evidence, dict):
        raise ValueError("artifact_components must be an object keyed by archive name")
    if evidence and any("source_sha" not in data for data in (component_manifest, artifact_report)):
        raise ValueError("source_sha required for artifact dependency mappings")
    packages: list[dict[str, Any]] = []
    extracted: dict[str, str] = {}
    for component in components:
        if not isinstance(component, dict) or not isinstance(component.get("name"), str):
            raise ValueError("each component must be an object with a name")
        name = component["name"]
        component_id = _spdx_id("Component", name)
        if not name.strip() or component_id in by_name.values():
            raise ValueError("missing or ambiguous component identifier")
        by_name[name] = component_id
        license_id = component.get("license", "")
        if str(license_id).startswith("LicenseRef-"):
            text = component.get("license_text")
            if (
                not isinstance(text, str)
                or not text.strip()
                or extracted.setdefault(license_id, text) != text
            ):
                raise ValueError("missing or conflicting extracted license text")
        packages.append(
            _package(
                spdx_id=component_id,
                name=name,
                version=str(component.get("version", "unknown")),
                license_name=str(component.get("license", "NOASSERTION")),
                checksum=component.get("sha256"),
                source=component.get("source"),
                supplier=str(component.get("supplier", "NOASSERTION")),
            )
        )
    artifacts = artifact_report.get("artifacts", [])
    if not isinstance(artifacts, list) or not artifacts:
        raise ValueError("artifact report must contain at least one artifact")
    relationships: list[dict[str, str]] = []
    document_refs: list[str] = []
    names: list[str] = []
    referenced: set[str] = set()
    for artifact in artifacts:
        name = artifact.get("name")
        if not isinstance(name, str) or not name or "/" in name or "\\" in name:
            raise ValueError("artifact names must be archive basenames")
        artifact_id = _spdx_id("Artifact", name)
        if artifact_id in document_refs:
            raise ValueError("ambiguous artifact identifier")
        names.append(name)
        document_refs.append(artifact_id)
        metadata = artifact.get("metadata", {})
        digest = str(artifact.get("sha256", ""))
        packages.append(
            _package(
                spdx_id=artifact_id,
                name=name,
                version=str(metadata.get("version", "unknown")),
                license_name=metadata.get("license-expression")
                or metadata.get("license", "NOASSERTION"),
                checksum=digest,
            )
        )
        if name not in evidence:
            continue
        entry = evidence[name]
        if not isinstance(entry, dict) or entry.get("sha256") != digest:
            raise ValueError(f"artifact checksum mismatch: {name}")
        graph_digest = str(entry.get("graph_sha256", ""))
        _sha256_checksum(graph_digest)
        packages[-1]["comment"] = f"Dependency graph SHA-256: {graph_digest}"
        dependencies = entry.get("components")
        if not isinstance(dependencies, list) or not dependencies:
            raise ValueError(f"missing component list: {name}")
        for dependency in dependencies:
            if not isinstance(dependency, str) or dependency not in by_name:
                raise ValueError(f"unknown component for {name}")
            referenced.add(dependency)
            relationships.append(
                {
                    "spdxElementId": artifact_id,
                    "relationshipType": "DEPENDS_ON",
                    "relatedSpdxElement": by_name[dependency],
                }
            )

    complete = (
        graph_resolved
        and component_manifest.get("unresolved") == []
        and component_manifest.get("source_sha") == artifact_report.get("source_sha") == source_sha
        and bool(by_name)
        and referenced == set(by_name)
        and set(names) == set(evidence)
        and all(
            item.get("forbidden") == []
            and item.get("warnings") == []
            and item.get("metadata", {}).get("name") == "pymecari"
            and _known(item["metadata"].get("version"))
            and item["name"].removeprefix("pymecari-").removesuffix(".tar.gz").split("-")[0]
            == item["metadata"]["version"]
            and _known(
                item["metadata"].get("license-expression") or item["metadata"].get("license")
            )
            for item in artifacts
        )
        and all(_known(item.get(field)) for item in components for field in ("version", "license"))
        and not release_set_errors(names)
    )
    if complete_requested and not complete:
        raise ValueError(
            "complete SBOM requires matching source revisions, all release archives, "
            "resolved per-archive graphs, versions, licenses and no outstanding findings"
        )

    for index, tool in enumerate(build_tools):
        tool_id = _spdx_id(f"BuildTool{index}", tool)
        packages.append(
            _package(
                spdx_id=tool_id, name=tool, version="recorded-command", license_name="NOASSERTION"
            )
        )
        for artifact_id in document_refs:
            relationships.append(
                {
                    "spdxElementId": tool_id,
                    "relationshipType": "BUILD_DEPENDENCY_OF",
                    "relatedSpdxElement": artifact_id,
                }
            )

    completeness = "complete" if complete else "incomplete; release evidence missing or unresolved"
    now = datetime.now(UTC).replace(microsecond=0).isoformat().replace("+00:00", "Z")
    namespace = f"https://github.com/ayutaz/pymecari/spdx/{source_sha.lower()}"
    comment = " ".join(
        [
            f"Completeness: {completeness}.",
            f"Source revision: {source_sha.lower()}.",
            "Archive package contents are represented; native/Bazel closure is only represented "
            "when supplied in the component manifest.",
            f"Runtime: {_public_text('; '.join(runtime)) or 'not recorded'}.",
            f"Tests: {_public_text('; '.join(test_commands)) or 'not recorded'}.",
            f"Unresolved: {_public_text('; '.join(unresolved)) or 'none recorded'}.",
        ]
    )
    return {
        "spdxVersion": "SPDX-2.3",
        "dataLicense": "CC0-1.0",
        "SPDXID": "SPDXRef-DOCUMENT",
        "name": f"pymecari-{source_sha[:12]}",
        "documentNamespace": namespace,
        "creationInfo": {
            "created": now,
            "creators": ["Tool: pymecari-generate-sbom"],
            "comment": comment,
        },
        "packages": packages,
        "relationships": relationships,
        "documentDescribes": document_refs,
        "hasExtractedLicensingInfos": [
            {"licenseId": key, "extractedText": text} for key, text in sorted(extracted.items())
        ],
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--artifact-report", type=Path, required=True)
    parser.add_argument("--components", type=Path, required=True)
    parser.add_argument("--source-sha", required=True)
    parser.add_argument("--build-tool", action="append", default=[])
    parser.add_argument("--test-command", action="append", default=[])
    parser.add_argument("--runtime", action="append", default=[])
    parser.add_argument("--complete", action="store_true")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        artifact_report = json.loads(args.artifact_report.read_text(encoding="utf-8"))
        component_manifest = json.loads(args.components.read_text(encoding="utf-8"))
        result = generate_sbom(
            artifact_report=artifact_report,
            component_manifest=component_manifest,
            source_sha=args.source_sha,
            build_tools=args.build_tool,
            test_commands=args.test_command,
            runtime=args.runtime,
            complete_requested=args.complete,
        )
        args.output.write_text(
            json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        parser.error(str(exc))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
