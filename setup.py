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
"""Build hooks for pymecari (metadata lives in pyproject.toml).

pymecari calls a native shared library (``mecari_capi``) through ctypes, so the
wheel does not depend on the Python ABI but does depend on the platform:

* ``bdist_wheel`` is tagged ``py3-none-<platform>`` (docs/ARCHITECTURE.md section 5, Wheels).
* ``build_py`` builds the shared library with ``scripts/build_native.py`` when
  ``src/pymecari/_lib/`` does not contain it yet. Set
  ``PYMECARI_SKIP_NATIVE_BUILD=1`` to skip this step.
* ``sdist`` never builds native code.
"""

from __future__ import annotations

import json
import os
import platform
import runpy
import subprocess
import sys
from importlib.metadata import distribution
from pathlib import Path
from typing import Any

from packaging.requirements import Requirement
from packaging.utils import canonicalize_name
from setuptools import setup
from setuptools.command.build_py import build_py as _build_py
from setuptools.command.sdist import sdist as _sdist
from setuptools.dist import Distribution

try:  # setuptools >= 70.1
    from setuptools.command.bdist_wheel import bdist_wheel as _bdist_wheel
except ImportError:  # pragma: no cover - older setuptools with the `wheel` package
    from wheel.bdist_wheel import bdist_wheel as _bdist_wheel  # type: ignore[no-redef]

ROOT = Path(__file__).resolve().parent
LIB_DIR = ROOT / "src" / "pymecari" / "_lib"
BUILD_SCRIPT = ROOT / "scripts" / "build_native.py"
SKIP_ENV = "PYMECARI_SKIP_NATIVE_BUILD"


def _shared_lib_name() -> str:
    if sys.platform == "win32":
        return "mecari_capi.dll"
    if sys.platform == "darwin":
        return "libmecari_capi.dylib"
    return "libmecari_capi.so"


def _skip_native_build() -> bool:
    return os.environ.get(SKIP_ENV, "").strip().lower() in {"1", "true", "yes", "on"}


def _toolchain_hint() -> str:
    compiler = "clang-cl (Visual Studio / LLVM)" if sys.platform == "win32" else "clang"
    return (
        "Building pymecari from source requires bazelisk (https://github.com/bazelbuild/bazelisk) "
        f"and {compiler} on PATH, plus the upstream sources in third_party/mecari "
        "(`git submodule update --init`). Alternatively, place a prebuilt "
        f"{_shared_lib_name()} in src/pymecari/_lib/, or set {SKIP_ENV}=1 to build a wheel "
        "without the native library."
    )


def _ensure_native_library() -> None:
    lib = LIB_DIR / _shared_lib_name()
    if lib.is_file():
        return
    if _skip_native_build():
        print(
            f"[pymecari] {SKIP_ENV} is set; building without {lib.name} "
            "(the wheel will not work until the library is provided)",
            file=sys.stderr,
        )
        return
    if not BUILD_SCRIPT.is_file():
        raise RuntimeError(
            f"{lib.relative_to(ROOT)} is missing and {BUILD_SCRIPT.relative_to(ROOT)} "
            f"was not found. {_toolchain_hint()}"
        )
    cmd = [sys.executable, str(BUILD_SCRIPT), "--out-dir", str(LIB_DIR)]
    print(f"[pymecari] building native library: {' '.join(cmd)}", file=sys.stderr)
    try:
        subprocess.run(cmd, cwd=ROOT, check=True)
    except (OSError, subprocess.CalledProcessError) as exc:
        raise RuntimeError(f"native build failed ({exc}). {_toolchain_hint()}") from exc
    if not lib.is_file():
        raise RuntimeError(
            f"{BUILD_SCRIPT.name} finished but {lib.relative_to(ROOT)} was not produced. "
            f"{_toolchain_hint()}"
        )


def _record_backend() -> None:
    """Record only public tool names and versions from the isolated PEP 517 process."""
    if os.environ.get("PYMECARI_RECORD_BACKEND") == "1":
        pending = ["setuptools", "setuptools-scm", "wheel"]
        packages: dict[str, str] = {}
        while pending:
            name = pending.pop()
            if name in packages:
                continue
            if name not in {"setuptools", "setuptools-scm", "wheel", "packaging", "vcs-versioning"}:
                raise RuntimeError("Review new isolated build dependency before recording it")
            dist = distribution(name)
            packages[name] = dist.version
            for raw in dist.requires or ():
                req = Requirement(raw)
                if req.marker is None or req.marker.evaluate({"extra": ""}):
                    pending.append(canonicalize_name(req.name))
        record = {"source_sha": os.environ["GITHUB_SHA"], "packages": packages}
        (ROOT / "backend.json").write_text(json.dumps(record) + "\n", encoding="utf-8")


class sdist(_sdist):
    def make_release_tree(self, base_dir: str, files: list[str]) -> None:
        _record_backend()
        super().make_release_tree(base_dir, files)
        # The isolated backend does not necessarily put the project root on sys.path.
        runpy.run_path(str(BUILD_SCRIPT))["prepare_sdist_upstream"](Path(base_dir))


class build_py(_build_py):  # named like the setuptools command
    def run(self) -> None:
        _record_backend()
        _ensure_native_library()
        # setuptools caches `data_files` lazily; drop a stale value computed before
        # the library existed so that package_data picks it up.
        self.__dict__.pop("data_files", None)
        super().run()


class bdist_wheel(_bdist_wheel):  # named like the setuptools command
    def finalize_options(self) -> None:
        super().finalize_options()
        self.root_is_pure = False

    def get_tag(self) -> tuple[str, str, str]:
        # The library is loaded with ctypes: any CPython 3 works, only the platform matters.
        _, _, plat = super().get_tag()
        if sys.platform == "darwin" and plat.endswith(("universal2", "universal")):
            # A universal2 CPython (e.g. the python.org / setup-python builds) would
            # tag the wheel universal2, but the bundled dylib is single-arch: tag it
            # with the architecture it was actually built for.
            arch = os.environ.get("PYMECARI_MACOS_ARCH") or platform.machine()
            plat = plat.rsplit("_", 1)[0] + "_" + arch
        return "py3", "none", plat


class BinaryDistribution(Distribution):
    def has_ext_modules(self) -> bool:
        return True


cmdclass: dict[str, Any] = {"sdist": sdist, "build_py": build_py, "bdist_wheel": bdist_wheel}

setup(distclass=BinaryDistribution, cmdclass=cmdclass)
