#!/usr/bin/env python3
# Copyright 2026 pymecari authors.
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.
"""Builds the pymecari native library (mecari_capi) with Bazel.

Steps (docs/ARCHITECTURE.md section 5):

1. Export the pinned upstream submodule (third_party/mecari) with
   ``git archive`` into ``build/ws``. In an sdist (no git, or
   third_party/mecari is a plain directory) the tree is copied instead. The
   pinned commit is read from ``native/UPSTREAM_COMMIT``; when git is
   available it must match the submodule HEAD.
2. Apply ``patches/*.patch`` in lexical order (``git apply``, or a small
   built-in unified-diff applier when git is not available).
3. Copy ``native/`` to ``build/ws/pymecari_native/``.
4. Write ``.bazelversion`` and run ``bazelisk build`` inside ``build/ws`` so that
   the upstream ``.bazelrc`` and MODULE.bazel overrides apply unchanged.
5. Copy the shared library to ``src/pymecari/_lib/`` (and, with
   ``--with-cli``, the official CLI to ``build/bin/``).

Only the standard library is used, and no shell is invoked, so the script runs
on Linux, macOS and Windows alike.
"""

from __future__ import annotations

import argparse
import io
import os
import platform
import re
import secrets
import shutil
import stat
import subprocess
import sys
import tarfile
import tempfile
import time
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
UPSTREAM_DIR = REPO_ROOT / "third_party" / "mecari"
NATIVE_DIR = REPO_ROOT / "native"
PATCHES_DIR = REPO_ROOT / "patches"
UPSTREAM_COMMIT_FILE = NATIVE_DIR / "UPSTREAM_COMMIT"
DEFAULT_WS = REPO_ROOT / "build" / "ws"
DEFAULT_OUT = REPO_ROOT / "src" / "pymecari" / "_lib"
DEFAULT_BIN = REPO_ROOT / "build" / "bin"

BAZEL_VERSION = "9.x"
LIB_TARGET = "//pymecari_native:mecari_capi"
CLI_TARGET = "//mecari:mecari_analyze_main"
TEST_TARGETS = ["//pymecari_native/tests:all"]

# Lines appended to the upstream .bazelrc in the build workspace so that the
# configs defined in native/pymecari.bazelrc (e.g. --config=pymecari_static_cxx)
# are available.
BAZELRC_IMPORT = "\n# Added by pymecari scripts/build_native.py\ntry-import %workspace%/pymecari_native/pymecari.bazelrc\n"


def log(msg: str) -> None:
    print(f"[build_native] {msg}", flush=True)


def run(cmd: list[str], cwd: Path, *, capture: bool = False, env: dict[str, str] | None = None) -> str:
    log("$ " + " ".join(cmd) + f"   (cwd={cwd})")
    if capture:
        res = subprocess.run(cmd, cwd=cwd, check=False, stdout=subprocess.PIPE, env=env)
        if res.returncode != 0:
            raise SystemExit(f"command failed ({res.returncode}): {' '.join(cmd)}")
        return res.stdout.decode("utf-8", "replace")
    res = subprocess.run(cmd, cwd=cwd, check=False, env=env)
    if res.returncode != 0:
        raise SystemExit(f"command failed ({res.returncode}): {' '.join(cmd)}")
    return ""


def shared_lib_name() -> str:
    if sys.platform == "win32":
        return "mecari_capi.dll"
    if sys.platform == "darwin":
        return "libmecari_capi.dylib"
    return "libmecari_capi.so"


def _git() -> str | None:
    """The git executable, or None (also when PYMECARI_NO_GIT=1, to emulate an
    environment without git)."""
    if os.environ.get("PYMECARI_NO_GIT") == "1":
        return None
    return shutil.which("git")


def _upstream_git_head(git: str | None) -> str | None:
    """HEAD of third_party/mecari if it is its own git checkout (submodule),
    else None. A ceiling keeps git from finding an enclosing repository, e.g.
    an sdist unpacked inside another checkout."""
    if git is None or not (UPSTREAM_DIR / ".git").exists():
        return None
    env = dict(os.environ, GIT_CEILING_DIRECTORIES=str(UPSTREAM_DIR.parent))
    res = subprocess.run([git, "-C", str(UPSTREAM_DIR), "rev-parse", "--show-toplevel", "HEAD"],
                         check=False, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, env=env)
    if res.returncode != 0:
        return None
    toplevel, head = res.stdout.decode().splitlines()
    if Path(toplevel).resolve() != UPSTREAM_DIR.resolve():
        return None
    return head


