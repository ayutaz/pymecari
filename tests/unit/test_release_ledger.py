"""Offline consistency between the public audit ledger and the human checklist."""

from __future__ import annotations

import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
AUDIT = ROOT / "docs" / "audit"


def test_release_ledger_matches_remaining_work() -> None:
    ledger = json.loads((AUDIT / "v0.5.0-ledger.json").read_bytes())
    rows = ledger["requirements"]
    ids = {row["id"] for row in rows}
    assert len(ids) == len(rows)
    record = (
        (AUDIT / "remaining-scope.md")
        .read_text(encoding="utf8")
        .split("## Historical checkpoints")[0]
    )
    pending, verified = record.split("### 確認済みの範囲")
    pattern = r"\b[A-Z]+-\d{2}\b"
    # IDs next to Japanese punctuation and inside a Markdown table.
    assert set(re.findall(pattern, pending)) == {
        r["id"] for r in rows if r["status"] == "incomplete"
    }
    assert set(re.findall(pattern, verified)) == {
        r["id"] for r in rows if r["status"] != "incomplete"
    }
    for row in rows:
        assert row["status"] in ledger["allowed_states"]
        assert bool(row["blockers"]) == (row["status"] == "incomplete"), row["id"]
        assert row["evidence"], row["id"]
        for path in row["tests"]:
            if path.startswith("tests/"):
                assert (ROOT / path).is_file(), (row["id"], path)
        for path in row["evidence"]:
            # Some source references are deliberately excluded from the sdist.
            if (ROOT / ".git").exists() or path.startswith("docs/"):
                assert (ROOT / path).is_file(), (row["id"], path)
    if ledger["release_ready"]:
        assert all(r["status"] != "incomplete" for r in rows if r["priority"] == "P0")


def test_documented_native_minor_tracks_header() -> None:
    header = (ROOT / "native/include/pymecari/mecari_capi.h").read_text(encoding="utf8")
    match = re.search(r"^#define MECARI_CAPI_ABI_MINOR_VERSION (\d+)$", header, re.MULTILINE)
    assert match
    minor = match[1]
    architecture = (ROOT / "docs/ARCHITECTURE.md").read_text(encoding="utf8")
    assert f"`MECARI_CAPI_ABI_MINOR_VERSION` (currently `{minor}`)" in architecture
    table = architecture.split("| Minor | Function | Purpose |")[1].split("\n\n")[0]
    assert {int(n) for n in re.findall(r"^\| (\d+) \|", table, re.MULTILINE)} == set(
        range(int(minor) + 1)
    )
    api = (ROOT / "docs/API.md").read_text(encoding="utf8")
    assert f"C ABI v1 minors 4--{minor}" in api
