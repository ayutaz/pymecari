#!/usr/bin/env python3
"""Install a pymecari wheel into a clean venv and test it without any compiler on PATH.

Run with any Python (the one from actions/setup-python). Steps:
  1. create a fresh venv and ``pip install`` only the wheel (+ pytest for the test suite)
  2. build an environment whose PATH contains only the venv's script directory and
     assert that cc / c++ / gcc / g++ / clang / clang++ / cl / clang-cl are not resolvable
  3. smoke test (online: downloads models into --cache-dir) with the package and native
     library required to come from site-packages
  4. pytest <tests-root>/tests/integration (skips are failures) unless --no-pytest
  5. the smoke test again with PYMECARI_OFFLINE=1 (models from the cache)
  6. PYMECARI_OFFLINE=1 with an empty cache -> ModelNotFoundError

Nothing from the source tree is put on sys.path: the caller checks out only tests/
(and scripts/ci/) into a separate directory, and every command runs from a scratch cwd
or from that test checkout, which has no src/ directory.
"""

from __future__ import annotations

import argparse
import os
import platform
import shutil
import subprocess
import sys
import sysconfig
import time
import venv
from pathlib import Path

from assert_no_skips import check as assert_no_skips

COMPILERS = ("cc", "c++", "gcc", "g++", "clang", "clang++", "cl", "clang-cl")
HERE = Path(__file__).resolve().parent


def sh(
    cmd: list[str | os.PathLike[str]],
    *,
    env: dict[str, str] | None = None,
    cwd: Path | None = None,
    timeout: int | None = None,
) -> None:
    print("+ " + " ".join(map(str, cmd)), flush=True)
    subprocess.run([str(c) for c in cmd], env=env, cwd=cwd, check=True, timeout=timeout)


def venv_paths(root: Path) -> tuple[Path, Path]:
    bindir = root / ("Scripts" if os.name == "nt" else "bin")
    py = bindir / ("python.exe" if os.name == "nt" else "python")
    return bindir, py


def compiler_free_env(bindir: Path, cache_dir: Path) -> dict[str, str]:
    env = {
        k: v
        for k, v in os.environ.items()
        if k not in {"PYTHONPATH", "PYTHONHOME", "PYMECARI_NATIVE_LIB", "PYMECARI_OFFLINE"}
    }
    original = os.environ.get("PATH", "")
    present = {c: shutil.which(c, path=original) for c in COMPILERS}
    found = {k: v for k, v in present.items() if v}
    print(f"compilers on the runner PATH (removed for the test): {found}")
    env["PATH"] = str(bindir)
    for var in ("CC", "CXX", "LD"):
        env.pop(var, None)
    leaked = {c: shutil.which(c, path=env["PATH"]) for c in COMPILERS}
    leaked = {k: v for k, v in leaked.items() if v}
    if leaked:
        raise SystemExit(f"compilers still resolvable on the test PATH: {leaked}")
    env["PYMECARI_CACHE_DIR"] = str(cache_dir)
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    env["PYTHONUTF8"] = "1"
    return env


def worker_matrix(py: Path, work: Path, env: dict[str, str], *, pandas: bool = False) -> None:
    """Run the installed wheel in isolated subprocesses, using only cached models."""
    windows = sys.platform == "win32"
    mode = "pandas" if pandas else "core"
    started = time.monotonic()
    sh(
        [
            py,
            "-X",
            "faulthandler",
            HERE / "check_worker_matrix.py",
            "--jobs",
            "2",
            "--ipc-repetitions",
            "12" if windows else "1",
            "--report",
            work / f"worker-matrix-{mode}.json",
        ],
        env=dict(env, PYTHONFAULTHANDLER="1", **({"PYTHONMALLOC": "debug"} if windows else {})),
        cwd=work,
    )
    print(
        f"worker-matrix mode={mode} duration_seconds={time.monotonic() - started:.3f}",
        flush=True,
    )


