"""Allow Pages only for a dated release with both Python distributions on PyPI."""

import json
import os
import re
import urllib.request
from datetime import date
from pathlib import Path


def released_version(changelog: str) -> str | None:
    for title in re.findall(r"^## (.+)$", changelog, re.MULTILINE):
        if title == "[Unreleased]":
            continue
        match = re.fullmatch(r"\[(\d+\.\d+\.\d+)\] - (\d{4}-\d{2}-\d{2})", title)
        if not match:
            return None
        date.fromisoformat(match[2])
        return match[1]
    return None


def published(version: str, metadata: dict) -> bool:
    info = metadata["info"]
    kinds = {item["packagetype"] for item in metadata["urls"] if not item["yanked"]}
    return (
        info["name"] == "pymecari"
        and info["version"] == version
        and {"bdist_wheel", "sdist"} <= kinds
    )


def main() -> None:
    version = released_version(Path("CHANGELOG.md").read_text(encoding="utf-8"))
    if version is None:
        print("Pages stays on the previous release until the publication record is dated.")
        return
    url = f"https://pypi.org/pypi/pymecari/{version}/json"
    with urllib.request.urlopen(url, timeout=20) as response:
        if not published(version, json.load(response)):
            raise SystemExit("Could not verify the recorded release on PyPI. Pages unchanged.")
    with Path(os.environ["GITHUB_OUTPUT"]).open("a", encoding="utf-8") as output:
        print("publish=true", file=output)


if __name__ == "__main__":
    main()
