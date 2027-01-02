"""Regression checks for actual GitHub event filters, plans and wheel selection."""

# ruff: noqa: PT009 - use the standard library test runner on GitHub hosts
import json
import os
import re
import shutil
import subprocess
import tempfile
import unittest
from fnmatch import fnmatchcase
from pathlib import Path

import scope


def workflow(name):
    path = Path(f".github/workflows/{name}.yml")
    return scope.workflow(path.read_bytes())


def matches(filters, path):
    selected = False
    for glob in filters:
        if fnmatchcase(path, glob.removeprefix("!")):
            selected = not glob.startswith("!")
    return selected


class Routing(unittest.TestCase):
    def test_develop_push_and_tag(self):
        for name in ("ci", "build-wheels", "docs", "compatibility", "workflow-checks"):
            push = workflow(name)["on"]["push"]
            self.assertEqual(push["branches"], ["main"])
            self.assertNotIn("tags", push)
        release = workflow("release")
        self.assertEqual(release["on"]["push"]["tags"], ["v*"])
        wheels = release["jobs"]["wheels"]
        self.assertEqual(wheels["uses"], "./.github/workflows/build-wheels.yml")
        self.assertEqual(set(wheels["with"]), {"caller", "read-only-cache"})

    def test_paths(self):
        wheel = workflow("build-wheels")["on"]["push"]["paths"]
        ci = workflow("ci")["on"]
        docs = workflow("docs")["on"]
        for event in ("push", "pull_request"):
            ignore = ci[event]["paths-ignore"]
            for path in docs[event]["paths"]:
                if path != "src/pymecari/**":
                    self.assertTrue(matches(ignore, path), path)
                    self.assertFalse(matches(wheel, path), path)
            for path in [
                "native/core.cc",
                "patches/a.patch",
                "src/pymecari/a.py",
                "setup.py",
                "pyproject.toml",
                "scripts/build_native.py",
                ".github/actions/build-native/action.yml",
                ".github/workflows/wheel-platform.yml",
                "third_party/mecari",
            ]:
                self.assertFalse(matches(ignore, path), path)
                self.assertTrue(matches(wheel, path), path)
                self.assertEqual(scope.plan([path], main=True), (scope.FULL, scope.ALL))
        for path in ["docs/photo.webp", "README.md", "mkdocs.yml", "scripts/mkdocs_hooks.py"]:
            self.assertEqual(scope.plan([path]), (set(), set()))
        self.assertEqual(
            scope.plan(["docs/photo.webp", "native/core.cc"]), (scope.FULL, scope.LINUX)
        )

    def test_ignore_rules_do_not_expand_build_scope(self):
        for main in (False, True):
            self.assertEqual(scope.plan([".gitignore"], main=main), (set(), set()))
            for path in ("native/core.cc", "tests/unit/test_cli.py", "src/pymecari/analyzer.py"):
                self.assertEqual(
                    scope.plan([".gitignore", path], main=main), scope.plan([path], main=main)
                )

    def test_light_changes(self):
        paths = [
            "tests/unit/test_cli.py",
            "scripts/ci/check_load_reports.py",
            "benchmarks/phase12_load.py",
            "scripts/ci/probe_training_platform.py",
            "scripts/ci/requirements-lint.txt",
        ]
        for path in paths:
            self.assertEqual(scope.plan([path]), ({"unit"}, set()))
        for path in [*paths, "examples/colab/example.ipynb", "examples/spaces/requirements.txt"]:
            self.assertFalse(matches(workflow("build-wheels")["on"]["push"]["paths"], path))
        self.assertEqual(scope.plan(["examples/batch.py"]), ({"unit", "native", "examples"}, set()))
        self.assertEqual(
            scope.plan(["tests/integration/test_a.py"]), ({"native", "integration"}, set())
        )
        self.assertEqual(
            scope.plan(["examples/batch.py", "tests/integration/test_a.py"]),
            ({"unit", "native", "examples", "integration"}, set()),
        )

    def test_package_and_os(self):
        self.assertEqual(
            scope.plan(["src/pymecari/cli.py"]),
            ({"unit", "platform", "native", "integration", "examples"}, set()),
        )
        for path in ["src/pymecari/training_kit.py", "benchmarks/bench_nthbit.py", "unknown"]:
            self.assertEqual(scope.plan([path]), (scope.FULL, scope.LINUX))
        self.assertEqual(scope.plan(["native/exported_symbols_macos.txt"])[1], {"macos"})
        self.assertEqual(
            scope.plan(["patches/0009-windows-filesystem.patch"])[1], {"linux", "windows"}
        )
        self.assertEqual(scope.plan(["native/BUILD"], full_ci=True)[1], scope.ALL)
        unit = "tests/unit/test_load_reports.py"
        self.assertEqual(scope.unit_targets([unit]), unit)
        self.assertEqual(scope.unit_targets([unit, "tests/unit/conftest.py"]), "tests/unit")
        self.assertEqual(scope.unit_targets(["tests/unit/test_removed.py"]), "tests/unit")

    def test_manual(self):
        for selected in [
            {"instrumented"},
            {"training-platforms"},
            {"instrumented", "training-platforms"},
        ]:
            self.assertEqual(scope.plan([], manual=True, extras=selected), (selected, set()))
        self.assertEqual(scope.plan([], manual=True), (scope.FULL, set()))
        compat = workflow("compatibility")["jobs"]
        self.assertIn("!inputs.tenji-reference", compat["compare"]["if"])
        self.assertIn("&& inputs.tenji-reference", compat["tenji-reference"]["if"])

    def test_labels(self):
        cfg = workflow("build-wheels")
        self.assertEqual(cfg["on"]["pull_request"]["types"], ["labeled"])
        self.assertIn("github.run_id", cfg["concurrency"]["group"])
        for job in ["select", "build-wheels-ok"]:
            self.assertIn("github.event.label.name == 'full-ci'", cfg["jobs"][job]["if"])

    def test_matrix(self):
        # Execute the real selector, substituting neutral values for hosted runner settings.
        step = workflow("build-wheels")["jobs"]["select"]["steps"][-1]
        matrix = re.sub(r"\$\{\{.*?\}\}", '"setting"', step["env"]["MATRIX"])
        self.assertEqual(len(json.loads(matrix)), 6)
        for group, count in [
            ("", 6),
            ("linux", 2),
            ("macos", 2),
            ("windows", 2),
            ("linux windows", 4),
            ("linux macos windows", 6),
            ("invalid", 0),
        ]:
            with tempfile.TemporaryDirectory() as tmp:
                out = Path(tmp) / "output"
                env = dict(
                    os.environ,
                    MATRIX=matrix,
                    FAMILIES=group,
                    WHEELS="",
                    SKIP_INSTALL_TESTS="false",
                    GITHUB_OUTPUT=str(out),
                )
                bash = (
                    "bash"
                    if os.name != "nt"
                    else str(Path(shutil.which("git")).parents[1] / "bin/bash.exe")
                )
                result = subprocess.run(
                    [bash, "-eo", "pipefail", "-c", step["run"]],
                    env=env,
                    capture_output=True,
                    check=False,
                )
                self.assertEqual(result.returncode == 0, bool(count), result.stderr)
                if count:
                    selected = json.loads(out.read_text().strip().removeprefix("include="))
                    self.assertEqual(len(selected), count)
                    self.assertEqual(
                        {r["family"] for r in selected}, set(group.split()) or scope.ALL
                    )
