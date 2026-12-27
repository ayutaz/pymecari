"""Synthetic maps exercise live/dead, ambiguous and private origins."""

import json
from pathlib import Path

import pytest
from scripts.ci.link_map import summarize_map


def test_elf_sections(tmp_path: Path) -> None:
    file = tmp_path / "test.map"
    file.write_text(
        "  ab ab 10 4 bazel-out/example.o:(.text)\n"
        "  0 0 0 1 bazel-out/dead.o:(.text)\n"
        "  1 1 a 4 /private/path/libgcc.a(runtime.o):(.data)\n"
        "  1 1 a 4 /private/path/secret.o:(.data)\n"
    )
    data = summarize_map(file, "lib.so", ["bazel-out/example.o", "bazel-out/dead.o"])
    assert data["inputs"] == [{"index": 0, "members": []}]
    assert "libgcc.a(runtime.o)" in data["unattributed"]
    assert "private" not in json.dumps(data)
    assert "secret" not in json.dumps(data)
    file.write_text(
        " .text 0x003 0x003 bazel-out/dead.o\nLinker script and memory map\n"
        " .text 0x003 0x003 bazel-out/example.o\n"
    )
    assert summarize_map(file, "lib.so", ["bazel-out/example.o"])["inputs"] == data["inputs"]


def test_darwin_stripping(tmp_path: Path) -> None:
    file = tmp_path / "test.map"
    file.write_text(
        "[  1] /private/bazel-out/example.a[2](live.o)\n"
        "[  2] bazel-out/example.a(dead.o)\n"
        "0x100 0x2 [  1] _sym\n# Dead Stripped Symbols:\n0x101 0x3 [  2] _other\n"
    )
    data = summarize_map(file, "lib.dylib", ["bazel-out/example.a"])
    assert data["inputs"] == [{"index": 0, "members": ["live.o"]}]


def test_windows_ambiguous_archives(tmp_path: Path) -> None:
    file = tmp_path / "test.map"
    file.write_text(
        " 0001:00000012 name 1800001 f  example:foo.obj\n"
        " 0001:00000014 name 1800003 f  common:bar.obj\n"
    )
    data = summarize_map(file, "lib.dll", ["a/example.lib", "a/common.lib", "b/common.lib"])
    assert data["inputs"] == [{"index": 0, "members": ["foo.obj"]}]
    assert len(data["ambiguous"]) == 1
    with pytest.raises(ValueError, match="no configured"):
        summarize_map(file, "lib.dll", ["unrelated.lib"])


def _archive(path: Path, symbols: list[bytes]) -> None:
    path.parent.mkdir(exist_ok=True)
    payload = (
        len(symbols).to_bytes(4, "big") + bytes(len(symbols) * 4) + b"\0".join(symbols) + b"\0"
    )
    path.write_bytes(
        b"!<arch>\n" + b"/".ljust(48) + str(len(payload)).encode().ljust(10) + b"\x60\n" + payload
    )


def test_coff_uses_only_unique_witnesses(tmp_path: Path) -> None:
    names = ["a/common.lib", "b/common.lib"]
    _archive(tmp_path / names[0], [b"foo", b"shared"])
    _archive(tmp_path / names[1], [b"bar", b"shared"])
    path = tmp_path / "test.map"
    path.write_text(
        " 0001:00000012 foo 1800001 f common:item.obj\n"
        " 0001:00000014 bar 1800003 f common:item.obj\n"
        " 0001:00000016 shared 1800004 f common:other.obj\n"
    )
    data = summarize_map(path, "lib.dll", names, root=tmp_path)
    assert data["inputs"] == [{"index": i, "members": ["item.obj"]} for i in range(2)]
    assert data["coff_origins_with_unique_symbols"] == 1
    assert len(data["ambiguous"]) == 1
    assert "shared" not in json.dumps(data)
    (tmp_path / names[1]).write_bytes(b"!<arch>\n")
    with pytest.raises(ValueError, match="COFF"):
        summarize_map(path, "lib.dll", names, root=tmp_path)


def test_darwin_external_classification_drops_private_paths(tmp_path: Path) -> None:
    path = tmp_path / "test.map"
    path.write_text(
        "[  1] bazel-out/example.a[2](live.o)\n"
        "[  2] /private/sdk/usr/lib/libc++.1.tbd\n"
        "[  3] /private/secret.o\n"
        "0x100 0x2 [  1] _sym\n0x102 0x1 [  2] _stub\n0x104 0x4 [  3] _secret\n"
    )
    data = summarize_map(path, "lib.dylib", ["bazel-out/example.a"])
    assert data["darwin_external_origins"] == {"libc++.1.tbd": 1, "other-o": 1}
    assert "private" not in json.dumps(data)
    assert "secret" not in json.dumps(data)