def upstream_commit() -> str:
    """The pinned upstream commit (native/UPSTREAM_COMMIT), checked against
    the submodule HEAD when the submodule is a git checkout."""
    pinned = None
    if UPSTREAM_COMMIT_FILE.exists():
        pinned = UPSTREAM_COMMIT_FILE.read_text(encoding="utf-8").strip()
        if not re.fullmatch(r"[0-9a-f]{40}", pinned):
            raise SystemExit(f"{UPSTREAM_COMMIT_FILE}: expected a 40-digit commit SHA, got {pinned!r}")
    head = _upstream_git_head(_git())
    if pinned is None:
        if head is None:
            raise SystemExit(f"{UPSTREAM_COMMIT_FILE} is missing and {UPSTREAM_DIR} is not a git checkout")
        log(f"warning: {UPSTREAM_COMMIT_FILE} is missing; using submodule HEAD {head}")
        return head
    if head is not None and head != pinned:
        raise SystemExit(
            f"third_party/mecari is at {head} but native/UPSTREAM_COMMIT pins {pinned}. "
            "Check out the pinned commit (`git submodule update`), or, when bumping the "
            "submodule on purpose, write the new SHA to native/UPSTREAM_COMMIT."
        )
    return pinned


def export_upstream(ws: Path, commit: str) -> None:
    git = _git()
    if _upstream_git_head(git) is not None:
        log(f"exporting upstream {commit} -> {ws} (git archive)")
        archive = subprocess.run(
            [git, "-c", "core.autocrlf=false", "-C", str(UPSTREAM_DIR), "archive", "--format=tar", commit],
            check=True,
            stdout=subprocess.PIPE,
        ).stdout
        with tarfile.open(fileobj=io.BytesIO(archive), mode="r:") as tar:
            if sys.version_info >= (3, 12):
                tar.extractall(ws, filter="data")
            else:  # pragma: no cover
                tar.extractall(ws)
        return
    # sdist: third_party/mecari is a plain copy of the pinned tree.
    log(f"copying upstream tree (pinned {commit}; not a git checkout) -> {ws}")
    ignore = shutil.ignore_patterns(".git", "bazel-*", "__pycache__", ".DS_Store")
    for child in UPSTREAM_DIR.iterdir():
        if child.name in (".git",) or child.name.startswith("bazel-"):
            continue
        if child.is_dir():
            shutil.copytree(child, ws / child.name, ignore=ignore, symlinks=True)
        else:
            shutil.copy2(child, ws / child.name)


def prepare_sdist_upstream(release: Path) -> None:
    """Use the same pinned bytes as native builds, within the sdist file list."""
    target = release / "third_party" / "mecari"
    if not (target / "MODULE.bazel").is_file():
        raise RuntimeError("missing Mecari sources; run git submodule update --init")
    if not (UPSTREAM_DIR / ".git").exists():
        return  # Repacking an unpacked sdist.
    if _upstream_git_head(_git()) is None:
        raise RuntimeError("git is required to package the Mecari submodule")
    with tempfile.TemporaryDirectory() as tmp:
        export_upstream(Path(tmp), upstream_commit())
        for member in target.rglob("*"):
            if member.is_file():
                source = Path(tmp) / member.relative_to(target)
                # setuptools may hard-link release files to the checkout.
                member.unlink()
                shutil.copy2(source, member)


_HUNK_RE = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@")


def _diff_path(header: str) -> str:
    path = header.rstrip("\r\n").split("\t", 1)[0]
    if path == "/dev/null":
        return path
    return path.split("/", 1)[1] if "/" in path else path  # -p1


