"""Offline checks of the release evidence boundaries and advisory pagination."""

from __future__ import annotations

import hashlib
import json
import tomllib
import zipfile
from pathlib import Path

import pytest
from scripts.ci import release_evidence as audit


def test_repair_and_license_digests_are_bound_to_the_wheel(tmp_path: Path) -> None:
    wheel = tmp_path / "example.whl"
    with zipfile.ZipFile(wheel, "w") as z:
        z.writestr("pymecari/_lib/mecari_capi.dll", b"library")
        z.writestr("x.dist-info/licenses/licenses/mecari-LICENSE", b"notice")
    notice = hashlib.sha256(b"notice").hexdigest()
    catalog = {
        "lock": "lock",
        "modules": ["lf", "crlf"],
        "repositories": {"workspace": {"component": {"name": "Mecari"}, "notice": notice}},
    }
    report = {
        "source_sha": "a" * 40,
        "name": wheel.name,
        "sha256": audit.digest(wheel),
        "module_sha256": "crlf",
        "lock_sha256": "lock",
        "repositories": {"workspace": 1},
        "configured_inputs": ["bazel-out/bin/file.obj"],
        "target": "//pymecari_native:mecari_capi.dll",
        "wheel_library_sha256": hashlib.sha256(b"library").hexdigest(),
        "bundled_license_sha256": {"workspace": notice},
    }
    assert audit.check_wheel(wheel, report, catalog, "a" * 40) == ["Mecari"]
    for key, bad in [
        ("source_sha", "b" * 40),
        ("sha256", "0" * 64),
        ("wheel_library_sha256", "0" * 64),
        ("bundled_license_sha256", {"workspace": None}),
        ("lock_sha256", "changed"),
        ("module_sha256", "changed"),
        ("configured_inputs", []),
        ("repositories", {"unknown": 1}),
    ]:
        with pytest.raises(ValueError, match=r"mismatch|inconsistent|review"):
            audit.check_wheel(wheel, {**report, key: bad}, catalog, "a" * 40)


def test_archive_cache_hits_must_match_verified_registry_metadata() -> None:
    registry = {"x+": {"version": "1", "declared_archive_integrity": "sha256-" + "A" * 43 + "="}}
    archives = {"x@1": "00" * 32}
    manifest = {"artifact_components": {"wheel": {"registry_archives": archives}}}
    audit.check_archives(manifest, registry)
    archives["x@1"] = "01" * 32
    with pytest.raises(ValueError, match="checksum"):
        audit.check_archives(manifest, registry)
    archives["y@1"] = archives.pop("x@1")
    with pytest.raises(ValueError, match="unknown"):
        audit.check_archives(manifest, registry)


def test_scan_requests_only_public_pins_and_deduplicates_builds() -> None:
    catalog = json.loads(audit.CATALOG.read_bytes())
    components = [v["component"] for v in catalog["repositories"].values()]
    packages = {"wheel": "1.0"}
    batch = audit.queries({"components": components}, {"wheel": packages, "sdist": packages})
    assert batch[-1] == {"package": {"name": "wheel", "ecosystem": "PyPI"}, "version": "1.0"}
    assert len(batch[:-1]) == len(components) == 17
    assert len({q["commit"] for q in batch[:-1]}) == 17
    assert all(set(q) == {"commit"} for q in batch[:-1])


