#!/usr/bin/env python3
"""Build and compare a reproducible, offline source inventory.

The inventory is deliberately mechanical.  It records fixed Git trees, blob
digests, public C ABI declarations, Python ``__all__`` exports, model metadata,
patches, and a few source-level sets that are useful for reviewing an upstream
Mecari update.  It does not claim semantic parity or that every upstream
feature is exposed by pymecari.

Examples::

    python scripts/audit_upstream.py snapshot --output docs/audit/inventory.json
    python scripts/audit_upstream.py snapshot --candidate --repo-revision HEAD~1 \
        --output .cache/inventory-candidate.json
    python scripts/audit_upstream.py compare docs/audit/inventory.json \
        .cache/inventory-candidate.json

Normal operation is offline.  The ``--repo-revision`` and
``--upstream-revision`` values must already exist in the local Git objects.
"""

from __future__ import annotations

import argparse
import ast
import hashlib
import json
import re
import subprocess
import sys
from pathlib import Path
from typing import Any

SCHEMA_VERSION = 1
_MIN_TREE_FIELDS = 3
_HEX_REVISION = re.compile(r"^[0-9a-fA-F]{7,64}$")
_BUILD_CALL = re.compile(
    r"(?m)^\s*([A-Za-z_][A-Za-z0-9_]*)\s*\(\s*\n?\s*name\s*=\s*['\"]([^'\"]+)['\"]"
)
_BUILD_EXPORTS = re.compile(r"(?m)^\s*exports_files\(\s*\[([^]]*)\]", re.DOTALL)
_STRING = r"['\"]([^'\"]+)['\"]"
# Abseil accepts an unquoted C++ identifier for the flag name.  The older
# expression only matched ``ABSL_FLAG(bool, "name", ...)`` and silently
# dropped the real upstream declarations, which are overwhelmingly written as
# ``ABSL_FLAG(bool, name, ...)``.  Keep macro concatenation (used by training
# flags) as a source expression; expanding it would require preprocessing and
# would make this offline inventory compiler-dependent.
_ABSL_FLAG = re.compile(
    r"(?:ABSL_FLAG|ABSL_RETIRED_FLAG)\s*\([^,]+,\s*"
    r"(?P<name>\"[^\"]+\"|[A-Za-z_][A-Za-z0-9_]*(?:##[A-Za-z_][A-Za-z0-9_]*)?)"
)
_CLI_OPTION = re.compile(r"add_argument\(\s*" + _STRING)
_CLI_COMMAND = re.compile(r"add_parser\(\s*" + _STRING)
_MODEL_SPEC = re.compile(
    r"_spec\(\s*['\"](?P<name>[^'\"]+)['\"]\s*,\s*"
    r"['\"](?P<sha256>[0-9a-fA-F]{64})['\"]\s*,\s*(?P<size>\d+)\s*,\s*"
    r"['\"](?P<pron_type>[^'\"]+)['\"]\s*,\s*(?P<pitch>True|False)"
    r"(?:\s*,\s*(?P<bin_size>\d+)\s*,\s*['\"](?P<bin_sha256>[0-9a-fA-F]{64})['\"])?",
    re.DOTALL,
)
_AUX_MODEL = re.compile(
    # ``filename=`` itself ends in ``name=``; require an identifier boundary
    # so an auxiliary model is not accidentally paired with the next model's
    # filename.
    r"(?<![A-Za-z_])name\s*=\s*['\"](?P<name>[^'\"]+)['\"].*?"
    r"filename\s*=\s*['\"](?P<filename>[^'\"]+)['\"].*?"
    r"sha256\s*=\s*['\"](?P<sha256>[0-9a-fA-F]{64})['\"].*?"
    r"size\s*=\s*(?P<size>\d+).*?kind\s*=\s*['\"](?P<kind>[^'\"]+)['\"]",
    re.DOTALL,
)
_MODULE_DEP = re.compile(
    r"(?m)^\s*(bazel_dep|git_override|archive_override|local_path_override)\s*\("
    r"(?P<body>[^)]*)\)",
)


class InventoryError(RuntimeError):
    """Raised when a requested Git tree or source snapshot is invalid."""


def _git(repo: Path, *args: str, input_bytes: bytes | None = None) -> bytes:
    try:
        result = subprocess.run(
            ["git", "-C", str(repo), *args],
            input=input_bytes,
            capture_output=True,
            check=True,
        )
    except (OSError, subprocess.CalledProcessError) as exc:
        if isinstance(exc, subprocess.CalledProcessError):
            detail = exc.stderr.decode("utf-8", "replace").strip()
        else:
            detail = str(exc)
        raise InventoryError(f"git {' '.join(args)} failed: {detail}") from exc
    return result.stdout