def apply_unified_diff(text: str, root: Path) -> None:
    """Minimal `patch -p1` for git-style unified diffs (modify / create /
    delete text files). Used when git is not available. Context must match
    exactly (hunks may move); any mismatch is an error."""
    lines = text.splitlines(keepends=True)
    i = 0
    n_files = 0
    while i < len(lines):
        if not (lines[i].startswith("--- ") and i + 1 < len(lines) and lines[i + 1].startswith("+++ ")):
            i += 1
            continue
        old_path, new_path = _diff_path(lines[i][4:]), _diff_path(lines[i + 1][4:])
        i += 2
        hunks = []
        while i < len(lines) and lines[i].startswith("@@"):
            m = _HUNK_RE.match(lines[i])
            if not m:
                raise SystemExit(f"malformed hunk header: {lines[i]!r}")
            old_n = int(m.group(2)) if m.group(2) is not None else 1
            new_n = int(m.group(4)) if m.group(4) is not None else 1
            i += 1
            body: list[list[str]] = []
            o = n = 0
            while i < len(lines) and (o < old_n or n < new_n or lines[i].startswith("\\")):
                line = lines[i]
                if line.startswith("\\"):  # "\ No newline at end of file"
                    body[-1][1] = body[-1][1].rstrip("\r\n")
                    i += 1
                    continue
                tag, content = (" ", line) if line in ("\n", "\r\n") else (line[0], line[1:])
                if tag == " ":
                    o += 1
                    n += 1
                elif tag == "-":
                    o += 1
                elif tag == "+":
                    n += 1
                else:
                    raise SystemExit(f"malformed hunk line in {new_path}: {line!r}")
                body.append([tag, content])
                i += 1
            hunks.append((int(m.group(1)), old_n, body))

        target = root / (new_path if new_path != "/dev/null" else old_path)
        if old_path == "/dev/null":
            src: list[str] = []
        else:
            src = (root / old_path).read_bytes().decode("utf-8").splitlines(keepends=True)
        offset = 0
        for start, old_n, body in hunks:
            old_block = [c for t, c in body if t in " -"]
            new_block = [c for t, c in body if t in " +"]
            want = (start - 1 if old_n else start) + offset
            pos = None
            for delta in range(0, len(src) + 1):
                for cand in (want - delta, want + delta):
                    if 0 <= cand <= len(src) - len(old_block) and src[cand:cand + len(old_block)] == old_block:
                        pos = cand
                        break
                if pos is not None:
                    break
            if pos is None:
                raise SystemExit(f"patch does not apply: {target.relative_to(root)} near line {start}")
            src[pos:pos + len(old_block)] = new_block
            offset = pos - (start - 1 if old_n else start) + len(new_block) - len(old_block)
        if new_path == "/dev/null":
            target.unlink()
        else:
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes("".join(src).encode("utf-8"))
        n_files += 1
    if n_files == 0:
        raise SystemExit("no file diffs found in patch")


def apply_patch(patch: Path, ws: Path) -> None:
    git = _git()
    if git is not None:
        # build/ws usually lives inside the pymecari git repository; without a
        # ceiling git would resolve patch paths against that repository and
        # silently skip them. Outside of a repository `git apply` works like
        # patch(1).
        env = dict(os.environ, GIT_CEILING_DIRECTORIES=str(ws.parent))
        run([git, "apply", "-p1", "--verbose", "--whitespace=nowarn", str(patch)], cwd=ws, env=env)
    else:
        log(f"git not found; applying {patch.name} with the built-in applier")
        apply_unified_diff(patch.read_bytes().decode("utf-8"), ws)


UNKNOWN_VERSION = "0.0.0+unknown"

# A tag (leading "v" stripped) that is a plain release such as 0.1.0, or a
# release with a pre-release suffix such as 0.1.0rc1.
_TAG_VERSION_RE = re.compile(r"v?(?P<release>[0-9]+(?:\.[0-9]+)*)(?P<pre>(?:a|b|rc)[0-9]+)?")
# `git describe --tags --long --dirty --always`: <tag>-<distance>-g<hash>[-dirty],
# or only <hash>[-dirty] when there is no tag.
_DESCRIBE_RE = re.compile(r"(?:(?P<tag>.+)-(?P<distance>[0-9]+)-g)?(?P<node>[0-9a-f]{4,64})(?P<dirty>-dirty)?")


def _version_from_version_file(vf: Path) -> str | None:
    """__version__ from the setuptools-scm generated _version.py."""
    if not vf.is_file():
        return None
    text = vf.read_text(encoding="utf-8")
    m = re.search(r"^__version__\s*=\s*version\s*=\s*['\"]([^'\"]+)['\"]", text, re.M)
    if not m:
        m = re.search(r"^__version__\s*=\s*['\"]([^'\"]+)['\"]", text, re.M)
    return m.group(1) if m else None


