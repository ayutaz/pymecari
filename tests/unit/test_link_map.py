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