def repeat_mac_thread_tests(py: Path, work: Path, env: dict[str, str], tests_root: Path) -> None:
    integ = tests_root / "tests" / "integration"
    # A previous macOS 3.13t run stopped between Tenji and the
    # concurrency suite. Repeat that boundary in fresh processes.
    if (
        sys.platform == "darwin"
        and platform.machine() == "arm64"
        and sys.version_info[:2] == (3, 13)
        and sysconfig.get_config_var("Py_GIL_DISABLED")
    ):
        # A timed-out Future still waits in ThreadPoolExecutor.__exit__.
        # Isolate the first stress case so even a stuck shutdown has a hard limit.
        module = integ / "test_thread_safety.py"
        for threads in (1, 4):
            report = work / f"pytest-isolated-batch-{threads}.xml"
            sh(
                [
                    py,
                    "-X",
                    "faulthandler",
                    "-m",
                    "pytest",
                    "-vv",
                    "-s",
                    "-p",
                    "no:cacheprovider",
                    "-o",
                    "faulthandler_timeout=60",
                    "-o",
                    "faulthandler_exit_on_timeout=true",
                    f"--junitxml={report}",
                    f"{module}::test_concurrent_batch_calls",
                ],
                timeout=120,
                env=dict(env, PYMECARI_OFFLINE="1", PYMECARI_NUM_THREADS=str(threads)),
                cwd=tests_root,
            )
            if assert_no_skips(report) != 0:
                raise SystemExit(f"unexpected skipped tests in {report.name}")
        for trial in range(1, 6):
            report = work / f"pytest-tenji-threading-{trial}.xml"
            sh(
                [
                    py,
                    "-X",
                    "faulthandler",
                    "-m",
                    "pytest",
                    "-vv",
                    "-s",
                    "-p",
                    "no:cacheprovider",
                    "-o",
                    "faulthandler_timeout=180",
                    "-o",
                    "faulthandler_exit_on_timeout=true",
                    f"--junitxml={report}",
                    str(integ / "test_tenji_conversion.py"),
                    str(integ / "test_thread_safety.py"),
                    str(integ / "test_threading.py"),
                ],
                # Also bound collection and interpreter shutdown outside pytest's timer.
                timeout=420,
                env=dict(env, PYMECARI_OFFLINE="1"),
                cwd=tests_root,
            )
            if assert_no_skips(report) != 0:
                raise SystemExit(f"unexpected skipped tests in {report.name}")


def check_columnar(py: Path, work: Path, off_env: dict[str, str], tests_root: Path) -> None:
    """Run after core-only checks on 3.12 targets with published PyArrow wheels."""
    if sysconfig.get_platform() == "win-arm64":
        print("Optional Arrow suite excluded: no PyArrow 27 CPython 3.12 win_arm64 wheel")
    else:
        sh(
            [
                py,
                "-m",
                "pip",
                "install",
                "--only-binary=:all:",
                "pyarrow==27.0.0",
                "zstandard==0.26.0",
            ]
        )
        report = work / "pytest-columnar.xml"
        sh(
            [
                py,
                "-X",
                "faulthandler",
                "-m",
                "pytest",
                f"--junitxml={report}",
                "tests/integration/test_preprocess_columnar.py",
                "tests/integration/test_preprocess_staged_inputs.py",
            ],
            env=dict(off_env, PYMECARI_TEST_REQUIRE_ARROW="1", PYTHONFAULTHANDLER="1"),
            cwd=tests_root,
        )
        if assert_no_skips(report) != 0:
            raise SystemExit(f"unexpected skipped tests in {report.name}")
        if os.environ.get("PYMECARI_TEST_WORKER_MATRIX") == "1":
            worker_matrix(py, work, off_env)
    if sysconfig.get_platform() == "win-amd64":
        # Repeat the module-loading regression with pandas present.
        sh([py, "-m", "pip", "install", "--only-binary=:all:", "pandas==3.1.2"])
        report = work / "pytest-worker-pandas.xml"
        module = "tests/integration/test_preprocess_columnar.py"
        target = module + "::test_native_columnar_workers_match_single[arrow-arrow]"
        sh(
            [
                py,
                "-X",
                "faulthandler",
                "-m",
                "pytest",
                f"--junitxml={report}",
                target,
                module + "::test_ipc_worker_counts",
            ],
            env=dict(off_env, PYTHONFAULTHANDLER="1"),
            cwd=tests_root,
        )
        if assert_no_skips(report) != 0:
            raise SystemExit(f"unexpected skipped tests in {report.name}")

        if os.environ.get("PYMECARI_TEST_WORKER_MATRIX") == "1":
            worker_matrix(py, work, off_env, pandas=True)


def parse_args() -> argparse.Namespace:
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    ap.add_argument("--wheel-dir", type=Path, required=True)
    ap.add_argument(
        "--tests-root",
        type=Path,
        required=True,
        help="directory containing tests/ (sparse checkout)",
    )
    ap.add_argument(
        "--cache-dir",
        type=Path,
        required=True,
        help="PYMECARI_CACHE_DIR for the online/offline phases",
    )
    ap.add_argument("--work-dir", type=Path, required=True)
    ap.add_argument("--no-pytest", action="store_true")
    return ap.parse_args()


