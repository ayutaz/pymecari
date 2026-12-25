"""Tests for the sanitized Bazel link evidence attached to CI wheels."""

from __future__ import annotations

import pytest
from scripts.ci.native_inputs import license_inventory, summarize


def _graph() -> dict:
    return {
        "targets": [{"id": 1, "label": "//pymecari_native:libmecari_capi.so"}],
        "actions": [
            {
                "targetId": 1,
                "mnemonic": "CppLink",
                "inputDepSetIds": [4],
                "actionKey": "key",
                "environmentVariables": [{"name": "PRIVATE", "value": "REDACTED"}],
            }
        ],
        "depSetOfFiles": [
            {"id": 4, "transitiveDepSetIds": [5, 5], "directArtifactIds": [2]},
            {"id": 5, "directArtifactIds": [1]},
        ],
        "artifacts": [{"id": 1, "pathFragmentId": 4}, {"id": 2, "pathFragmentId": 5}],
        "pathFragments": [
            {"id": 1, "label": "bazel-out"},
            {"id": 2, "label": "external", "parentId": 1},
            {"id": 3, "label": "icu+", "parentId": 2},
            {"id": 4, "label": "example.pic.o", "parentId": 3},
            {"id": 5, "label": "toolchain"},
        ],
    }


def test_link_report_is_scoped_to_unique_configured_objects() -> None:
    result = summarize(_graph(), "libmecari_capi.so")
    assert result == {
        "target": "//pymecari_native:libmecari_capi.so",
        "action_key": "key",
        "repositories": {"icu+": 1},
        "configured_inputs": ["bazel-out/external/icu+/example.pic.o"],
    }


def test_missing_and_ambiguous_link_evidence() -> None:
    graph = _graph()
    with pytest.raises(ValueError, match="single link"):
        summarize(graph, "mecari_capi.dll")
    graph["actions"] *= 2
    with pytest.raises(ValueError, match="single link"):
        summarize(graph, "libmecari_capi.so")


def test_reject_unexpected_path() -> None:
    graph = _graph()
    graph["pathFragments"][2]["label"] = ".."
    with pytest.raises(ValueError, match="unexpected output"):
        summarize(graph, "libmecari_capi.so")


def test_notices_are_matched_to_configured_names() -> None:
    import hashlib
    import io
    import zipfile

    with zipfile.ZipFile(io.BytesIO(), "w") as z:
        z.writestr("sample.dist-info/licenses/licenses/rules_cc-LICENSE", b"license")
        report = {"repositories": {"rules_cc+": 1, "unknown+": 1}}
        assert license_inventory(report, z) == {
            "rules_cc+": hashlib.sha256(b"license").hexdigest(),
            "unknown+": None,
        }