def _version_from_setuptools_scm(root: Path) -> str | None:
    """setuptools_scm's version for root, if setuptools_scm is importable and
    finds a version (git checkout of root itself, or PKG-INFO of an sdist).
    setuptools_scm ignores repositories that only enclose root."""
    try:
        from setuptools_scm import get_version
    except ImportError:
        return None
    try:
        # No fallback_version: an undetectable version must fall through.
        return str(get_version(root=str(root)))
    except Exception as exc:  # noqa: BLE001 - LookupError, missing git, ...
        log(f"setuptools_scm: no version ({type(exc).__name__})")
        return None


def _version_from_pkg_info(root: Path) -> str | None:
    """Version: from PKG-INFO at the root of an unpacked sdist."""
    pkg_info = root / "PKG-INFO"
    if not pkg_info.is_file():
        return None
    m = re.search(r"^Version:\s*(\S+)\s*$", pkg_info.read_text(encoding="utf-8", errors="replace"), re.M)
    return m.group(1) if m else None


def version_from_git_describe(describe: str, count: int | None = None) -> str | None:
    """PEP 440 version from `git describe --tags --long --dirty --always`,
    following setuptools_scm's default scheme (guess-next-dev) closely:

    - ``v0.1.0-0-gabc1234``         -> ``0.1.0``
    - ``v0.1.0-3-gabc1234``         -> ``0.1.1.dev3+gabc1234``
    - ``v0.1.0-0-gabc1234-dirty``   -> ``0.1.1.dev0+gabc1234.dirty``
    - ``v0.1.0rc1-2-gabc1234``      -> ``0.1.0rc2.dev2+gabc1234``
    - ``abc1234`` (no tag, ``count`` commits) -> ``0.1.dev<count>+gabc1234``

    None when the output cannot be parsed (e.g. a tag that is not a version).
    """
    m = _DESCRIBE_RE.fullmatch(describe.strip())
    if not m:
        return None
    node, dirty = m.group("node"), bool(m.group("dirty"))
    local = f"+g{node}" + (".dirty" if dirty else "")
    if m.group("tag") is None:
        if count is None:
            return None
        return f"0.1.dev{count}{local}"
    tag = _TAG_VERSION_RE.fullmatch(m.group("tag"))
    if not tag:
        return None
    distance = int(m.group("distance"))
    release, pre = tag.group("release"), tag.group("pre")
    if distance == 0 and not dirty:
        return release + (pre or "")
    if pre:
        pm = re.fullmatch(r"([a-z]+)([0-9]+)", pre)
        assert pm is not None
        nxt = release + pm.group(1) + str(int(pm.group(2)) + 1)
    else:
        parts = release.split(".")
        parts[-1] = str(int(parts[-1]) + 1)
        nxt = ".".join(parts)
    return f"{nxt}.dev{distance}{local}"


def _version_from_git(root: Path) -> str | None:
    """Version from `git describe` when root itself is a git checkout (a
    ceiling keeps git from using a repository that only encloses root, e.g.
    an sdist unpacked inside another checkout)."""
    git = _git()
    if git is None or not (root / ".git").exists():
        return None
    env = dict(os.environ, GIT_CEILING_DIRECTORIES=str(root.parent))

    def git_out(*args: str) -> str | None:
        try:
            res = subprocess.run([git, "-C", str(root), *args], check=False,
                                 stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, env=env)
        except OSError:
            return None
        return res.stdout.decode("utf-8", "replace").strip() if res.returncode == 0 else None

    toplevel = git_out("rev-parse", "--show-toplevel")
    if toplevel is None or Path(toplevel).resolve() != root.resolve():
        return None
    describe = git_out("describe", "--tags", "--long", "--dirty", "--always",
                       "--match", "v[0-9]*", "--match", "[0-9]*")
    if describe is None:
        return None
    count = git_out("rev-list", "--count", "HEAD")
    return version_from_git_describe(describe, int(count) if count and count.isdigit() else None)


