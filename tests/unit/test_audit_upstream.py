"""Deterministic tests for the offline source inventory."""

from __future__ import annotations

import importlib.util
import json
import subprocess
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "audit_upstream.py"
_spec = importlib.util.spec_from_file_location("audit_upstream_under_test", SCRIPT)
assert _spec is not None
assert _spec.loader is not None
audit = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(audit)

GIT = "git"
needs_git = pytest.mark.skipif(
    subprocess.run([GIT, "--version"], check=False, capture_output=True).returncode != 0,
    reason="git is required",
)


def _git(repo: Path, *args: str) -> str:
    result = subprocess.run(
        [GIT, "-C", str(repo), *args],
        check=True,
        capture_output=True,
        text=True,
    )
    return result.stdout.strip()


def _commit(repo: Path, message: str) -> str:
    _git(repo, "add", ".")
    _git(
        repo,
        "-c",
        "user.name=test",
        "-c",
        "user.email=test@example.invalid",
        "commit",
        "-m",
        message,
    )
    return _git(repo, "rev-parse", "HEAD")


@pytest.fixture
def repos(tmp_path: Path) -> tuple[Path, Path, str, str]:
    root = tmp_path / "project"
    upstream = root / "third_party" / "mecari"
    upstream.mkdir(parents=True)
    _git(upstream, "init", "-q")
    (upstream / "MODULE.bazel").write_text(
        'bazel_dep(name = "demo", version = "1.0")\n', encoding="utf-8"
    )
    (upstream / "mecari").mkdir()
    (upstream / "mecari" / "BUILD").write_text('cc_library(name = "core")\n', encoding="utf-8")
    (upstream / "mecari" / "mecari_analyze_main.cc").write_text(
        'ABSL_FLAG(bool, normalize_input, true, "normalize");\n'
        'ABSL_RETIRED_FLAG(bool, retired_input, false, "retired");\n'
        'ABSL_FLAG(bool, PREFIX##optimizer, false, "macro");\n',
        encoding="utf-8",
    )
    (upstream / "mecari" / "public.h").write_text("#pragma once\n", encoding="utf-8")
    (upstream / "mecari" / "schema.fbs").write_text("table Demo {}\n", encoding="utf-8")
    first_upstream = _commit(upstream, "initial upstream")

    (root / "native" / "include" / "pymecari").mkdir(parents=True)
    (root / "native" / "UPSTREAM_COMMIT").write_text(first_upstream + "\n", encoding="utf-8")
    (root / "native" / "include" / "pymecari" / "mecari_capi.h").write_text(
        "MECARI_CAPI_EXPORT int mecari_demo(void);\n", encoding="utf-8"
    )
    (root / "native" / "mecari_capi.def").write_text("EXPORTS\n    mecari_demo\n", encoding="utf-8")
    (root / "patches").mkdir()
    (root / "patches" / "0001-demo.patch").write_text("diff --git a/a b/a\n", encoding="utf-8")
    (root / "src" / "pymecari").mkdir(parents=True)
    (root / "src" / "pymecari" / "__init__.py").write_text(
        '__all__ = ["demo"]\ndef demo():\n    return 1\n', encoding="utf-8"
    )
    _git(root, "init", "-q")
    _git(root, "add", "native", "patches", "src")
    # Add the nested repository as a gitlink without letting ``git add .``
    # replace it with the worktree contents.
    _git(
        root, "update-index", "--add", "--cacheinfo", f"160000,{first_upstream},third_party/mecari"
    )
    _git(
        root,
        "-c",
        "user.name=test",
        "-c",
        "user.email=test@example.invalid",
        "commit",
        "-m",
        "initial project",
    )
    root_commit = _git(root, "rev-parse", "HEAD")
    return root, upstream, root_commit, first_upstream


@needs_git
def test_snapshot_is_deterministic_and_uses_relative_paths(repos) -> None:
    root, upstream, root_revision, upstream_revision = repos
    first = audit.build_inventory(
        root, repo_revision=root_revision, upstream_revision=upstream_revision
    )
    second = audit.build_inventory(
        root, repo_revision=root_revision, upstream_revision=upstream_revision
    )

    assert first == second
    assert first["scope"]["semantic_parity"] == "not_claimed"
    assert first["upstream"]["revision"] == upstream_revision
    assert "mecari/demo" not in first["upstream_inventory"]["public_headers"]
    assert "mecari/public.h" in first["upstream_inventory"]["public_headers"]
    assert first["upstream_inventory"]["cli_flags"]["mecari/mecari_analyze_main.cc"] == [
        "PREFIX##optimizer",
        "normalize_input",
        "retired_input",
    ]
    assert first["local_inventory"]["public_python_api"]["src/pymecari/__init__.py"] == ["demo"]
    dumped = json.dumps(first, ensure_ascii=False)
    assert str(root) not in dumped
    assert str(upstream) not in dumped


