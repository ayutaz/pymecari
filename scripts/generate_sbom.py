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
    if not re.fullmatch(r"[0-9a-fA-F]{64}", value):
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
    if checksum:
        package["checksums"] = _sha256_checksum(checksum)
    return package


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
    if complete_requested and (unresolved or not graph_resolved):
        raise ValueError(
            "complete SBOM requested without a resolved native graph and empty unresolved list"
        )

    artifacts = artifact_report.get("artifacts", [])
    if not isinstance(artifacts, list) or not artifacts:
        raise ValueError("artifact report must contain at least one artifact")
    packages: list[dict[str, Any]] = []
    relationships: list[dict[str, str]] = []
    document_refs: list[str] = []
    for artifact in artifacts:
        name = str(artifact.get("name", ""))
        if not name or Path(name).name != name:
            raise ValueError("artifact names must be archive basenames")
        artifact_id = _spdx_id("Artifact", name)
        document_refs.append(artifact_id)
        packages.append(
            _package(
                spdx_id=artifact_id,
                name=name,
                version=str(artifact.get("metadata", {}).get("version", "unknown")),
                license_name=str(artifact.get("metadata", {}).get("license", "NOASSERTION")),
                checksum=str(artifact.get("sha256", "")),
                source=None,
            )
        )
        for component in component_manifest.get("components", []):
            if not isinstance(component, dict) or not component.get("name"):
                raise ValueError("each component must be an object with a name")
            component_id = _spdx_id("Component", str(component["name"]))
            if not any(package["SPDXID"] == component_id for package in packages):
                packages.append(
                    _package(
                        spdx_id=component_id,
                        name=str(component["name"]),
                        version=str(component.get("version", "unknown")),
                        license_name=str(component.get("license", "NOASSERTION")),
                        checksum=component.get("sha256"),
                        source=component.get("source"),
                        supplier=str(component.get("supplier", "NOASSERTION")),
                    )
                )
            relationships.append(
                {
                    "spdxElementId": artifact_id,
                    "relationshipType": "DEPENDS_ON",
                    "relatedSpdxElement": component_id,
                }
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

    complete = not unresolved and graph_resolved
    completeness = (
        "complete" if complete else "incomplete; unresolved components or native graph remain"
    )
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
