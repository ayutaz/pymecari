"""Offline model cache inspection, selective removal and verified transfer."""

from __future__ import annotations

import argparse
import json
import os
import shutil
import tempfile
from pathlib import Path
from typing import Any

from . import models
from .errors import PymecariError


def register(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("action", choices=("inspect", "export", "import", "remove"))
    parser.add_argument("names", nargs="*", help="model names, required for remove")
    parser.add_argument("--directory", type=Path, help="offline model cache directory")
    parser.add_argument("--apply", action="store_true", help="confirm removal of named model files")
    parser.set_defaults(func=_run)


def _copy(source: Path, dest: Path, spec: models.ModelSpec) -> None:
    models.verify_model(source, spec.sha256, size=spec.size)
    dest.parent.mkdir(parents=True, exist_ok=True)
    with models._file_lock(dest.with_name(dest.name + ".lock"), models.LOCK_TIMEOUT):
        if dest.exists():
            models.verify_model(dest, spec.sha256, size=spec.size)
            return
        with tempfile.TemporaryDirectory(dir=dest.parent) as tmp:
            staged = Path(tmp) / spec.filename
            shutil.copyfile(source, staged)
            models.verify_model(staged, spec.sha256, size=spec.size)
            os.link(staged, dest)


def _run(args: argparse.Namespace) -> int:  # noqa: PLR0912
    if (args.action == "remove" and not args.names) or (
        args.action in {"export", "import"} and not args.directory
    ):
        raise PymecariError("specify model names for removal or --directory for transfer")
    if args.apply and args.action != "remove":
        raise PymecariError("--apply is only for remove")
    report: dict[str, Any] = {}
    failed = False
    try:
        specs = [
            models.resolve_model(name)
            for name in (args.names or [*models.MODELS, *models.AUX_MODELS])
        ]
        for spec in specs:
            local = models.model_path(spec)
            if args.action in ("export", "import"):
                remote = args.directory / local.relative_to(models.cache_dir())
                if args.action == "export":
                    _copy(local, remote, spec)
                else:
                    _copy(remote, local, spec)
            paths = set([local, models.bin_path(spec)])
            present = [p for p in paths if p.is_file()]
            size = sum(p.stat().st_size for p in present)
            state = "missing" if not present else "verified"
            for path in present:
                if args.action == "remove":
                    state = "would remove"
                    if args.apply:
                        with models._file_lock(
                            path.with_name(path.name + ".lock"), models.LOCK_TIMEOUT
                        ):
                            path.unlink()
                            models._remove_marker(path)
                        state = "removed"
                else:
                    try:
                        if path == local:
                            models.verify_model(path, spec.sha256, size=spec.size)
                        elif not models._is_valid_bin_cached(path, spec):
                            raise PymecariError("invalid binary")
                    except PymecariError:
                        state = "invalid"
                        failed = True
            report[spec.name] = {"bytes": size, "state": state}
    except (OSError, ValueError) as exc:
        raise PymecariError(str(exc)) from exc
    print(json.dumps(report, indent=2))
    return int(failed)
