"""Record the configured native link action without archiving paths or environment variables."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import subprocess
import zipfile
from collections import Counter
from pathlib import Path

LIBRARIES = {"libmecari_capi.so", "libmecari_capi.dylib", "mecari_capi.dll"}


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
        parts = []
        fragment = files[number]
        while fragment:
            part = fragments[fragment]
            parts.append(part["label"])
            fragment = part.get("parentId")
        path = "/".join(reversed(parts))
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
    }


def capture(ws: Path, bazel: str, flags: list[str], native: Path, output: Path) -> None:
    query = f'mnemonic("CppLink", //pymecari_native:{native.name})'
    raw = subprocess.check_output(
        [bazel, "aquery", *flags, "--output=jsonproto", "--include_commandline=false", query],
        cwd=ws,
    )
    report = summarize(json.loads(raw), native.name)
    report["build_library_sha256"] = hashlib.sha256(native.read_bytes()).hexdigest()
    report["module_sha256"] = hashlib.sha256((ws / "MODULE.bazel").read_bytes()).hexdigest()
    lock = ws / "MODULE.bazel.lock"
    report["lock_sha256"] = (
        hashlib.sha256(lock.read_bytes()).hexdigest() if lock.is_file() else None
    )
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
    # Repair tools may rewrite the binary, so preserve both digests.
    args.report.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
