"""Record the configured native link action without archiving paths or environment variables."""

from __future__ import annotations

import argparse
import base64
import hashlib
import json
import re
import subprocess
import zipfile
from collections import Counter
from pathlib import Path

LIBRARIES = {"libmecari_capi.so", "libmecari_capi.dylib", "mecari_capi.dll"}
INPUT_MNEMONICS = ("CppCompile", "CppArchive", "CppLink")
_BCR_SOURCE_URL = re.compile(r"^https://bcr\.bazel\.build/modules/([^/]+)/([^/]+)/source\.json$")


def registry_sources(lock: dict) -> dict[str, str]:
    """Return only BCR source.json hashes from a Bazel module lock file."""
    entries = lock.get("registryFileHashes", {})
    if not isinstance(entries, dict):
        raise ValueError("MODULE.bazel.lock registryFileHashes must be an object")
    result: dict[str, str] = {}
    for url, digest in entries.items():
        match = _BCR_SOURCE_URL.fullmatch(str(url))
        if match is None:
            continue
        if not isinstance(digest, str) or not re.fullmatch(r"[0-9a-fA-F]{64}", digest):
            raise ValueError(f"invalid BCR source hash for {url}")
        result[f"{match.group(1)}@{match.group(2)}"] = digest.lower()
    return dict(sorted(result.items()))


def _path_for_artifact(files: dict, fragments: dict, artifact_id: int) -> str:
    fragment = files[artifact_id]
    parts: list[str] = []
    while fragment:
        part = fragments[fragment]
        parts.append(part["label"])
        fragment = part.get("parentId")
    return "/".join(reversed(parts))


def _repository(path: str) -> str:
    """Extract only a repository identifier, never an absolute or source path."""
    normalized = path.replace("\\", "/")
    marker = "/external/"
    if marker in normalized:
        return normalized.split(marker, 1)[1].split("/", 1)[0]
    if normalized.startswith("external/"):
        return normalized.split("/", 2)[1]
    return "workspace"


def _input_kind(path: str) -> str:
    normalized = path.replace("\\", "/").lower()
    parts = set(normalized.split("/"))
    if "toolchain" in parts or any(part.startswith("local_config_") for part in parts):
        return "toolchain"
    if normalized.endswith((".h", ".hh", ".hpp", ".inc", ".ipp")):
        return "header"
    if normalized.endswith((".c", ".cc", ".cpp", ".cxx", ".m", ".mm", ".proto")):
        return "source"
    return "other"


def _configured_input_summary(
    graph: dict, link: dict, files: dict, fragments: dict, sets: dict
) -> dict:
    """Walk back from the packaged target, excluding unrelated host tools.

    Count distinct artifacts per action type and once overall per kind.
    Bazel shares large header dep sets across many compilation actions.
    """
    actions = graph["actions"]
    producers = {
        output: index
        for index, action in enumerate(actions)
        if action["mnemonic"] in INPUT_MNEMONICS
        for output in action.get("outputIds", [])
    }
    by_kind: dict[str, Counter[str]] = {
        kind: Counter() for kind in ("source", "header", "toolchain", "other")
    }
    seen_actions = set()
    seen_sets = set()
    by_action = {m: set() for m in INPUT_MNEMONICS}
    counts = dict.fromkeys(INPUT_MNEMONICS, 0)
    pending = [actions.index(link)]
    while pending:
        index = pending.pop()
        if index in seen_actions:
            continue
        seen_actions.add(index)
        action = actions[index]
        name = action["mnemonic"]
        counts[name] += 1
        deps = list(action.get("inputDepSetIds", []))
        while deps:
            key = deps.pop()
            if (name, key) in seen_sets:
                continue
            seen_sets.add((name, key))
            dep = sets[key]
            deps.extend(dep.get("transitiveDepSetIds", []))
            for artifact in dep.get("directArtifactIds", []):
                if artifact not in by_action[name]:
                    by_action[name].add(artifact)
                    if artifact in producers:
                        pending.append(producers[artifact])

    repositories = {}
    for number in set().union(*by_action.values()):
        path = _path_for_artifact(files, fragments, number)
        repo = _repository(path)
        if not re.fullmatch(r"[A-Za-z0-9+._@~=,-]+", repo) or repo in {".", ".."}:
            raise ValueError("unexpected repository name")
        repositories[number] = repo
        by_kind[_input_kind(path)][repo] += 1
    return {
        "action_counts": counts,
        "repositories_by_action": {
            name: dict(sorted(Counter(repositories[n] for n in ids).items()))
            for name, ids in by_action.items()
        },
        "repositories_by_kind": {
            kind: dict(sorted(values.items())) for kind, values in by_kind.items()
        },
    }