def _revision(repo: Path, requested: str | None) -> str:
    value = requested or "HEAD"
    if not _HEX_REVISION.fullmatch(value) and value != "HEAD":
        # Symbolic refs are useful for a local snapshot, but resolve them to a
        # full immutable SHA in the output so two runs have a stable identity.
        pass
    out = _git(repo, "rev-parse", "--verify", f"{value}^{{commit}}").decode().strip()
    if not re.fullmatch(r"[0-9a-f]{40}", out):
        raise InventoryError(f"Git revision did not resolve to a commit: {value!r}")
    return out


def _tree(repo: Path, revision: str) -> dict[str, str]:
    raw = _git(repo, "ls-tree", "-r", "--full-tree", revision).decode("utf-8")
    result: dict[str, str] = {}
    for line in raw.splitlines():
        meta, separator, path = line.partition("\t")
        fields = meta.split()
        if separator and len(fields) >= _MIN_TREE_FIELDS and fields[1] == "blob":
            result[path] = fields[2]
    return dict(sorted(result.items()))


def _show(repo: Path, revision: str, path: str) -> bytes | None:
    try:
        return _git(repo, "show", f"{revision}:{path}")
    except InventoryError:
        return None


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _digest_map(tree: dict[str, str], paths: set[str] | None = None) -> dict[str, dict[str, str]]:
    selected = tree if paths is None else {p: tree[p] for p in paths if p in tree}
    return {path: {"git_blob": blob} for path, blob in sorted(selected.items())}


def _source(tree: dict[str, str], repo: Path, revision: str, path: str) -> str:
    data = _show(repo, revision, path)
    if data is None:
        return ""
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        return data.decode("utf-8", "replace")


def _path_set(tree: dict[str, str], predicate) -> list[str]:
    return sorted(path for path in tree if predicate(path))


def _build_targets(tree: dict[str, str], repo: Path, revision: str) -> dict[str, list[str]]:
    result: dict[str, set[str]] = {}
    build_paths = _path_set(
        tree, lambda p: p == "BUILD" or p.endswith("/BUILD") or p.endswith("/BUILD.bazel")
    )
    for path in build_paths:
        text = _source(tree, repo, revision, path)
        names = {f"{kind}:{name}" for kind, name in _BUILD_CALL.findall(text)}
        for block in _BUILD_EXPORTS.findall(text):
            names.update(f"exports_file:{name}" for name in re.findall(_STRING, block))
        result[path] = names
    return {path: sorted(names) for path, names in sorted(result.items())}


def _absl_flags(text: str) -> list[str]:
    """Extract flag names without requiring a C++ preprocessor.

    Quoted names are normalized to their contents.  Bare identifiers and
    macro-concatenated expressions are retained as written so the inventory
    remains an accurate source audit rather than pretending to know a macro's
    expansion.
    """

    names: set[str] = set()
    for match in _ABSL_FLAG.finditer(text):
        name = match.group("name")
        if name.startswith('"') and name.endswith('"'):
            name = name[1:-1]
        names.add(name)
    return sorted(names)


def _upstream_inventory(repo: Path, revision: str) -> dict[str, Any]:
    tree = _tree(repo, revision)
    build = _build_targets(tree, repo, revision)
    cli: dict[str, list[str]] = {}
    for path in _path_set(tree, lambda p: p.endswith((".cc", ".h"))):
        flags = _absl_flags(_source(tree, repo, revision, path))
        if flags:
            cli[path] = flags
    module_paths = _path_set(tree, lambda p: p == "MODULE.bazel" or p.endswith("/MODULE.bazel"))
    module_declarations: dict[str, list[str]] = {}
    for path in module_paths:
        text = _source(tree, repo, revision, path)
        declarations = []
        for kind, body in _MODULE_DEP.findall(text):
            compact = re.sub(r"\s+", " ", body).strip()
            declarations.append(f"{kind}({compact})")
        module_declarations[path] = sorted(declarations)
    schema = _path_set(tree, lambda p: p.endswith((".fbs", ".proto")))
    wasm = _path_set(
        tree,
        lambda p: (
            any(token in p.lower() for token in ("wasm", "emscripten"))
            or p.lower().endswith(".wasm")
        ),
    )
    public_headers = _path_set(tree, lambda p: p.endswith(".h"))
    selected = set(module_paths) | set(schema) | set(wasm) | set(public_headers)
    selected.update(path for path in tree if path.endswith("BUILD") or path.endswith("BUILD.bazel"))
    selected.update(cli)
    return {
        "revision": revision,
        "file_count": len(tree),
        "file_digests": _digest_map(tree),
        "build_targets": build,
        "public_headers": public_headers,
        "cli_flags": cli,
        "wasm_paths": wasm,
        "model_schema": {"paths": schema, "file_digests": _digest_map(tree, set(schema))},
        "dependency_modules": {
            "paths": module_paths,
            "file_digests": _digest_map(tree, set(module_paths)),
            "declarations": module_declarations,
        },
        "selected_file_digests": _digest_map(tree, selected),
    }