def package_version(root: Path | None = None) -> str:
    """The pymecari version compiled into the library (mecari_build_info's
    pymecari_native_version). In order: $PYMECARI_NATIVE_VERSION; the
    setuptools-scm generated src/pymecari/_version.py (wheel builds);
    setuptools_scm itself; PKG-INFO (unpacked sdist); `git describe`;
    else "0.0.0+unknown"."""
    env = os.environ.get("PYMECARI_NATIVE_VERSION")
    if env:
        return env
    root = REPO_ROOT if root is None else root
    for source in (
        lambda: _version_from_version_file(root / "src" / "pymecari" / "_version.py"),
        lambda: _version_from_setuptools_scm(root),
        lambda: _version_from_pkg_info(root),
        lambda: _version_from_git(root),
    ):
        version = source()
        if version:
            return version
    return UNKNOWN_VERSION


def write_build_info(dst: Path, commit: str) -> None:
    def q(v: str) -> str:
        return '"' + v.replace("\\", "\\\\").replace('"', '\\"') + '"'

    version = package_version()
    log(f"pymecari_native_version: {version}")
    (dst / "src" / "build_info.h").write_text(
        "// Generated by scripts/build_native.py. Do not edit.\n"
        "#ifndef PYMECARI_NATIVE_SRC_BUILD_INFO_H_\n"
        "#define PYMECARI_NATIVE_SRC_BUILD_INFO_H_\n"
        f"#define PYMECARI_NATIVE_VERSION {q(version)}\n"
        f"#define PYMECARI_UPSTREAM_COMMIT {q(commit)}\n"
        "#endif  // PYMECARI_NATIVE_SRC_BUILD_INFO_H_\n",
        encoding="utf-8",
    )


def check_export_lists() -> None:
    """The Windows .def file must list exactly the functions the C header
    exports (Linux/macOS use a mecari_* wildcard)."""
    header = (NATIVE_DIR / "include" / "pymecari" / "mecari_capi.h").read_text(encoding="utf-8")
    declared = set(re.findall(r"MECARI_CAPI_EXPORT\s[^;{]*?\b(mecari_\w+)\s*\(", header))
    def_text = (NATIVE_DIR / "mecari_capi.def").read_text(encoding="utf-8")
    body = def_text.split("EXPORTS", 1)[1] if "EXPORTS" in def_text else ""
    listed = {ln.split()[0] for ln in body.splitlines() if ln.strip() and not ln.strip().startswith(";")}
    if declared != listed:
        raise SystemExit(
            "native/mecari_capi.def is out of sync with mecari_capi.h: "
            f"missing {sorted(declared - listed)}, extra {sorted(listed - declared)}"
        )


def copy_native(ws: Path, commit: str) -> None:
    check_export_lists()
    dst = ws / "pymecari_native"
    if dst.exists():
        _remove(dst)
    shutil.copytree(
        NATIVE_DIR,
        dst,
        ignore=shutil.ignore_patterns("__pycache__", "bazel-*", ".DS_Store"),
    )
    write_build_info(dst, commit)


def _remove(path: Path) -> None:
    if path.is_symlink() or path.is_file():
        path.unlink()
    elif path.is_dir():
        def _onerror(func, p, _exc):  # read-only files on Windows
            os.chmod(p, stat.S_IWRITE)
            func(p)

        shutil.rmtree(path, onerror=_onerror)


def prepare_workspace(ws: Path) -> None:
    """Re-creates the workspace contents (keeps bazel-* convenience symlinks)."""
    if not (UPSTREAM_DIR / "MODULE.bazel").exists():
        raise SystemExit(
            f"{UPSTREAM_DIR} is empty; run `git submodule update --init` first."
        )
    ws.mkdir(parents=True, exist_ok=True)
    for child in ws.iterdir():
        if child.name.startswith("bazel-"):
            continue
        _remove(child)

    commit = upstream_commit()
    export_upstream(ws, commit)

    patches = sorted(PATCHES_DIR.glob("*.patch")) if PATCHES_DIR.is_dir() else []
    for patch in patches:
        log(f"applying {patch.name}")
        apply_patch(patch, ws)

    copy_native(ws, commit)

    (ws / ".bazelversion").write_text(BAZEL_VERSION + "\n", encoding="utf-8")
    bazelrc = ws / ".bazelrc"
    with bazelrc.open("a", encoding="utf-8") as f:
        f.write(BAZELRC_IMPORT)


