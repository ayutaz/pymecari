"""Tests for the sanitized Bazel link evidence attached to CI wheels."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest
from scripts.ci.native_inputs import capture, license_inventory, registry_sources, summarize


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
        "configured_input_summary": {
            "action_counts": {"CppArchive": 0, "CppCompile": 0, "CppLink": 1},
            "repositories_by_action": {
                "CppArchive": {},
                "CppCompile": {},
                "CppLink": {"icu+": 1, "workspace": 1},
            },
            "repositories_by_kind": {
                "source": {},
                "header": {},
                "toolchain": {"workspace": 1},
                "other": {"icu+": 1},
            },
        },
    }


def test_missing_and_ambiguous_link_evidence() -> None:
    graph = _graph()
    with pytest.raises(ValueError, match="single link"):
        summarize(graph, "mecari_capi.dll")
    graph["actions"] *= 2
    with pytest.raises(ValueError, match="single link"):
        summarize(graph, "libmecari_capi.so")


def test_compile_and_archive_inputs_are_grouped_without_paths() -> None:
    graph = _graph()
    graph["actions"].extend(
        [
            {"targetId": 1, "mnemonic": "CppCompile", "inputDepSetIds": [6], "outputIds": [6]},
            {"targetId": 1, "mnemonic": "CppArchive", "inputDepSetIds": [7], "outputIds": [1]},
            {"targetId": 1, "mnemonic": "CppCompile", "inputDepSetIds": [999], "outputIds": [20]},
        ]
    )
    graph["depSetOfFiles"].extend(
        [
            {"id": 6, "directArtifactIds": [3, 4, 5]},
            {"id": 7, "directArtifactIds": [6]},
        ]
    )
    graph["artifacts"].extend(
        [
            {"id": 3, "pathFragmentId": 8},
            {"id": 4, "pathFragmentId": 12},
            {"id": 5, "pathFragmentId": 15},
            {"id": 6, "pathFragmentId": 17},
        ]
    )
    graph["pathFragments"].extend(
        [
            {"id": 6, "label": "external"},
            {"id": 7, "label": "subako_nlp+", "parentId": 6},
            {"id": 8, "label": "source.cc", "parentId": 7},
            {"id": 9, "label": "include", "parentId": 7},
            {"id": 10, "label": "external", "parentId": 1},
            {"id": 11, "label": "icu+", "parentId": 10},
            {"id": 12, "label": "header.h", "parentId": 11},
            {"id": 13, "label": "external", "parentId": 1},
            {"id": 14, "label": "local_config_cc+", "parentId": 13},
            {"id": 15, "label": "clang", "parentId": 14},
            {"id": 16, "label": "bazel-out", "parentId": 1},
            {"id": 17, "label": "archive.a", "parentId": 16},
        ]
    )

    summary = summarize(graph, "libmecari_capi.so")["configured_input_summary"]
    assert summary["action_counts"] == {"CppArchive": 1, "CppCompile": 1, "CppLink": 1}
    assert summary["repositories_by_action"]["CppCompile"] == {
        "icu+": 1,
        "local_config_cc+": 1,
        "subako_nlp+": 1,
    }
    assert summary["repositories_by_action"]["CppArchive"] == {"workspace": 1}
    assert summary["repositories_by_kind"] == {
        "source": {"subako_nlp+": 1},
        "header": {"icu+": 1},
        "toolchain": {"local_config_cc+": 1, "workspace": 1},
        "other": {"icu+": 1, "workspace": 1},
    }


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


def test_registry_sources_only_contains_bcr_source_json_hashes() -> None:
    assert registry_sources(
        {
            "registryFileHashes": {
                "https://bcr.bazel.build/bazel_registry.json": "0" * 64,
                "https://bcr.bazel.build/modules/icu/78.2/source.json": "A" * 64,
                "https://bcr.bazel.build/modules/icu/78.2/MODULE.bazel": "1" * 64,
                "https://example.test/modules/nope/source.json": "2" * 64,
            }
        }
    ) == {"icu@78.2": "a" * 64}


def test_registry_sources_rejects_invalid_bcr_source_hash() -> None:
    with pytest.raises(ValueError, match="invalid BCR source hash"):
        registry_sources(
            {"registryFileHashes": {"https://bcr.bazel.build/modules/icu/78.2/source.json": "bad"}}
        )


def test_query_works_through_windows_bazelisk_shim(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def run(command: list[str], *, cwd: Path) -> bytes:
        assert cwd == tmp_path
        assert command[0] == "bazelisk.cmd"
        query = command[-1]
        assert "deps(//pymecari_native:libmecari_capi.so)" in query
        assert not set("|&<>").intersection(query)
        return json.dumps(_graph()).encode()

    monkeypatch.setattr(subprocess, "check_output", run)
    (tmp_path / "MODULE.bazel").touch()
    lib = tmp_path / "libmecari_capi.so"
    lib.touch()
    output = tmp_path / "report.json"
    linker_map = tmp_path / "link.map"
    linker_map.write_text("1 1 a 4 bazel-out/external/icu+/example.pic.o:(.text)")
    capture(tmp_path, "bazelisk.cmd", [], lib, output, linker_map)
    assert json.loads(output.read_bytes())["repositories"] == {"icu+": 1}