def _literal(node: ast.AST | None) -> Any:
    try:
        return ast.literal_eval(node) if node is not None else None
    except (ValueError, TypeError, SyntaxError):
        return None


def _python_api(tree: dict[str, str], repo: Path, revision: str) -> dict[str, list[str]]:
    result: dict[str, list[str]] = {}
    for path in _path_set(tree, lambda p: p.startswith("src/pymecari/") and p.endswith(".py")):
        text = _source(tree, repo, revision, path)
        try:
            module = ast.parse(text, filename=path)
        except SyntaxError:
            continue
        exports: list[str] | None = None
        for node in module.body:
            if isinstance(node, (ast.Assign, ast.AnnAssign)):
                targets = node.targets if isinstance(node, ast.Assign) else [node.target]
                if any(
                    isinstance(target, ast.Name) and target.id == "__all__" for target in targets
                ):
                    literal = _literal(node.value)
                    if isinstance(literal, (list, tuple)) and all(
                        isinstance(x, str) for x in literal
                    ):
                        exports = sorted(literal)
        if exports is None:
            exports = sorted(
                node.name
                for node in module.body
                if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))
                and not node.name.startswith("_")
            )
        result[path] = exports
    return result


def _local_cli_flags(tree: dict[str, str], repo: Path, revision: str) -> dict[str, list[str]]:
    result: dict[str, list[str]] = {}
    for path in _path_set(tree, lambda p: p.startswith("src/pymecari/") and p.endswith(".py")):
        text = _source(tree, repo, revision, path)
        flags = sorted(set(_CLI_OPTION.findall(text)))
        commands = sorted(set(_CLI_COMMAND.findall(text)))
        if flags or commands:
            result[path] = [f"flag:{x}" for x in flags] + [f"command:{x}" for x in commands]
    return result


def _models(tree: dict[str, str], repo: Path, revision: str) -> list[dict[str, Any]]:
    path = "src/pymecari/models.py"
    text = _source(tree, repo, revision, path)
    release = ""
    overrides: dict[str, dict[str, str]] = {}
    try:
        module = ast.parse(text, filename=path)
        # Read literal artifact overrides without executing the revision being audited.
        # Old _spec calls have no filename and use the legacy .bin.xz default.
        for call in ast.walk(module):
            if not isinstance(call, ast.Call) or not isinstance(call.func, ast.Name):
                continue
            if call.func.id not in ("_spec", "ModelSpec"):
                continue
            keywords = {kw.arg: _literal(kw.value) for kw in call.keywords}
            name = _literal(call.args[0]) if call.args else keywords.get("name")
            if isinstance(name, str):
                overrides[name] = {
                    key: keywords[key]
                    for key in ("filename", "project", "release")
                    if isinstance(keywords.get(key), str) and keywords[key]
                }
        for node in module.body:
            if isinstance(node, (ast.Assign, ast.AnnAssign)) and any(
                isinstance(target, ast.Name) and target.id == "MODEL_RELEASE"
                for target in (node.targets if isinstance(node, ast.Assign) else [node.target])
            ):
                value = _literal(node.value)
                if isinstance(value, str):
                    release = value
    except SyntaxError:
        pass
    models: list[dict[str, Any]] = []
    for match in _MODEL_SPEC.finditer(text):
        item: dict[str, Any] = {
            "name": match.group("name"),
            "filename": f"mecari_{match.group('name')}.bin.xz",
            "sha256": match.group("sha256").lower(),
            "size": int(match.group("size")),
            "pron_type": match.group("pron_type"),
            "has_pitch_accent": match.group("pitch") == "True",
        }
        if match.group("bin_size"):
            item["bin_size"] = int(match.group("bin_size"))
            item["bin_sha256"] = match.group("bin_sha256").lower()
        models.append(item)
    for match in _AUX_MODEL.finditer(text):
        models.append(
            {
                "name": match.group("name"),
                "filename": match.group("filename"),
                "sha256": match.group("sha256").lower(),
                "size": int(match.group("size")),
                "kind": match.group("kind"),
            }
        )
    for model in models:
        model.update(overrides.get(model["name"], {}))
    # Keep the inventory stable even if a source file changes declaration order.
    return [{"release": release, "models": sorted(models, key=lambda x: str(x["name"]))}]


