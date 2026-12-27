"""Reduce linker maps to configured input indices and member names.

Raw maps contain paths, symbols and addresses. Never publish them. A matched
member is positive evidence only. Missing symbols (e.g. merged constants,
inlining, dead stripping) cannot establish absence of a dependency.
"""

from __future__ import annotations

import hashlib
import re
from collections import defaultdict
from pathlib import Path

_LLD = re.compile(r"^\s*[\da-fA-F]+\s+[\da-fA-F]+\s+([\da-fA-F]+)\s+\d+\s+(.+?):\(")
_GNU = re.compile(r"^\s*(?:\.\S+\s+)?0x[\da-fA-F]+\s+0x([\da-fA-F]+)\s+(.+)$")
_APPLE_OBJECT = re.compile(r"^\s*\[\s*(\d+)\]\s+(.+)$")
_APPLE_SYMBOL = re.compile(r"^0x\w+\s+0x([\da-fA-F]+)\s+\[\s*(\d+)\]")
_PUBLIC = re.compile(r"^\s*[\da-fA-F]+:[\da-fA-F]+\s+\S+\s+[\da-fA-F]+\s+(?:[fi]\s+)*(\S+)\s*$")
_FORMATS = {
    ".so": "nonempty_sections",
    ".dylib": "live_symbols",
    ".dll": "mapped_symbols",
}


def _observed(lines: list[str], suffix: str) -> set[str]:
    origins = set()
    apple = {}
    gnu = False
    for line in lines:
        if suffix == ".so":
            if line.startswith("Linker script and memory map"):
                gnu = True
            match = (_GNU if gnu else _LLD).match(line)
            if match and int(match[1], 16) and match[2].endswith((".o", ".o)")):
                origins.add(match[2])
        elif suffix == ".dylib":
            if line.startswith("# Dead Stripped Symbols"):
                break
            if obj := _APPLE_OBJECT.match(line):
                apple[obj[1]] = obj[2]
            if (sym := _APPLE_SYMBOL.match(line)) and int(sym[1], 16) and sym[2] != "0":
                origins.add(apple[sym[2]])
        elif (
            suffix == ".dll"
            and (row := _PUBLIC.match(line))
            and row[1].lower().endswith((".obj", ".o"))
        ):
            origins.add(row[1])
    return origins


def _basename(value: str) -> str:
    return value.replace("\\", "/").rsplit("/", 1)[-1]


def summarize_map(path: Path, library: str, inputs: list[str]) -> dict:
    """Attribute only unambiguous origins. MSVC maps may omit archive paths."""
    suffix = Path(library).suffix
    raw = path.read_bytes()
    origins = _observed(raw.decode("utf-8", errors="replace").splitlines(), suffix)
    by_name = defaultdict(list)
    exact = {name: index for index, name in enumerate(inputs)}
    for index, name in enumerate(inputs):
        by_name[_basename(name).lower()].append(index)
    matched = defaultdict(set)
    other = set()
    ambiguous = set()
    for origin in origins:
        source = origin.replace("\\", "/")
        member = ""
        if suffix == ".dll" and ":" in _basename(source):
            source, member = source.rsplit(":", 1)
            if not source.lower().endswith(".lib"):
                source += ".lib"
        elif source.endswith(")") and "(" in source:
            source, member = source[:-1].rsplit("(", 1)
            source = re.sub(r"\[\d+\]$", "", source)
        if "/bazel-out/" in source:
            source = "bazel-out/" + source.split("/bazel-out/", 1)[1]
        name = _basename(source).lower()
        member = _basename(member)
        candidates = by_name[name] if suffix == ".dll" else []
        if source in exact:
            candidates = [exact[source]]
        if not re.fullmatch(r"[\w+.,~-]*", member, re.ASCII):
            member = "sha256-" + hashlib.sha256(member.encode()).hexdigest()
        if len(candidates) == 1:
            matched[candidates[0]].add(member)
        else:
            # Only standard runtime filenames are safe to show outside Bazel.
            if not re.fullmatch(
                r"(?:crt\w*\.o|lib(?:stdc\+\+|gcc(?:_eh)?|clang_rt[\w.-]*)\.a|"
                r"(?:libcmt|libvcruntime|libucrt|libcpmt|oldnames|msvcprt|ucrt|vcruntime)\.lib)",
                name,
            ):
                name = "sha256-" + hashlib.sha256(origin.encode()).hexdigest()
                member = ""
            group = ambiguous if candidates else other
            group.add(f"{name}({member})" if member else name)
    if not matched:
        raise ValueError("no configured native inputs matched the linker map")
    return {
        "observation": _FORMATS[suffix],
        "sha256": hashlib.sha256(raw).hexdigest(),
        "inputs": [
            {"index": index, "members": sorted(members - {""})}
            for index, members in sorted(matched.items())
        ],
        "unattributed": sorted(other),
        "ambiguous": sorted(ambiguous),
    }