def toolchain_args(args: argparse.Namespace) -> list[str]:
    """OS-specific Bazel flags. The C++ toolchain itself is Bazel's default
    (Xcode clang on macOS, the system clang/gcc on Linux, clang-cl on Windows
    via patches/0002). GLOOP_PORTABLE_BUILD (patches/0001, 0002) removes
    Gloop's Clang 22 / libc++ 22 / Linux-only checks, so no special LLVM is
    needed for the analyzer library."""
    flags: list[str] = []
    if sys.platform == "darwin" and args.macos_min:
        flags += [f"--macos_minimum_os={args.macos_min}",
                  f"--host_macos_minimum_os={args.macos_min}"]
    return flags


def bazel_common_args(args: argparse.Namespace, ws: Path) -> list[str]:
    flags = [f"--config={args.config}"]
    flags += toolchain_args(args)
    cache = os.environ.get("PYMECARI_BAZEL_DISK_CACHE")
    if cache:
        flags.append(f"--disk_cache={cache}")
    for cfg in args.extra_config:
        flags.append(f"--config={cfg}")
    flags.extend(args.bazel_arg)
    return flags


def bazel_output_files(bazel: str, ws: Path, flags: list[str], target: str) -> list[Path]:
    out = run([bazel, "cquery", *flags, "--output=files", target], cwd=ws, capture=True)
    files = []
    for line in out.splitlines():
        line = line.strip()
        if not line:
            continue
        p = Path(line)
        files.append(p if p.is_absolute() else ws / p)
    return files


def copy_artifact(src: Path, dst: Path) -> None:
    dst.parent.mkdir(parents=True, exist_ok=True)
    if dst.exists():
        os.chmod(dst, stat.S_IWRITE | stat.S_IREAD)
        dst.unlink()
    shutil.copyfile(src, dst)
    os.chmod(dst, 0o755)
    log(f"copied {src.name} -> {dst} ({dst.stat().st_size / 1e6:.2f} MB)")


