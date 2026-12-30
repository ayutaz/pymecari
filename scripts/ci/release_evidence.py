"""Reconcile the native reports with final wheel bytes, then inventory and query OSV."""

from __future__ import annotations

import argparse
import base64
import hashlib
import json
import re
import tarfile
import tomllib
import urllib.request
import zipfile
from collections import Counter
from datetime import UTC, datetime
from email.parser import BytesParser
from pathlib import Path

from packaging.requirements import Requirement
from packaging.utils import canonicalize_name

from ..generate_sbom import _package, _spdx_id, generate_sbom
from .check_dist import release_set_errors
from .native_inputs import LIBRARIES, license_inventory
from .registry_files import verify_registry
from .source_inputs import source_inputs, tree_hash

CATALOG = Path(__file__).with_name("native_catalog.json")
OSV = "https://api.osv.dev/v1/querybatch"


def digest(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def check_registry_sources(report: dict, catalog: dict) -> None:
    """Verify BCR source metadata before using release tags as OSV references.

    A tag is an advisory lookup aid. BCR patches and generated archives can
    differ from that commit, which is why the original versions stay in SPDX.
    """
    sources = report.get("registry_sources", {})
    for repo in report["repositories"]:
        component = catalog["repositories"][repo]["component"]
        if re.fullmatch("[0-9a-f]{40}", component["version"]):
            continue
        reference = component.get("upstream", {})
        key = f"{repo.removesuffix('+')}@{component['version']}"
        sha = sources.get(key, "")
        if (
            not re.fullmatch("[0-9a-f]{64}", sha)
            or reference.get("registry_sha256") != sha
            or not reference.get("archive", "").startswith(component["source"] + "/")
            or not re.fullmatch("[0-9a-f]{40}", reference.get("revision", ""))
        ):
            raise ValueError(f"review registry source mapping for {key}")


def check_archives(manifest: dict, registry: dict) -> None:
    """Bind per-wheel cache hits to the independently retrieved registry files."""
    expected = {
        repo.removesuffix("+") + "@" + data["version"]: data["declared_archive_integrity"]
        for repo, data in registry.items()
    }
    verified = {}
    for entry in manifest["artifact_components"].values():
        if "source_inputs" in entry:
            continue
        if not entry.get("registry_archives"):
            raise ValueError("missing registry archives")
        for key, sha in entry["registry_archives"].items():
            if key not in expected:
                raise ValueError("unknown registry archive")
            if not isinstance(sha, str) or not re.fullmatch(r"[0-9a-f]{64}", sha):
                raise ValueError("missing registry archive digest")
            integrity = "sha256-" + base64.b64encode(bytes.fromhex(sha)).decode()
            if integrity != expected[key]:
                raise ValueError("registry archive checksum mismatch")
            verified[key] = sha
    for component in manifest.get("components", []):
        if "registry_key" in component:
            component["sha256"] = verified[component["registry_key"]]
            component["source"] = component["upstream"]["archive"]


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


def mapped_inputs(report: dict) -> dict:
    """Bind positive map observations to reviewed configured inputs and wheel bytes."""
    data = report["link_map"]
    objects = report["configured_inputs"]
    if (
        not re.fullmatch("[a-f0-9]{64}", data["sha256"])
        or report["build_library_sha256"] != report["wheel_library_sha256"]
        or not data["inputs"]
    ):
        raise ValueError("invalid map or mapped library mismatch")
    seen = set()
    counts = Counter()
    for item in data["inputs"]:
        index = item["index"]
        if type(index) is not int or not 0 <= index < len(objects) or index in seen:
            raise ValueError("invalid or duplicate map input")
        seen.add(index)
        path = objects[index]
        counts[
            path.split("/external/", 1)[1].split("/")[0] if "/external/" in path else "workspace"
        ] += 1
    headers = report["configured_input_summary"]["repositories_by_kind"]["header"]
    if not headers or headers.keys() - report["repositories"].keys():
        raise ValueError("review header repository coverage")
    return {
        "observation": data["observation"],
        "map_sha256": data["sha256"],
        "coff_origins_with_unique_symbols": data.get("coff_origins_with_unique_symbols", 0),
        "darwin_external_origins": data.get("darwin_external_origins", {}),
        "linux_runtime_sha256": data.get("linux_runtime_sha256", {}),
        "library_sha256": report["wheel_library_sha256"],
        "observed_inputs": dict(sorted(counts.items())),
        "configured_headers": headers,
        "ambiguous": len(data["ambiguous"]),
        "unattributed": len(data["unattributed"]),
        "windows_runtime_archives": sorted(
            {
                item.partition("(")[0]
                for item in data["unattributed"]
                if item.partition("(")[0]
                in {"libcmt.lib", "libcpmt.lib", "libucrt.lib", "libvcruntime.lib"}
            }
        ),
    }


def components_by_repo(catalog: dict) -> list[dict]:
    components = []
    for repo, item in catalog["repositories"].items():
        component = item["component"].copy()
        if "upstream" in component:
            component["registry_key"] = repo.removesuffix("+") + "@" + component["version"]
        components.append(component)
    return components


def optional_requirements(raw: bytes) -> dict[str, list[str]]:
    """Check every extra and marker against the release checkout."""
    project = tomllib.loads((CATALOG.parents[2] / "pyproject.toml").read_text(encoding="utf-8"))[
        "project"
    ]
    extras = project["optional-dependencies"]
    meta = BytesParser().parsebytes(raw, headersonly=True)
    expected = []
    for extra, requirements in extras.items():
        for value in requirements:
            join = " and " if ";" in value else "; "
            expected.append(Requirement(f'{value}{join}extra == "{extra}"'))
    actual = [Requirement(value) for value in meta.get_all("Requires-Dist", [])]
    if set(meta.get_all("Provides-Extra", [])) != set(extras) or Counter(actual) != Counter(
        expected
    ):
        raise ValueError("review changed Python runtime requirements or extras")
    result = {}
    for dep in actual:
        result.setdefault(canonicalize_name(dep.name), []).append(str(dep))
    return {name: sorted(items) for name, items in result.items()}


def distribution_details(path: Path) -> dict:
    """Check the complete notice payload, including inputs absent from a platform graph."""
    root = CATALOG.parents[2]
    files = [root / "LICENSE", root / "THIRD_PARTY_NOTICES.md", *(root / "licenses").glob("*")]
    expected = {p.relative_to(root).as_posix(): digest(p) for p in files if p.is_file()}
    if path.name.endswith(".whl"):
        with zipfile.ZipFile(path) as z:
            (metadata,) = [n for n in z.namelist() if n.endswith(".dist-info/METADATA")]
            raw = z.read(metadata)
            prefix = metadata.removesuffix("METADATA") + "licenses/"
            names = [n for n in z.namelist() if n.startswith(prefix) and not n.endswith("/")]
            notices = {n.removeprefix(prefix): hashlib.sha256(z.read(n)).hexdigest() for n in names}
    else:
        prefix = path.name.removesuffix(".tar.gz") + "/"
        with tarfile.open(path) as tar:
            raw = tar.extractfile(prefix + "PKG-INFO").read()
            names = [n for n in tar.getnames() if n.removeprefix(prefix) in expected]
            notices = {
                n.removeprefix(prefix): hashlib.file_digest(
                    tar.extractfile(n), "sha256"
                ).hexdigest()
                for n in names
            }
    if notices != expected or len(names) != len(expected):
        raise ValueError(f"distribution notice mismatch: {path.name}")
    return {"optional_requirements": optional_requirements(raw), "notice_sha256": notices}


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
        components = check_wheel(dist / name, report, catalog, revision)
        check_registry_sources(report, catalog)
        expected = {
            repo.removesuffix("+") + "@" + component["version"]
            for repo in report["repositories"]
            if "upstream" in (component := catalog["repositories"][repo]["component"])
        }
        if set(report["registry_archives"]) != expected:
            raise ValueError("incomplete archive inventory")
        imports = report.get("dynamic_imports")
        if (
            not isinstance(imports, list)
            or not imports
            or not all(isinstance(name, str) and name for name in imports)
            or sorted(set(imports)) != imports
        ):
            raise ValueError("missing or inconsistent system imports")
        mappings[name] = {
            "backend": evidence.parent.name,
            "dynamic_imports": imports,
            "registry_archives": report["registry_archives"],
            "sha256": archives[name],
            "graph_sha256": digest(evidence),
            "components": components,
            "link": mapped_inputs(report),
        }
    if set(mappings) != {n for n in names if n.endswith(".whl")}:
        raise ValueError("missing wheel report")
    (source,) = [n for n in names if n.endswith(".tar.gz")]
    details = source_inputs(dist / source, catalog)
    mappings[source] = {
        "sha256": archives[source],
        "backend": "sdist-inputs",
        "graph_sha256": tree_hash(details),
        "components": [catalog["repositories"]["workspace"]["component"]["name"]],
        "source_inputs": details,
    }
    for name, entry in mappings.items():
        entry.update(distribution_details(dist / name))
        if "link" in entry:
            link = entry["link"]
            entry["native_attribution"] = {
                catalog["repositories"][repo]["component"]["name"]: {
                    "headers": count,
                    "mapped_inputs": link["observed_inputs"].get(repo, 0),
                    "notice_sha256": catalog["repositories"][repo]["notice"],
                }
                for repo, count in link["configured_headers"].items()
            }
    return {
        "source_sha": revision,
        "components": components_by_repo(catalog),
        "artifact_components": mappings,
        "native_graph_resolved": False,
        "unresolved": [
            "Review inline code, toolchain and unresolved or ambiguous linker map origins",
            "Review source builds and BCR changes relative to upstream releases",
        ],
    }


def queries(manifest: dict, builds: dict) -> list[dict]:
    result = []
    for component in manifest["components"]:
        commit = component.get("upstream", {}).get("revision", component["version"])
        if not re.fullmatch("[0-9a-f]{40}", commit):
            raise ValueError(f"missing advisory revision for {component['name']}")
        result.append({"commit": commit})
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


def _runtime_dependencies(document: dict, entry: dict, wheel: str) -> None:
    """Model direct OS imports separately from linked runtime archive evidence."""
    (wheel_id,) = [p["SPDXID"] for p in document["packages"] if p["name"] == wheel]
    packages = [(name, "DYNAMIC_LINK", None) for name in entry.get("dynamic_imports", [])]
    for name, sha in entry.get("link", {}).get("linux_runtime_sha256", {}).items():
        packages.append((name, "STATIC_LINK", sha))
    for name in entry.get("link", {}).get("windows_runtime_archives", []):
        packages.append((name, "STATIC_LINK", None))
    seen = set()
    for name, kind, digest in packages:
        # Static archives can have the same name and different bytes on each CPU.
        identifier = _spdx_id("Runtime", f"{name}-{wheel}" if kind == "STATIC_LINK" else name)
        if identifier in seen:
            raise ValueError("duplicate system dependency identifier")
        seen.add(identifier)
        package = _package(
            spdx_id=identifier,
            name=name,
            version="NOASSERTION",
            license_name="NOASSERTION",
            checksum=digest,
        )
        # The loader will select the installed OS runtime on the user's machine.
        # An import name does not determine a version or a checksum.
        del package["versionInfo"]
        if package not in document["packages"]:
            document["packages"].append(package)
        document["relationships"].append(
            {
                "spdxElementId": wheel_id,
                "relationshipType": kind,
                "relatedSpdxElement": identifier,
            }
        )


def _build_dependencies(document: dict, entry: dict, name: str, versions: dict) -> None:
    """Attach only the backend versions recorded while building this archive."""
    artifact_id = _spdx_id("Artifact", name)
    for tool, version in versions.items():
        identifier = _spdx_id("Backend", f"{tool}-{version}")
        package = _package(
            spdx_id=identifier,
            name=tool,
            version=version,
            license_name="NOASSERTION",
            source=f"https://pypi.org/project/{tool}/{version}/",
        )
        if package not in document["packages"]:
            document["packages"].append(package)
        document["relationships"].append(
            {
                "spdxElementId": identifier,
                "relationshipType": "BUILD_DEPENDENCY_OF",
                "relatedSpdxElement": artifact_id,
            }
        )
    if "source_inputs" in entry:
        source = entry["source_inputs"]
        by_id = {p["SPDXID"]: p for p in document["packages"]}
        # A file-map digest is not the checksum of a downloadable archive.
        by_id[artifact_id]["sourceInfo"] = (
            f"Bundled patches manifest SHA-256: {tree_hash(source['patches'])}"
        )
        for rel in document["relationships"]:
            if rel["spdxElementId"] == artifact_id and rel["relationshipType"] == "DEPENDS_ON":
                rel["relationshipType"] = "CONTAINS"
                by_id[rel["relatedSpdxElement"]]["sourceInfo"] = (
                    f"Vendored file manifest SHA-256: {source['upstream_sha256']}"
                )


def archive_documents(inventory: dict, manifest: dict) -> dict:
    """Give each archive its own namespace and only its identified inputs."""
    documents = {}
    for artifact in inventory["artifacts"]:
        name = artifact["name"]
        entry = manifest["artifact_components"][name]
        components = [c for c in manifest["components"] if c["name"] in entry["components"]]
        document = generate_sbom(
            artifact_report={**inventory, "artifacts": [artifact]},
            component_manifest={
                **manifest,
                "components": components,
                "artifact_components": {name: entry},
            },
            source_sha=manifest["source_sha"],
            build_tools=[],
            test_commands=[],
            runtime=entry.get("dynamic_imports", ["not applicable to the unbuilt source archive"]),
        )
        document["name"] = name
        document["documentNamespace"] += "/" + entry["sha256"]
        documents[name] = document
    return documents


def _optional_dependencies(document: dict, entry: dict, name: str) -> None:
    for project, requirements in entry.get("optional_requirements", {}).items():
        identifier = _spdx_id("Extra", project)
        package = _package(
            spdx_id=identifier,
            name=project,
            version="NOASSERTION",
            license_name="NOASSERTION",
            source=f"https://pypi.org/project/{project}/",
        )
        del package["versionInfo"]
        package["comment"] = "Optional installation constraints: " + " | ".join(requirements)
        if package not in document["packages"]:
            document["packages"].append(package)
        document["relationships"].append(
            {
                "spdxElementId": identifier,
                "relationshipType": "OPTIONAL_DEPENDENCY_OF",
                "relatedSpdxElement": _spdx_id("Artifact", name),
            }
        )


def attach_evidence(document: dict, manifest: dict, builds: dict) -> None:
    for name, entry in manifest["artifact_components"].items():
        if _spdx_id("Artifact", name) not in document["documentDescribes"]:
            continue
        _build_dependencies(document, entry, name, builds[entry["backend"]])
        _optional_dependencies(document, entry, name)
        artifact_id = _spdx_id("Artifact", name)
        for rel in document["relationships"]:
            if rel["spdxElementId"] != artifact_id or rel["relationshipType"] != "DEPENDS_ON":
                continue
            for component, details in entry.get("native_attribution", {}).items():
                if rel["relatedSpdxElement"] == _spdx_id("Component", component):
                    rel["comment"] = (
                        f"Configured headers: {details['headers']}, "
                        f"observed link inputs: {details['mapped_inputs']}, "
                        f"notice SHA-256: {details['notice_sha256']}"
                    )
        if name.endswith(".whl"):
            _runtime_dependencies(document, entry, name)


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
    registry = verify_registry(json.loads(CATALOG.read_bytes()))
    check_archives(manifest, registry)
    write(args.output / "components.json", manifest)
    write(args.output / "registry-files.json", {"source_sha": args.source_sha, "modules": registry})
    builds = {}
    for directory in [*sorted(args.inputs.glob("native-inputs-*")), args.inputs / "sdist-inputs"]:
        record = json.loads((directory / "backend.json").read_bytes())
        if record["source_sha"] != args.source_sha or not all(
            record["packages"].get(k) for k in ("setuptools", "setuptools-scm", "wheel")
        ):
            raise ValueError("missing isolated build versions or mismatched revision")
        if set(record["packages"]) != {
            "setuptools",
            "setuptools-scm",
            "wheel",
            "packaging",
            "vcs-versioning",
        } or not all(record["packages"].values()):
            raise ValueError("unexpected backend package")
        builds[directory.name] = record["packages"]
    if set(builds) != {v["backend"] for v in manifest["artifact_components"].values()}:
        raise ValueError("backend records do not match release archives")
    write(args.output / "builds.json", builds)
    document = generate_sbom(
        artifact_report=inventory,
        component_manifest=manifest,
        source_sha=args.source_sha,
        build_tools=[],
        test_commands=[],
        runtime=["see per-wheel static and dynamic link relationships"],
    )
    attach_evidence(document, manifest, builds)
    write(args.output / "configured.spdx.json", document)
    for name, individual in archive_documents(inventory, manifest).items():
        attach_evidence(individual, manifest, builds)
        write(args.output / (name + ".spdx.json"), individual)
    print("::warning::Review the partial native SBOM and advisories before approval.")
    pages = scan(queries(manifest, builds))
    write(
        args.output / "osv.json",
        {
            "endpoint": OSV,
            "source_sha": args.source_sha,
            "checked_at": datetime.now(UTC).isoformat(),
            "pages": pages,
            "scope": "Direct and transitive Python backend packages, Git pins and upstream BCR references. "
            "Excludes patches and toolchains.",
        },
    )
    findings = sorted({v["id"] for p in pages for v in p["result"].get("vulns", [])})
    if findings:
        print(f"::warning::{len(findings)} advisory IDs require review. See osv.json.")


if __name__ == "__main__":
    main()
