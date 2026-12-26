"""Offline checks of the release evidence boundaries and advisory pagination."""

from __future__ import annotations

import hashlib
import json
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