@needs_git
def test_compare_reports_added_removed_and_changed_entries(repos) -> None:
    root, upstream, old_root_revision, old_upstream_revision = repos
    old = audit.build_inventory(
        root, repo_revision=old_root_revision, upstream_revision=old_upstream_revision
    )

    (upstream / "mecari" / "new.h").write_text("#pragma once\n", encoding="utf-8")
    (upstream / "mecari" / "public.h").write_text("#pragma once\n// changed\n", encoding="utf-8")
    new_upstream_revision = _commit(upstream, "upstream drift")
    new = audit.build_inventory(
        root, repo_revision=old_root_revision, upstream_revision=new_upstream_revision
    )
    result = audit.compare_inventories(old, new)

    assert result["same"] is False
    assert result["change_count"] > 0
    changed_paths = {change["path"] for change in result["changes"]}
    assert "upstream.revision" in changed_paths
    assert "upstream_inventory.file_digests.mecari/public.h" in changed_paths
    assert "upstream_inventory.file_digests.mecari/new.h" in changed_paths


@needs_git
def test_invalid_revision_is_rejected(repos) -> None:
    root, _upstream, root_revision, _upstream_revision = repos
    with pytest.raises(audit.InventoryError, match=r"git .* failed"):
        audit.build_inventory(root, repo_revision=root_revision, upstream_revision="0" * 40)


def test_compare_same_json_has_zero_exit_shape(tmp_path: Path) -> None:
    inventory = {"schema_version": 1, "repo_revision": "a", "upstream": {"revision": "b"}}
    path = tmp_path / "inventory.json"
    path.write_text(json.dumps(inventory), encoding="utf-8")
    result = audit.compare_inventories(inventory, json.loads(path.read_text(encoding="utf-8")))
    assert result["same"] is True
    assert result["changes"] == []


def test_auxiliary_model_parser_does_not_match_filename_suffix() -> None:
    source = """
    ModelSpec(
        name="pron_aligner",
        filename="mecari_pron_aligner.bin",
        sha256="aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
        size=12,
        kind="pron_aligner",
    )
    ModelSpec(
        name="foreign_to_kana",
        filename="mecari_foreign_to_kana.bin",
        sha256="bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb",
        size=13,
        kind="foreign_to_kana",
    )
    """
    matches = list(audit._AUX_MODEL.finditer(source))
    assert [match.group("name") for match in matches] == ["pron_aligner", "foreign_to_kana"]
    assert [match.group("filename") for match in matches] == [
        "mecari_pron_aligner.bin",
        "mecari_foreign_to_kana.bin",
    ]


def test_snapshot_respects_raw_and_legacy_model_specs(monkeypatch: pytest.MonkeyPatch) -> None:
    sha = "a" * 64
    source = f"""
MODEL_RELEASE = "models-example"
items = [
    _spec("legacy", "{sha}", 100, "readings", False),
    _spec("raw", "{sha}", 100, "prons", True, 100, "{sha}", filename="raw.bin"),
    ModelSpec(name="aux", filename="extra.bin", sha256="{sha}", size=100,
              kind="tenji_whitespace", project="google/tenji", release="separate"),
]
raise RuntimeError("the inventory must never execute source")
"""
    monkeypatch.setattr(audit, "_source", lambda *_: source)
    snapshot = audit._models({}, Path("."), "test")[0]
    models = {m["name"]: m for m in snapshot["models"]}
    assert snapshot["release"] == "models-example"
    assert models["legacy"]["filename"] == "mecari_legacy.bin.xz"
    assert models["raw"]["filename"] == "raw.bin"
    assert models["aux"]["filename"] == "extra.bin"
    assert models["aux"]["release"] == "separate"
    assert models["aux"]["project"] == "google/tenji"


def test_snapshot_tracks_all_runtime_artifacts(monkeypatch: pytest.MonkeyPatch) -> None:
    from pymecari import models

    source = (SCRIPT.parents[1] / "src/pymecari/models.py").read_text(encoding="utf-8")
    monkeypatch.setattr(audit, "_source", lambda *_: source)
    snapshot = audit._models({}, Path("."), "test")[0]
    actual = {m["name"]: m for m in snapshot["models"]}
    expected = {**models.MODELS, **models.AUX_MODELS}
    assert set(actual) == set(expected)
    for key, spec in expected.items():
        assert actual[key]["filename"] == spec.filename
        assert actual[key]["size"] == spec.size
        assert actual[key]["sha256"] == spec.sha256
        assert actual[key].get("release", snapshot["release"]) == spec.release