def _local_inventory(repo: Path, revision: str) -> dict[str, Any]:
    tree = _tree(repo, revision)
    header_paths = {p for p in tree if p == "native/include/pymecari/mecari_capi.h"}
    header = _source(tree, repo, revision, "native/include/pymecari/mecari_capi.h")
    abi_functions = sorted(
        set(re.findall(r"MECARI_CAPI_EXPORT\s+[^;()]+\s+(mecari_[A-Za-z0-9_]+)\s*\(", header))
    )
    export_files = {
        path: _source(tree, repo, revision, path)
        for path in (
            "native/mecari_capi.def",
            "native/exported_symbols_macos.txt",
            "native/mecari_capi.lds",
        )
        if path in tree
    }
    exports = {
        "header_functions": abi_functions,
        "definition_symbols": sorted(
            set(
                re.findall(
                    r"(?m)^\s+(mecari_[A-Za-z0-9_]+)\s*$",
                    export_files.get("native/mecari_capi.def", ""),
                )
            )
        ),
        "macos_symbols": sorted(
            set(
                re.findall(
                    r"(?m)^\s*(_mecari_[A-Za-z0-9_*]+)\s*$",
                    export_files.get("native/exported_symbols_macos.txt", ""),
                )
            )
        ),
        "linux_patterns": sorted(
            set(
                re.findall(
                    r"(?m)^\s+(mecari_[A-Za-z0-9_*]+);",
                    export_files.get("native/mecari_capi.lds", ""),
                )
            )
        ),
    }
    patches = {p: tree[p] for p in tree if p.startswith("patches/") and p.endswith(".patch")}
    selected = header_paths | set(export_files) | set(patches)
    return {
        "revision": revision,
        "file_count": len(tree),
        "file_digests": _digest_map(tree),
        "c_abi": {"header": "native/include/pymecari/mecari_capi.h", "exports": exports},
        "public_python_api": _python_api(tree, repo, revision),
        "cli_flags": _local_cli_flags(tree, repo, revision),
        "model_manifest": _models(tree, repo, revision),
        "patch_digests": _digest_map(tree, set(patches)),
        "selected_file_digests": _digest_map(tree, selected),
    }


def _read_upstream_revision(repo: Path) -> str:
    path = repo / "native" / "UPSTREAM_COMMIT"
    try:
        value = path.read_text(encoding="utf-8").strip()
    except OSError as exc:
        raise InventoryError(f"cannot read native/UPSTREAM_COMMIT: {exc}") from exc
    if not _HEX_REVISION.fullmatch(value):
        raise InventoryError("native/UPSTREAM_COMMIT is not a hexadecimal Git revision")
    return value


def build_inventory(
    repo: str | Path = ".",
    *,
    repo_revision: str | None = None,
    upstream_revision: str | None = None,
    label: str = "current",
) -> dict[str, Any]:
    """Return an inventory using only locally available Git objects."""

    root = Path(repo).resolve()
    local_revision = _revision(root, repo_revision)
    upstream_root = root / "third_party" / "mecari"
    if not upstream_root.is_dir():
        raise InventoryError("third_party/mecari is not an initialized Git worktree")
    requested_upstream = upstream_revision or _read_upstream_revision(root)
    fixed_upstream = _revision(upstream_root, requested_upstream)
    gitlink_line = (
        _git(root, "ls-tree", local_revision, "third_party/mecari").decode("utf-8").strip()
    )
    gitlink = gitlink_line.split()[2] if gitlink_line else ""
    return {
        "schema_version": SCHEMA_VERSION,
        "label": "candidate" if label == "candidate" else label,
        "repo_revision": local_revision,
        "upstream": {
            "path": "third_party/mecari",
            "gitlink": gitlink,
            "revision": fixed_upstream,
        },
        "scope": {
            "semantic_parity": "not_claimed",
            "network": "disabled",
            "source": "fixed local Git trees",
        },
        "upstream_inventory": _upstream_inventory(upstream_root, fixed_upstream),
        "local_inventory": _local_inventory(root, local_revision),
    }


