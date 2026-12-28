from __future__ import annotations

import pytest
from scripts.generate_sbom import generate_sbom


def _inputs(*, resolved: bool = False) -> tuple[dict, dict]:
    artifacts = {
        "artifacts": [
            {
                "name": "pymecari-0.5.0-py3-none-any.whl",
                "sha256": "a" * 64,
                "forbidden": [],
                "warnings": [],
                "metadata": {"name": "pymecari", "version": "0.5.0", "license": "Apache-2.0"},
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
    assert document["packages"][-2]["checksums"][0]["algorithm"] == "SHA256"
    assert not any(item["relationshipType"] == "DEPENDS_ON" for item in document["relationships"])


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


def _release() -> tuple[dict, dict]:
    report, manifest = _inputs(resolved=True)
    report["source_sha"] = manifest["source_sha"] = "b" * 40
    manifest["components"].append({"name": "runtime", "version": "1", "license": "MIT"})
    evidence = manifest["artifact_components"] = {}
    wheels = [
        "manylinux_2_27_x86_64.manylinux_2_28_x86_64",
        "manylinux_2_28_aarch64",
        "macosx_11_0_arm64",
        "macosx_11_0_x86_64",
        "win_amd64",
        "win_arm64",
    ]
    names = ["pymecari-0.5.0.tar.gz", *(f"pymecari-0.5.0-py3-none-{tag}.whl" for tag in wheels)]
    template = report["artifacts"][0]
    report["artifacts"] = []
    for i, name in enumerate(names):
        digest = str(i + 1) * 64
        report["artifacts"].append(dict(template, name=name, sha256=digest))
        evidence[name] = {
            "sha256": digest,
            "graph_sha256": "f" * 64,
            "components": ["google/mecari", "runtime"] if i else ["google/mecari"],
        }
    return report, manifest


def _generate(report: dict, manifest: dict, *, strict: bool = True) -> dict:
    return generate_sbom(
        artifact_report=report,
        component_manifest=manifest,
        source_sha="b" * 40,
        build_tools=[],
        test_commands=[],
        runtime=[],
        complete_requested=strict,
    )


def test_complete_release_maps_components_per_archive() -> None:
    report, manifest = _release()
    document = _generate(report, manifest)
    assert "Completeness: complete." in document["creationInfo"]["comment"]
    assert len(document["relationships"]) == 13
    sdist = document["documentDescribes"][0]
    assert [
        rel["relatedSpdxElement"]
        for rel in document["relationships"]
        if rel["spdxElementId"] == sdist
    ] == ["SPDXRef-Component-google-mecari"]


@pytest.mark.parametrize("field", ["artifact_components", "unresolved"])
def test_missing_evidence_is_incomplete(field: str) -> None:
    report, manifest = _release()
    del manifest[field]
    assert "incomplete" in _generate(report, manifest, strict=False)["creationInfo"]["comment"]
    with pytest.raises(ValueError, match="complete SBOM"):
        _generate(report, manifest)


def test_missing_archive_inspection_cannot_be_complete() -> None:
    report, manifest = _release()
    del report["artifacts"][0]["forbidden"]
    with pytest.raises(ValueError, match="complete SBOM"):
        _generate(report, manifest)


def test_unbound_report_cannot_claim_relationships() -> None:
    report, manifest = _release()
    del report["source_sha"]
    with pytest.raises(ValueError, match="source_sha"):
        _generate(report, manifest, strict=False)


def test_rejects_incomplete_set_and_empty_components() -> None:
    report, manifest = _release()
    del manifest["artifact_components"][report["artifacts"].pop()["name"]]
    with pytest.raises(ValueError, match="complete SBOM"):
        _generate(report, manifest)
    manifest.update(components=[], artifact_components={})
    with pytest.raises(ValueError, match="complete SBOM"):
        _generate(report, manifest)


@pytest.mark.parametrize("case", ["source", "digest", "graph", "unknown", "collision", "empty"])
def test_invalid_binding(case: str) -> None:
    report, manifest = _release()
    first = report["artifacts"][0]
    entry = manifest["artifact_components"][first["name"]]
    if case == "source":
        manifest["source_sha"] = "a" * 40
    elif case == "digest":
        first["sha256"] = "a" * 64
    elif case == "graph":
        entry["graph_sha256"] = ""
    elif case == "unknown":
        entry["components"] = ["missing"]
    elif case == "collision":
        manifest["components"].append({"name": "google-mecari"})
    else:
        first["sha256"] = ""
    with pytest.raises(ValueError, match=r"mismatch|SHA-256|unknown|ambiguous"):
        _generate(report, manifest, strict=False)


def test_spdx_custom_license_requires_a_definition() -> None:
    report, manifest = _inputs()
    component = manifest["components"][0]
    component["license"] = "LicenseRef-local"
    with pytest.raises(ValueError, match="extracted license"):
        _generate(report, manifest, strict=False)
    component["license_text"] = "Example terms"
    assert _generate(report, manifest, strict=False)["hasExtractedLicensingInfos"] == [
        {"licenseId": "LicenseRef-local", "extractedText": "Example terms"}
    ]