def copy_runfiles(src_exe: Path, dst_exe: Path) -> None:
    """Copies <src_exe>.runfiles (symlinks dereferenced) and its manifest next to dst_exe."""
    src_dir = Path(f"{src_exe}.runfiles")
    if not src_dir.is_dir():
        raise SystemExit(f"runfiles tree not found: {src_dir}")
    dst_dir = Path(f"{dst_exe}.runfiles")
    if dst_dir.exists():
        shutil.rmtree(dst_dir)
    shutil.copytree(src_dir, dst_dir, symlinks=False)
    manifest = Path(f"{src_exe}.runfiles_manifest")
    if manifest.is_file():
        # Entries point into the Bazel output base; point them at the copy instead.
        lines = []
        for line in manifest.read_text(encoding="utf-8").splitlines():
            key = line.partition(" ")[0]
            lines.append(f"{key} {dst_dir / key}" if key else line)
        Path(f"{dst_exe}.runfiles_manifest").write_text("\n".join(lines) + "\n", encoding="utf-8")
    size = sum(f.stat().st_size for f in dst_dir.rglob("*") if f.is_file())
    log(f"copied {src_dir.name} -> {dst_dir} ({size / 1e6:.2f} MB)")


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--config", default="opt", choices=["opt", "dbg", "fastbuild"],
                   help="Bazel compilation mode config (upstream .bazelrc: opt/dbg)")
    p.add_argument("--extra-config", action="append", default=[],
                   help="additional --config=<name> (repeatable), e.g. pymecari_static_cxx, asan")
    p.add_argument("--with-cli", action="store_true",
                   help=f"also build the official CLI {CLI_TARGET} into build/bin/")
    p.add_argument("--force-cli", action="store_true", help=argparse.SUPPRESS)
    p.add_argument("--test", action="store_true",
                   help="also run the native gtest suite (bazel test //pymecari_native/tests:all)")
    p.add_argument("--out-dir", type=Path, default=DEFAULT_OUT,
                   help="where to copy the shared library (default: src/pymecari/_lib)")
    p.add_argument("--bin-dir", type=Path, default=DEFAULT_BIN,
                   help="where to copy the CLI binary (default: build/bin)")
    p.add_argument("--ws-dir", type=Path, default=DEFAULT_WS,
                   help="Bazel workspace directory (default: build/ws)")
    p.add_argument("--bazel", default=os.environ.get("BAZEL", "bazelisk"),
                   help="bazel / bazelisk executable (default: bazelisk, or $BAZEL)")
    p.add_argument("--bazel-arg", action="append", default=[],
                   help="extra argument passed verbatim to bazel build/test (repeatable)")
    p.add_argument("--macos-min", default=os.environ.get("MACOSX_DEPLOYMENT_TARGET"),
                   help="macOS deployment target, passed as --macos_minimum_os "
                        "(default: $MACOSX_DEPLOYMENT_TARGET; Bazel's default is the host version)")
    p.add_argument("--test-arg", action="append", default=[],
                   help="extra argument for `bazel test` only (repeatable). $MECARI_TEST_MODEL_DIR "
                        "is forwarded with --test_env automatically")
    p.add_argument("--prepare-only", action="store_true",
                   help="only (re-)create the Bazel workspace; do not run bazel")
    p.add_argument("--skip-sync", action="store_true",
                   help="do not re-create the workspace (only re-copy native/)")
    args = p.parse_args(argv)

    if args.with_cli and not sys.platform.startswith("linux") and not args.force_cli:
        raise SystemExit(
            "--with-cli: the official CLI (//mecari:mecari_analyze_main) uses gloop fibers and "
            "other Linux-specific Gloop code. It is only verified on Linux. "
            "Build it on Linux, or pass --force-cli to try anyway."
        )
    bazel = shutil.which(args.bazel) or args.bazel
    ws: Path = args.ws_dir.resolve()

    t0 = time.monotonic()
    if args.skip_sync and (ws / "MODULE.bazel").exists():
        copy_native(ws, upstream_commit())
    else:
        prepare_workspace(ws)
    if args.prepare_only:
        log(f"workspace ready: {ws}")
        return 0

    flags = bazel_common_args(args, ws)
    report = os.environ.get("PYMECARI_LINK_REPORT")
    if report:
        token = secrets.token_hex(12)
        flags.extend(
            [
                "--strategy=CppLink=local",
                "--define=pymecari_audit=1",
                f"--define=pymecari_map={token}",
            ]
        )
    targets = [LIB_TARGET]
    if args.with_cli:
        targets.append(CLI_TARGET)

    t_build = time.monotonic()
    run([bazel, "build", *flags, *targets], cwd=ws)
    build_secs = time.monotonic() - t_build

    lib_name = shared_lib_name()
    lib_files = [f for f in bazel_output_files(bazel, ws, flags, LIB_TARGET) if f.name == lib_name]
    if not lib_files:
        raise SystemExit(f"could not find {lib_name} in the outputs of {LIB_TARGET}")
    copy_artifact(lib_files[0], args.out_dir.resolve() / lib_name)

    if report:
        from ci.native_inputs import capture

        map_file = lib_files[0].with_name(f"link-{token}.map")
        try:
            capture(ws, bazel, flags, lib_files[0], Path(report), map_file)
        finally:
            map_file.unlink(missing_ok=True)

    if args.with_cli:
        exe = "mecari_analyze_main.exe" if sys.platform == "win32" else "mecari_analyze_main"
        cli_files = [f for f in bazel_output_files(bazel, ws, flags, CLI_TARGET) if f.name == exe]
        if not cli_files:
            raise SystemExit(f"could not find {exe} in the outputs of {CLI_TARGET}")
        copy_artifact(cli_files[0], args.bin_dir.resolve() / exe)
        # The CLI finds ICU's data through Bazel runfiles (@icu resolves it with
        # rules_cc's Runfiles). Without "<exe>.runfiles" next to the binary it
        # crashes with SIGSEGV in Runfiles::Rlocation, so copy the tree as well.
        copy_runfiles(cli_files[0], args.bin_dir.resolve() / exe)

    if args.test:
        test_flags = list(args.test_arg)
        model_dir = os.environ.get("MECARI_TEST_MODEL_DIR")
        if model_dir:
            test_flags.append(f"--test_env=MECARI_TEST_MODEL_DIR={Path(model_dir).resolve()}")
        run([bazel, "test", *flags, *test_flags, *TEST_TARGETS], cwd=ws)

    log(f"platform={platform.system()}-{platform.machine()} bazel build {build_secs:.1f}s, total {time.monotonic() - t0:.1f}s")
    return 0


if __name__ == "__main__":
    sys.exit(main())
