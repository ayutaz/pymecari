#!/usr/bin/env python3
"""Fail if a pytest JUnit XML report has no tests, or has skipped tests.

Integration tests skip themselves when the native library or a model is missing.
In CI both are provided on purpose, so a skip means the setup is broken and must
not be reported as green.

Expected failures (``pytest.mark.xfail``; JUnit ``<skipped type="pytest.xfail">``) are
not skips: they are deliberate and reported, not counted. A strict xfail that passes is a
failure in the report, so it still fails the run.

Usage: python scripts/ci/assert_no_skips.py report.xml [--allow-skip-regex REGEX]
"""

from __future__ import annotations

import argparse
import re
import sys
import xml.etree.ElementTree as ET
from pathlib import Path


def check(report: Path, allow: str | None = None) -> int:
    root = ET.parse(report).getroot()
    cases = list(root.iter("testcase"))
    skipped = []
    for case in cases:
        node = case.find("skipped")
        if node is None:
            continue
        name = f"{case.get('classname')}::{case.get('name')}"
        reason = node.get("message") or (node.text or "").strip()
        if node.get("type") == "pytest.xfail":
            print(f"expected failure (xfail): {name}: {reason}")
            continue
        if allow and re.search(allow, f"{name} {reason}"):
            print(f"allowed skip: {name}: {reason}")
            continue
        skipped.append((name, reason))
    print(f"{report}: {len(cases)} test cases, {len(skipped)} disallowed skips")
    if not cases:
        print(f"::error title=assert_no_skips::{report} contains no test cases")
        return 1
    for name, reason in skipped:
        print(f"::error title=unexpected skip::{name}: {reason}")
    return 1 if skipped else 0


def main() -> int:
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    ap.add_argument("report", type=Path)
    ap.add_argument(
        "--allow-skip-regex", help="skips whose 'classname::name reason' matches are tolerated"
    )
    args = ap.parse_args()
    return check(args.report, args.allow_skip_regex)


if __name__ == "__main__":
    sys.exit(main())