def main() -> int:
    args = parse_args()

    wheels = sorted(args.wheel_dir.resolve().glob("*.whl"))
    if len(wheels) != 1:
        raise SystemExit(
            f"expected exactly one wheel in {args.wheel_dir}, found {[w.name for w in wheels]}"
        )
    wheel = wheels[0]
    work = args.work_dir.resolve()
    if work.exists():
        shutil.rmtree(work)
    scratch = work / "cwd"
    scratch.mkdir(parents=True)
    tests_root = args.tests_root.resolve()
    if (tests_root / "src" / "pymecari").exists():
        raise SystemExit(
            f"{tests_root} contains src/pymecari; the install test must not see the source tree"
        )

    venv_dir = work / "venv"
    print(f"creating venv at {venv_dir}", flush=True)
    venv.EnvBuilder(with_pip=True, clear=True).create(venv_dir)
    bindir, py = venv_paths(venv_dir)
    sh([py, "-m", "pip", "install", "--no-cache-dir", "--disable-pip-version-check", str(wheel)])
    sh(
        [
            py,
            "-m",
            "pip",
            "install",
            "--no-cache-dir",
            "--disable-pip-version-check",
            "-r",
            HERE / "requirements-test.txt",
        ]
    )
    sh([py, "-m", "pip", "list"])

    cache_dir = args.cache_dir.resolve()
    cache_dir.mkdir(parents=True, exist_ok=True)
    env = compiler_free_env(bindir, cache_dir)
    smoke = HERE / "smoke_installed.py"

    # Exercise embedded ICU data without Bazel runfiles or a system data override.
    for key in ("RUNFILES_DIR", "RUNFILES_MANIFEST_FILE", "JAVA_RUNFILES"):
        env.pop(key, None)
    env["ICU_DATA"] = str(scratch / "missing-icu-data")

    # 3. online
    sh(
        [py, "-I", "-X", "utf8", smoke, "--phase", "online", "--require-site-packages"],
        env=env,
        cwd=scratch,
    )

    # Free-threaded CPython: importing and using pymecari must not re-enable the GIL.
    check_gil = (
        "import sys, sysconfig\n"
        "if sysconfig.get_config_var('Py_GIL_DISABLED'):\n"
        "    import pymecari\n"
        "    pymecari.reading('今日は良い天気です。')\n"
        "    assert not sys._is_gil_enabled(), 'importing pymecari re-enabled the GIL'\n"
        "    print('free-threaded: GIL stays disabled')\n"
    )
    sh([py, "-I", "-X", "utf8", "-c", check_gil], env=env, cwd=scratch)

    # 4. pytest from the test checkout (no src/ there, so pymecari resolves to site-packages)
    if not args.no_pytest:
        integ = tests_root / "tests" / "integration"
        if not any(integ.glob("test_*.py")):
            raise SystemExit(f"no tests found in {integ}")
        report = work / "pytest-integration.xml"
        # Models not fetched by the smoke test (e.g. readings_pitch) are downloaded
        # by pymecari instead of being skipped (tests/conftest.py).
        test_env = dict(env, PYMECARI_TEST_ALLOW_DOWNLOAD="1")
        sh(
            # A stalled free-threaded test can consume the entire wheel job.
            # Record the running case and thread stacks before the runner kills it.
            [
                py,
                "-m",
                "pytest",
                "-v",
                "-p",
                "no:cacheprovider",
                "-o",
                "faulthandler_timeout=300",
                "-o",
                "faulthandler_exit_on_timeout=true",
                f"--junitxml={report}",
                str(integ),
            ],
            timeout=1200
            if sys.platform == "darwin" and sysconfig.get_config_var("Py_GIL_DISABLED")
            else None,
            env=test_env,
            cwd=tests_root,
        )
        if assert_no_skips(report) != 0:
            return 1

        repeat_mac_thread_tests(py, work, env, tests_root)

    # 5. offline with the populated cache
    off_env = dict(env, PYMECARI_OFFLINE="1")
    sh(
        [py, "-I", "-X", "utf8", smoke, "--phase", "offline", "--require-site-packages"],
        env=off_env,
        cwd=scratch,
    )

    # 6. offline with an empty cache
    empty = work / "empty-cache"
    empty.mkdir()
    miss_env = dict(off_env, PYMECARI_CACHE_DIR=str(empty))
    sh(
        [py, "-I", "-X", "utf8", smoke, "--phase", "missing", "--require-site-packages"],
        env=miss_env,
        cwd=scratch,
    )

    if not args.no_pytest and sys.version_info[:2] == (3, 12):
        check_columnar(py, work, off_env, tests_root)

    print("install_test: OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
