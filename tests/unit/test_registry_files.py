"""Registry digest binding, including nested overlays and patch drift."""

import base64
import hashlib
import json

import pytest
from scripts.ci import registry_files as registry


def test_registry_integrity(monkeypatch: pytest.MonkeyPatch) -> None:
    base = "https://bcr.bazel.build/modules/example/1/"
    digest = hashlib.sha256(b"test")
    integrity = "sha256-" + base64.b64encode(digest.digest()).decode()
    files = {
        base + "source.json": json.dumps(
            {
                "patches": {"source.patch": integrity},
                "overlay": {"src/BUILD": integrity},
                "integrity": "archive",
            }
        ).encode(),
        base + "patches/source.patch": b"test",
        base + "overlay/src/BUILD": b"test",
    }
    monkeypatch.setattr(registry, "_read", files.__getitem__)
    component = {
        "version": "1",
        "upstream": {"registry_sha256": hashlib.sha256(files[base + "source.json"]).hexdigest()},
    }
    catalog = {"repositories": {"example+": {"component": component}}}
    record = registry.verify_registry(catalog)["example+"]
    assert record["files"] == dict.fromkeys(
        ("patches/source.patch", "overlay/src/BUILD"), digest.hexdigest()
    )
    files[base + "overlay/src/BUILD"] = b"changed"
    with pytest.raises(ValueError, match="integrity"):
        registry.verify_registry(catalog)
    files[base + "source.json"] = b"changed"
    with pytest.raises(ValueError, match="source changed"):
        registry.verify_registry(catalog)