def test_scan_preserves_results_and_paginates_only_affected_queries(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    requests = []
    results = iter([[{}, {"next_page_token": "page2"}], [{"vulns": [{"id": "demo"}]}]])

    def query(batch: list) -> list:
        requests.append(batch)
        return next(results)

    monkeypatch.setattr(audit, "query_osv", query)
    batch = [{"commit": "a" * 40}, {"commit": "b" * 40}]
    pages = audit.scan(batch)
    assert requests == [batch, [dict(batch[1], page_token="page2")]]
    assert pages[-1]["result"]["vulns"][0]["id"] == "demo"


@pytest.mark.parametrize("bad", [[], [{"error": "unavailable"}], [{"vulns": [{}]}]])
def test_scan_refuses_missing_results(monkeypatch: pytest.MonkeyPatch, bad: list) -> None:
    monkeypatch.setattr(audit, "query_osv", lambda _: bad)
    with pytest.raises(ValueError, match="OSV"):
        audit.scan([{"commit": "a" * 40}])


def test_registry_sources_require_matching_locked_metadata() -> None:
    catalog = json.loads(audit.CATALOG.read_bytes())
    components = catalog["repositories"]
    sources = {
        key.removesuffix("+") + "@" + item["component"]["version"]: item["component"]["upstream"][
            "registry_sha256"
        ]
        for key, item in components.items()
        if "upstream" in item["component"]
    }
    assert len(sources) == 11
    report = {"repositories": dict.fromkeys(components, 1), "registry_sources": sources}
    audit.check_registry_sources(report, catalog)
    key = next(iter(sources))
    sources[key] = "a" * 64
    with pytest.raises(ValueError, match="registry source"):
        audit.check_registry_sources(report, catalog)
    del sources[key]
    with pytest.raises(ValueError, match="registry source"):
        audit.check_registry_sources(report, catalog)
    with pytest.raises(ValueError, match="advisory revision"):
        audit.queries({"components": [{"name": "example", "version": "1.0"}]}, {})


def test_map_is_bound_to_the_final_binary_and_unique_inputs() -> None:
    report = {
        "link_map": {
            "sha256": "c" * 64,
            "inputs": [{"index": 0}],
            "observation": "nonempty_sections",
            "ambiguous": [],
            "unattributed": ["crti.o"],
        },
        "configured_inputs": ["bazel-out/bin/external/icu+/x.o"],
        "repositories": {"icu+": 1},
        "configured_input_summary": {"repositories_by_kind": {"header": {"icu+": 3}}},
        "build_library_sha256": "a" * 64,
        "wheel_library_sha256": "a" * 64,
    }
    assert audit.mapped_inputs(report)["observed_inputs"] == {"icu+": 1}
    with pytest.raises(ValueError, match="mismatch"):
        audit.mapped_inputs({**report, "wheel_library_sha256": "b" * 64})
    for indices in ([], [1], [0, 0], [-1]):
        data = {**report["link_map"], "inputs": [{"index": i} for i in indices]}
        with pytest.raises(ValueError, match="map"):
            audit.mapped_inputs({**report, "link_map": data})


def test_wheel_sbom_excludes_components_from_other_targets() -> None:
    revision = "f" * 40
    inventory = {
        "source_sha": revision,
        "artifacts": [
            {"name": name, "sha256": sha * 64}
            for name, sha in (("linux.whl", "a"), ("win.whl", "b"), ("source.tar.gz", "c"))
        ],
    }
    manifest = {
        "source_sha": revision,
        "components": [{"name": "common"}, {"name": "unix"}],
        "artifact_components": {
            "source.tar.gz": {
                "sha256": "c" * 64,
                "graph_sha256": "d" * 64,
                "components": ["common"],
            },
            "linux.whl": {
                "sha256": "a" * 64,
                "graph_sha256": "c" * 64,
                "components": ["common", "unix"],
            },
            "win.whl": {"sha256": "b" * 64, "graph_sha256": "d" * 64, "components": ["common"]},
        },
        "native_graph_resolved": False,
        "unresolved": ["incomplete"],
    }
    docs = audit.archive_documents(inventory, manifest)
    assert set(docs) == {"linux.whl", "win.whl", "source.tar.gz"}
    assert {item["name"] for item in docs["win.whl"]["packages"]} == {"win.whl", "common"}
    assert len({doc["documentNamespace"] for doc in docs.values()}) == 3
    assert len(docs["linux.whl"]["relationships"]) == 2


def test_runtime_links_do_not_invent_system_versions() -> None:
    document = {"packages": [{"name": "test.whl", "SPDXID": "SPDXRef-Binary"}], "relationships": []}
    entry = {
        "dynamic_imports": ["libc.so.6"],
        "link": {"linux_runtime_sha256": {"libgcc.a": "a" * 64}},
    }
    audit._runtime_dependencies(document, entry, "test.whl")
    dynamic, archive = document["packages"][1:]
    assert "checksums" not in dynamic
    assert "versionInfo" not in dynamic
    assert archive["checksums"][0]["checksumValue"] == "a" * 64
    assert [r["relationshipType"] for r in document["relationships"]] == [
        "DYNAMIC_LINK",
        "STATIC_LINK",
    ]


@pytest.mark.parametrize("archives", [{}, {"x@1": None}])
def test_missing_registry_cache_evidence_blocks_release(archives: dict) -> None:
    registry = {"x+": {"version": "1", "declared_archive_integrity": "sha256-" + "A" * 43 + "="}}
    with pytest.raises(ValueError, match="missing registry archive"):
        audit.check_archives(
            {"artifact_components": {"a.whl": {"registry_archives": archives}}}, registry
        )


def test_build_and_runtime_edges_are_scoped_to_the_archive() -> None:
    revision = "a" * 40
    source, wheel = "test.tar.gz", "test.whl"
    entries = {
        source: {
            "source_inputs": {"patches": {"a.patch": "a" * 64}, "upstream_sha256": "b" * 64},
            "backend": "sdist-inputs",
        },
        wheel: {
            "dynamic_imports": ["os.dll"],
            "backend": "win",
            "link": {"windows_runtime_archives": ["libucrt.lib"]},
        },
    }
    inventory = {
        "source_sha": revision,
        "artifacts": [{"name": name, "sha256": "b" * 64} for name in entries],
    }
    manifest = {
        "source_sha": revision,
        "components": [{"name": "core"}],
        "artifact_components": {
            name: {**value, "components": ["core"], "sha256": "b" * 64, "graph_sha256": "c" * 64}
            for name, value in entries.items()
        },
    }
    builds = {"sdist-inputs": {"wheel": "1.0"}, "win": {"wheel": "2.0"}}
    docs = audit.archive_documents(inventory, manifest)
    for document in docs.values():
        audit.attach_evidence(document, manifest, builds)
    assert {r["relationshipType"] for r in docs[source]["relationships"]} == {
        "CONTAINS",
        "BUILD_DEPENDENCY_OF",
    }
    assert {r["relationshipType"] for r in docs[wheel]["relationships"]} == {
        "DEPENDS_ON",
        "BUILD_DEPENDENCY_OF",
        "STATIC_LINK",
        "DYNAMIC_LINK",
    }
    for name, version in ((source, "1.0"), (wheel, "2.0")):
        assert [p["versionInfo"] for p in docs[name]["packages"] if p["name"] == "wheel"] == [
            version
        ]
    assert "os.dll" in docs[wheel]["creationInfo"]["comment"]
    assert "not applicable" in docs[source]["creationInfo"]["comment"]
    core = next(p for p in docs[source]["packages"] if p["name"] == "core")
    assert "b" * 64 in core["sourceInfo"]
    assert all("sourceInfo" not in p for p in docs[wheel]["packages"])


def test_checked_extras_keep_markers_and_have_no_invented_versions() -> None:
    root = Path(__file__).parents[2]
    extras = tomllib.loads((root / "pyproject.toml").read_text(encoding="utf-8"))["project"][
        "optional-dependencies"
    ]
    lines = []
    for extra, requirements in extras.items():
        lines.append(f"Provides-Extra: {extra}")
        for requirement in requirements:
            join = " and " if ";" in requirement else "; "
            lines.append(f'Requires-Dist: {requirement}{join}extra == "{extra}"')
    raw = "\n".join(lines).encode()
    requirements = audit.optional_requirements(raw)
    assert set(requirements) == {"zstandard", "pyarrow", "mypy", "pytest", "ruff"}
    assert all("python_version" in req for req in requirements["zstandard"])
    with pytest.raises(ValueError, match="requirements"):
        audit.optional_requirements(raw + b"\nRequires-Dist: other")
    with pytest.raises(ValueError, match="requirements"):
        audit.optional_requirements(raw.replace(b"3.14", b"3.12"))
    doc: dict = {"packages": [], "relationships": []}
    for name in ("a.whl", "b.tar.gz"):
        audit._optional_dependencies(doc, {"optional_requirements": requirements}, name)
    assert len(doc["packages"]) == len(requirements)
    assert all("versionInfo" not in pkg for pkg in doc["packages"])
    assert len(doc["relationships"]) == 2 * len(requirements)
    assert all(r["relationshipType"] == "OPTIONAL_DEPENDENCY_OF" for r in doc["relationships"])


def test_notice_gate_rejects_missing_files(tmp_path: Path) -> None:
    wheel = tmp_path / "example.whl"
    with zipfile.ZipFile(wheel, "w") as z:
        z.writestr("example.dist-info/METADATA", b"")
        z.writestr("example.dist-info/licenses/LICENSE", b"changed")
    with pytest.raises(ValueError, match="notice mismatch"):
        audit.distribution_details(wheel)
