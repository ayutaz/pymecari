"""Select CI work from the union of both sides of every change."""

import json
import os
import re
import shutil
import subprocess
from pathlib import Path

LINUX = {"linux"}
ALL = {"linux", "macos", "windows"}
FULL = {"unit", "platform", "native", "gtest", "integration", "examples", "training"}
LIGHT = {"unit"}
TOOLS = {
    "scripts/ci/check_load_reports.py",
    "scripts/ci/probe_training_platform.py",
    "scripts/ci/requirements-lint.txt",
    "scripts/ci/requirements-unit.txt",
}
DEMO = {"scripts/ci/check_notebook.py", "scripts/ci/check_dataset_cache.py"}
OS_ONLY = {
    "native/exported_symbols_macos.txt": "macos",
    "scripts/verify_windows_native_v050.ps1": "windows",
}


def classify(path):  # noqa: PLR0911 - each branch describes one input family
    if path == ".github/workflows/compatibility.yml":
        return set(), set()  # Triggered separately for both architectures.
    if path == ".github/workflows/ci.yml":
        return LIGHT, set()
    if path in OS_ONLY:
        return LIGHT, {OS_ONLY[path]}
    if path.startswith("patches/") and "-windows-" in path:
        # Patches also apply during Linux staging.
        return FULL, {"linux", "windows"}
    if path in {"benchmarks/bench_nthbit.py", "tests/conftest.py"}:
        return FULL, LINUX
    if path.startswith(("tests/unit/", "benchmarks/")) or path in TOOLS:
        return LIGHT, set()
    if path.startswith("examples/") or path in DEMO:
        return {"unit", "native", "examples"}, set()
    if path.startswith("tests/integration/"):
        return {"native", "integration"}, set()
    if path.startswith("tests/compatibility/") or path in {
        "scripts/compare_with_cli.py",
        "scripts/compare_markup_with_cli.py",
    }:
        return LIGHT, set()
    if path.startswith("src/pymecari/") and path.endswith((".py", ".pyi")) and "train" not in path:
        return {"unit", "platform", "native", "integration", "examples"}, set()
    # Unknown inputs, packaging, model data, training and native sources.
    return FULL, LINUX


def plan(paths, *, main=False, full_ci=False, manual=False, extras=()):
    jobs, families = set(), set()
    if manual:
        if extras:
            return set(extras), set()
        return FULL, set()  # Manual wheel builds have their own entry point.
    for path in paths:
        if (
            path.endswith(".md")
            or path.startswith(("docs/", ".github/ci/"))
            or path
            in {
                ".gitignore",
                "mkdocs.yml",
                "scripts/mkdocs_hooks.py",
                "scripts/ci/requirements-docs.txt",
                ".github/workflows/docs.yml",
                ".github/workflows/workflow-checks.yml",
                ".github/workflows/benchmark.yml",
            }
        ):
            continue
        selected, platforms = classify(path)
        jobs.update(selected)
        families.update(platforms)
        if main and (platforms or path.startswith("src/")):
            jobs.update(FULL)
            families.update(ALL)
    if full_ci:
        families.update(ALL)
    return jobs, families


def git(*args):
    return subprocess.check_output(["git", *args])


def workflow(data):
    # Ruby/Psych is available on the Ubuntu selector. No pip install for a path check.
    if not shutil.which("ruby"):
        import yaml  # noqa: PLC0415 - optional local fallback

        return yaml.load(data, Loader=yaml.BaseLoader)
    return json.loads(
        subprocess.check_output(
            [
                "ruby",
                "-ryaml",
                "-rjson",
                "-e",
                "d = YAML.safe_load(STDIN.read, aliases: true); "
                'd["on"] ||= d.delete(true); puts JSON.generate(d)',
            ],
            input=data,
        )
    )


def recipe(ref, path):
    jobs = workflow(git("show", f"{ref}:{path}"))["jobs"]
    if path.endswith("build-wheels.yml"):
        return jobs["select"]["steps"][-1]["env"]["MATRIX"], jobs["build"]["uses"]
    return {
        name: [(step.get("uses"), step.get("run")) for step in job.get("steps", [])]
        for name, job in jobs.items()
        if name not in {"scope", "ci-ok", "wheels", "lint-unit"}
    }


def changed(event, sha):
    if "pull_request" in event:
        pr = event["pull_request"]
        base, sha = pr["base"]["sha"], pr["head"]["sha"]
        base = git("merge-base", base, sha).decode().strip()
    else:
        base = event["before"]
    if base == "0" * 40:
        return [], True
    data = git("diff", "--no-renames", "--name-only", "-z", base, sha, "--")
    paths = [os.fsdecode(p) for p in data.split(b"\0") if p]
    # Controller-only changes get their own syntax, matrix and routing tests.
    # Also exercise builds when a job changes the actual build commands.
    for path in (".github/workflows/ci.yml", ".github/workflows/build-wheels.yml"):
        if path not in paths:
            continue
        if recipe(base, path) != recipe(sha, path):
            return paths, True
        if path.endswith("build-wheels.yml"):
            paths.remove(path)
    return paths, False


def unit_targets(paths):
    # Limit pytest only when every input is an existing standalone test module.
    # Shared fixtures, removals, unusual names and mixed changes run the whole suite.
    if paths and all(
        re.fullmatch(r"tests/unit/test_[A-Za-z0-9_]+[.]py", path) and Path(path).is_file()
        for path in paths
    ):
        return " ".join(paths)
    return "tests/unit"


def main():
    event = json.loads(Path(os.environ["GITHUB_EVENT_PATH"]).read_text(encoding="utf8"))
    manual = os.environ["GITHUB_EVENT_NAME"] == "workflow_dispatch"
    pr = event.get("pull_request", {})
    target = pr.get("base", {}).get("ref", os.environ["GITHUB_REF_NAME"])
    paths, build_changed = ([], False) if manual else changed(event, os.environ["GITHUB_SHA"])
    extras = [
        job
        for key, job in [
            ("native-review", "instrumented"),
            ("training-platforms", "training-platforms"),
        ]
        if event.get("inputs", {}).get(key) == "true"
    ]
    jobs, families = plan(
        paths,
        main=target == "main",
        full_ci=any(label["name"] == "full-ci" for label in pr.get("labels", [])),
        manual=manual,
        extras=extras,
    )
    if build_changed:
        jobs, families = FULL, ALL if target == "main" else LINUX
    print("Checks:", sorted(jobs), "Wheel families:", sorted(families))
    with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf8") as output:
        print("unit_targets=" + unit_targets(paths), file=output)
        print("jobs=" + json.dumps(sorted(jobs)), file=output)
        print("families=" + " ".join(sorted(families)), file=output)


if __name__ == "__main__":
    main()
