"""Check BCR additions against locked source.json and retain only public digests."""

from __future__ import annotations

import base64
import hashlib
import json
import re
import urllib.request
from concurrent.futures import ThreadPoolExecutor


def _read(url: str) -> bytes:
    with urllib.request.urlopen(url, timeout=45) as response:
        return response.read()


def _check(item: tuple[str, dict]) -> tuple[str, dict]:
    repo, component = item
    module = repo.removesuffix("+")
    version = component["version"]
    if not all(re.fullmatch(r"[a-zA-Z0-9][\w.+-]*", part) for part in (module, version)):
        raise ValueError("invalid registry key")
    base = f"https://bcr.bazel.build/modules/{module}/{version}/"
    source = _read(base + "source.json")
    digest = hashlib.sha256(source).hexdigest()
    if digest != component["upstream"]["registry_sha256"]:
        raise ValueError(f"registry source changed for {module}")
    data = json.loads(source)
    files = {}
    for kind in ("patches", "overlay"):
        for name, integrity in data.get(kind, {}).items():
            if not all(
                re.fullmatch(r"[a-zA-Z0-9_+.~-]+", p) and p not in {".", ".."}
                for p in name.split("/")
            ):
                raise ValueError("invalid registry file")
            path = f"{kind}/{name}"
            value = hashlib.sha256(_read(base + path)).digest()
            if "sha256-" + base64.b64encode(value).decode() != integrity:
                raise ValueError(f"registry integrity mismatch for {module}/{path}")
            files[path] = value.hex()
    return repo, {
        "version": version,
        "registry_sha256": digest,
        "declared_archive_integrity": data["integrity"],
        "files": files,
    }


def verify_registry(catalog: dict) -> dict:
    items = [
        (repo, entry["component"])
        for repo, entry in catalog["repositories"].items()
        if "upstream" in entry["component"]
    ]
    with ThreadPoolExecutor(max_workers=4) as pool:
        return dict(pool.map(_check, items))
