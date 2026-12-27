"""Verify the source shipped in the sdist, separately from wheel link evidence."""

from __future__ import annotations

import hashlib
import json
import tarfile
from pathlib import Path, PurePosixPath


def tree_hash(files: dict) -> str:
    """Digest a sorted manifest, independent of tar metadata."""
    return hashlib.sha256(
        json.dumps(files, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()


def source_inputs(path: Path, catalog: dict) -> dict:
    """Read regular files only. Never extract archive paths to disk."""
    files: dict[str, str] = {}
    prefix = path.name.removesuffix(".tar.gz") + "/"
    pin = catalog["repositories"]["workspace"]["component"]["version"]
    with tarfile.open(path, "r:gz") as archive:
        for member in archive:
            if member.isdir():
                continue
            name = member.name.removeprefix(prefix)
            if (
                name == member.name
                or not member.isfile()
                or name in files
                or not name
                or "\\" in name
                or any(part in {"", ".", ".."} for part in name.split("/"))
            ):
                raise ValueError("unexpected source archive member")
            stream = archive.extractfile(member)
            if stream is None:
                raise ValueError("missing source file")
            with stream:
                files[name] = hashlib.file_digest(stream, "sha256").hexdigest()
    if files.get("native/UPSTREAM_COMMIT") != hashlib.sha256((pin + "\n").encode()).hexdigest():
        raise ValueError("sdist upstream revision mismatch")
    source = {
        k.removeprefix("third_party/mecari/"): v
        for k, v in files.items()
        if k.startswith("third_party/mecari/")
    }
    patches = {k: v for k, v in files.items() if k.startswith("patches/") and k.endswith(".patch")}
    for label, members in (("upstream", source), ("patches", patches)):
        if not members or tree_hash(members) != catalog["sdist"][label]:
            raise ValueError(f"review changed sdist {label} contents")
    notices = {}
    for repo, entry in catalog["repositories"].items():
        stem = "mecari" if repo == "workspace" else repo.removesuffix("+")
        matches = [
            v
            for k, v in files.items()
            if PurePosixPath(k).parent == PurePosixPath("licenses")
            and k.rsplit("-", 1)[0] == "licenses/" + stem
        ]
        if matches != [entry["notice"]]:
            raise ValueError(f"sdist notice mismatch for {repo}")
        notices[repo] = matches[0]
    return {
        "upstream_revision": pin,
        "upstream_file_count": len(source),
        "upstream_sha256": tree_hash(source),
        "patches": dict(sorted(patches.items())),
        "notice_sha256": notices,
    }