def summarize(graph: dict, library: str) -> dict:
    """Follow transitive input sets once. Keep only workspace-relative object/library paths."""
    if library not in LIBRARIES:
        raise ValueError("unexpected native library")
    fragments = {item["id"]: item for item in graph["pathFragments"]}
    files = {item["id"]: item["pathFragmentId"] for item in graph["artifacts"]}
    sets = {item["id"]: item for item in graph["depSetOfFiles"]}
    targets = {item["id"]: item["label"] for item in graph["targets"]}
    target = "//pymecari_native:" + library
    actions = [
        a
        for a in graph["actions"]
        if a["mnemonic"] == "CppLink" and targets[a["targetId"]] == target
    ]
    if len(actions) != 1:
        raise ValueError(f"expected a single link action for {target}, got {len(actions)}")
    action = actions[0]
    pending = list(action["inputDepSetIds"])
    visited = set()
    inputs = set()
    while pending:
        key = pending.pop()
        if key not in visited:
            visited.add(key)
            item = sets[key]
            inputs.update(item.get("directArtifactIds", []))
            pending.extend(item.get("transitiveDepSetIds", []))

    paths = set()
    for number in inputs:
        path = _path_for_artifact(files, fragments, number)
        if not path.startswith("bazel-out/") or not path.endswith(
            (".a", ".lo", ".lib", ".o", ".obj", ".dylib", ".so", ".dll")
        ):
            continue
        if not re.fullmatch(r"[A-Za-z0-9+._/@~=,-]+", path) or ".." in path.split("/"):
            raise ValueError("unexpected output path in native action")
        paths.add(path)
    if not paths:
        raise ValueError("no configured native link inputs")
    repos = Counter(
        p.split("/external/", 1)[1].split("/")[0] if "/external/" in p else "workspace"
        for p in paths
    )
    return {
        "target": target,
        "action_key": action["actionKey"],
        "repositories": dict(sorted(repos.items())),
        "configured_inputs": sorted(paths),
        "configured_input_summary": _configured_input_summary(
            graph, action, files, fragments, sets
        ),
    }


def cached_archives(cache: Path, report: dict, catalog: dict) -> dict:
    """Rehash the BCR archives Bazel cached. Do not infer a hit from a path alone."""
    root = cache / "content_addressable" / "sha256"
    checked = {}
    for repo in report["repositories"]:
        component = catalog["repositories"][repo]["component"]
        if "upstream" not in component:
            continue
        key = repo.removesuffix("+") + "@" + component["version"]
        source_hash = report["registry_sources"][key]
        if source_hash != component["upstream"]["registry_sha256"]:
            raise ValueError("review changed registry source")
        source = root / source_hash / "file"
        checked[key] = None
        if not source.is_file():
            continue
        data = source.read_bytes()
        if hashlib.sha256(data).hexdigest() != source_hash:
            raise ValueError("cached registry metadata mismatch")
        integrity = json.loads(data)["integrity"]
        if not re.fullmatch(r"sha256-[A-Za-z0-9+/]{43}=", integrity):
            raise ValueError("unsupported archive integrity")
        expected = base64.b64decode(integrity.removeprefix("sha256-"), validate=True).hex()
        archive = root / expected / "file"
        if archive.is_file():
            with archive.open("rb") as stream:
                actual = hashlib.file_digest(stream, "sha256").hexdigest()
            if actual != expected:
                raise ValueError("cached registry archive mismatch")
            checked[key] = actual
    return dict(sorted(checked.items()))


def capture(
    ws: Path, bazel: str, flags: list[str], native: Path, output: Path, map_file: Path
) -> None:
    from .link_map import summarize_map

    # Windows npm installs bazelisk as a .cmd shim. A regex alternation
    # can become a shell pipe there. Select C++ actions by prefix and keep
    # the exact mnemonic filter in the producer traversal above.
    query = f'mnemonic("Cpp.*", deps(//pymecari_native:{native.name}))'
    raw = subprocess.check_output(
        [bazel, "aquery", *flags, "--output=jsonproto", "--include_commandline=false", query],
        cwd=ws,
    )
    report = summarize(json.loads(raw), native.name)
    report["link_map"] = summarize_map(map_file, native.name, report["configured_inputs"], root=ws)
    report["build_library_sha256"] = hashlib.sha256(native.read_bytes()).hexdigest()
    report["module_sha256"] = hashlib.sha256((ws / "MODULE.bazel").read_bytes()).hexdigest()
    lock = ws / "MODULE.bazel.lock"
    report["lock_sha256"] = (
        hashlib.sha256(lock.read_bytes()).hexdigest() if lock.is_file() else None
    )
    report["registry_sources"] = registry_sources(
        json.loads(lock.read_text(encoding="utf-8")) if lock.is_file() else {}
    )
    cache = subprocess.check_output([bazel, "info", "repository_cache"], cwd=ws).decode().strip()
    if not cache or not Path(cache).is_absolute():
        raise ValueError("missing absolute Bazel repository cache path")
    catalog = json.loads(Path(__file__).with_name("native_catalog.json").read_bytes())
    report["registry_archives"] = cached_archives(Path(cache), report, catalog)
    output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")


def license_inventory(report: dict, archive: zipfile.ZipFile) -> dict:
    """Identify matching shipped notices, leaving unrecognized inputs explicit."""
    bundled = {}
    for name in archive.namelist():
        if ".dist-info/licenses/licenses/" in name:
            key = name.rsplit("/", 1)[1].rsplit("-", 1)[0]
            bundled[key] = hashlib.sha256(archive.read(name)).hexdigest()
    return {
        repo: bundled.get("mecari" if repo == "workspace" else repo.rstrip("+"))
        for repo in report["repositories"]
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("report", type=Path)
    parser.add_argument("wheel_dir", type=Path)
    parser.add_argument("revision")
    args = parser.parse_args()
    if not re.fullmatch("[0-9a-f]{40}", args.revision):
        parser.error("expected full build SHA")
    report = json.loads(args.report.read_text(encoding="utf-8"))
    (wheel,) = args.wheel_dir.glob("*.whl")
    name = report["target"].split(":")[-1]
    with zipfile.ZipFile(wheel) as archive:
        data = archive.read("pymecari/_lib/" + name)
        report["bundled_license_sha256"] = license_inventory(report, archive)
    report.update(
        source_sha=args.revision,
        name=wheel.name,
        sha256=hashlib.sha256(wheel.read_bytes()).hexdigest(),
        wheel_library_sha256=hashlib.sha256(data).hexdigest(),
    )
    if report["build_library_sha256"] != report["wheel_library_sha256"]:
        raise ValueError("wheel repair changed the mapped library; review the new binary")
    args.report.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