def _json_dump(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n"


def write_json(path: str | Path, value: Any) -> None:
    destination = Path(path)
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(_json_dump(value), encoding="utf-8", newline="\n")


def _diff(old: Any, new: Any, path: str = "") -> list[dict[str, Any]]:  # noqa: PLR0911
    if isinstance(old, dict) and isinstance(new, dict):
        # File digest records are a leaf in the mechanical inventory.  Report
        # the path of the file, rather than an implementation detail such as
        # ``.git_blob``, so a reviewer can act on the drift directly.
        if set(old) == {"git_blob"} and set(new) == {"git_blob"}:
            if old != new:
                return [{"kind": "changed", "path": path, "old": old, "new": new}]
            return []
        changes: list[dict[str, Any]] = []
        for key in sorted(set(old) | set(new)):
            child = f"{path}.{key}" if path else str(key)
            if key not in old:
                changes.append({"kind": "added", "path": child, "new": new[key]})
            elif key not in new:
                changes.append({"kind": "removed", "path": child, "old": old[key]})
            else:
                changes.extend(_diff(old[key], new[key], child))
        return changes
    if isinstance(old, list) and isinstance(new, list):
        if old != new:
            return [{"kind": "changed", "path": path, "old": old, "new": new}]
        return []
    if old != new:
        return [{"kind": "changed", "path": path, "old": old, "new": new}]
    return []


def compare_inventories(old: dict[str, Any], new: dict[str, Any]) -> dict[str, Any]:
    """Return a deterministic mechanical diff; semantic parity is not inferred."""

    changes = _diff(old, new)
    return {
        "schema_version": SCHEMA_VERSION,
        "same": not changes,
        "old_revision": old.get("repo_revision"),
        "new_revision": new.get("repo_revision"),
        "old_upstream_revision": old.get("upstream", {}).get("revision"),
        "new_upstream_revision": new.get("upstream", {}).get("revision"),
        "semantic_parity": "not_claimed",
        "change_count": len(changes),
        "changes": changes,
    }


def _snapshot_command(args: argparse.Namespace) -> int:
    inventory = build_inventory(
        args.repo,
        repo_revision=args.repo_revision,
        upstream_revision=args.upstream_revision,
        label="candidate" if args.candidate else args.label,
    )
    write_json(args.output, inventory)
    print(
        _json_dump(
            {
                "command": "snapshot",
                "output": str(Path(args.output)),
                "repo_revision": inventory["repo_revision"],
                "upstream_revision": inventory["upstream"]["revision"],
            }
        ),
        end="",
    )
    return 0


def _compare_command(args: argparse.Namespace) -> int:
    old_path = Path(args.base or args.old)
    new_path = Path(args.candidate or args.new)
    try:
        old = json.loads(old_path.read_text(encoding="utf-8"))
        new = json.loads(new_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise InventoryError(f"cannot read inventory JSON: {exc}") from exc
    result = compare_inventories(old, new)
    if args.output:
        write_json(args.output, result)
    else:
        print(_json_dump(result), end="")
    return 0 if result["same"] else 1


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    snapshot = sub.add_parser("snapshot", help="write a fixed-tree inventory")
    snapshot.add_argument("--repo", type=Path, default=Path("."))
    snapshot.add_argument("--repo-revision", default=None)
    snapshot.add_argument("--upstream-revision", default=None)
    snapshot.add_argument("--label", default="current")
    snapshot.add_argument("--candidate", action="store_true", help="label this snapshot candidate")
    snapshot.add_argument("--output", type=Path, required=True)
    snapshot.set_defaults(func=_snapshot_command)
    compare = sub.add_parser("compare", help="compare two inventory JSON files")
    compare.add_argument("old", nargs="?", help="baseline inventory JSON")
    compare.add_argument("new", nargs="?", help="candidate inventory JSON")
    compare.add_argument("--base", help="baseline inventory JSON (alternative to positional old)")
    compare.add_argument(
        "--candidate", help="candidate inventory JSON (alternative to positional new)"
    )
    compare.add_argument("--output", type=Path, default=None)
    compare.set_defaults(func=_compare_command)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.command == "compare" and not ((args.base or args.old) and (args.candidate or args.new)):
        raise InventoryError("compare needs a baseline and a candidate inventory")
    try:
        return int(args.func(args))
    except InventoryError as exc:
        print(f"audit_upstream: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
