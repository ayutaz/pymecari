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


def _coff_symbols(path: Path) -> set[bytes]:
    """Read the first linker member of a COFF archive, without running its contents."""
    with path.open("rb") as stream:
        if stream.read(8) != b"!<arch>\n":
            raise ValueError("expected COFF archive")
        header = stream.read(60)
        if header[:16].rstrip() != b"/" or header[58:] != b"\x60\n":
            raise ValueError("missing COFF symbol index")
        size = int(header[48:58])
        if not 4 <= size <= path.stat().st_size - 68:
            raise ValueError("invalid COFF index size")
        index = stream.read(size)
    count = int.from_bytes(index[:4], "big")
    names = index[4 + 4 * count :].split(b"\0")
    if len(names) <= count or any(names[count:]) or not all(names[:count]):
        raise ValueError("invalid COFF symbol count")
    return set(names[:count])


def _windows_owners(
    root: Path, inputs: list[str], by_name: dict[str, list[int]], lines: list[str]
) -> dict[str, set[int]]:
    """One short lib:object spelling can appear for more than one archive.

    A public symbol unique to an archive is a positive witness. Never choose
    among shared definitions or assume that a single witness owns every row.
    """
    tables = {
        name: {i: _coff_symbols(root / inputs[i]) for i in indices}
        for name, indices in by_name.items()
        if len(indices) > 1 and name.endswith(".lib")
    }
    owners = defaultdict(set)
    for line in lines:
        match = _PUBLIC.match(line)
        if not match:
            continue
        archive, sep, _ = match[1].rpartition(":")
        key = _basename(archive).lower().removesuffix(".lib") + ".lib"
        if not sep or key not in tables:
            continue
        symbol = line.split()[1].encode()
        found = [i for i, names in tables[key].items() if symbol in names]
        if len(found) == 1:
            owners[match[1]].add(found[0])
    return owners


def _darwin_origin(source: str, member: str) -> str:
    """Classify Apple SDK and linker entries without emitting arbitrary paths."""
    leaf = _basename(source)
    if leaf in {"linker synthesized", "linker-synthesized", "ld: synthesized"}:
        return "linker-synthesized"
    if re.fullmatch(r"libclang_rt\.[\w.-]+\.a", leaf):
        return f"{leaf}({member})" if member else leaf
    if ("/usr/lib/" in source or "/System/Library/Frameworks/" in source) and re.fullmatch(
        r"[\w.+-]+\.(?:tbd|dylib)", leaf, re.ASCII
    ):
        return leaf
    if re.fullmatch(r"[\w.+-]+\.(?:a|o|dylib|tbd)", leaf, re.ASCII):
        return "other-" + leaf.rsplit(".", 1)[-1]
    return "unknown"


def summarize_map(path: Path, library: str, inputs: list[str], *, root: Path | None = None) -> dict:
    """Attribute only unambiguous origins. MSVC maps may omit archive paths."""
    suffix = Path(library).suffix
    raw = path.read_bytes()
    lines = raw.decode("utf-8", errors="replace").splitlines()
    origins = _observed(lines, suffix)
    by_name = defaultdict(list)
    exact = {name: index for index, name in enumerate(inputs)}
    for index, name in enumerate(inputs):
        by_name[_basename(name).lower()].append(index)
    owners = _windows_owners(root, inputs, by_name, lines) if suffix == ".dll" and root else {}
    matches_by_symbol = 0
    darwin = defaultdict(int)
    runtime_hashes = {}
    checked = set()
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
        if len(candidates) > 1 and origin in owners:
            for index in owners[origin]:
                matched[index].add(member)
            matches_by_symbol += 1
            continue
        if len(candidates) == 1:
            matched[candidates[0]].add(member)
        else:
            if suffix == ".dylib":
                darwin[_darwin_origin(source, member)] += 1
            # Only standard runtime filenames are safe to show outside Bazel.
            if not re.fullmatch(
                r"(?:crt\w*\.o|lib(?:stdc\+\+|gcc(?:_eh)?|clang_rt[\w.-]*)\.a|"
                r"(?:libcmt|libvcruntime|libucrt|libcpmt|oldnames|msvcprt|ucrt|vcruntime)\.lib)",
                name,
            ):
                name = "sha256-" + hashlib.sha256(origin.encode()).hexdigest()
                member = ""
            elif (
                suffix == ".so"
                and root is not None
                and Path(source).is_absolute()
                and source not in checked
            ):
                # Linux maps name the selected runtime files, including startup objects.
                checked.add(source)
                with Path(source).open("rb") as stream:
                    digest = hashlib.file_digest(stream, "sha256").hexdigest()
                if runtime_hashes.setdefault(name, digest) != digest:
                    raise ValueError("conflicting runtime library digests")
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
        "coff_origins_with_unique_symbols": matches_by_symbol,
        "darwin_external_origins": dict(sorted(darwin.items())),
        "linux_runtime_sha256": dict(sorted(runtime_hashes.items())),
        "unattributed": sorted(other),
        "ambiguous": sorted(ambiguous),
    }
