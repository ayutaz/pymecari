from __future__ import annotations

import pytest
from scripts.generate_sbom import generate_sbom


def _inputs(*, resolved: bool = False) -> tuple[dict, dict]:
    artifacts = {
        "artifacts": [
            {
                "name": "pymecari-0.5.0-py3-none-any.whl",
                "sha256": "a" * 64,
                "metadata": {"version": "0.5.0", "license": "Apache-2.0"},
            }
        ]
    }
    components = {
        "native_graph_resolved": resolved,
        "components": [
            {
                "name": "google/mecari",
                "version": "e6e47b6",
                "license": "Apache-2.0",
                "source": "https://github.com/google/mecari",
            }
        ],
        "unresolved": [] if resolved else ["Bazel native graph"],
    }
    return artifacts, components


def test_generates_spdx_document_and_marks_incomplete_graph() -> None:
    artifacts, components = _inputs()

    document = generate_sbom(
        artifact_report=artifacts,
        component_manifest=components,
        source_sha="b" * 40,
        build_tools=["Bazel 9.4.0"],
        test_commands=["pytest tests/unit"],
        runtime=["Windows CPython 3.14"],
    )

    assert document["spdxVersion"] == "SPDX-2.3"
    assert "incomplete" in document["creationInfo"]["comment"]
    assert document["packages"][0]["checksums"][0]["algorithm"] == "SHA256"
    assert any(item["relationshipType"] == "DEPENDS_ON" for item in document["relationships"])


def test_complete_request_requires_resolved_native_graph() -> None:
    artifacts, components = _inputs()

    with pytest.raises(ValueError, match="complete SBOM"):
        generate_sbom(
            artifact_report=artifacts,
            component_manifest=components,
            source_sha="b" * 40,
            build_tools=[],
            test_commands=[],
            runtime=[],
            complete_requested=True,
        )


def test_complete_request_is_possible_only_with_explicit_graph_evidence() -> None:
    artifacts, components = _inputs(resolved=True)

    document = generate_sbom(
        artifact_report=artifacts,
        component_manifest=components,
        source_sha="b" * 40,
        build_tools=[],
        test_commands=[],
        runtime=[],
        complete_requested=True,
    )

    assert "Completeness: complete." in document["creationInfo"]["comment"]
