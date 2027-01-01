"""Explicit local references to trained models. The original files stay in place."""

from __future__ import annotations

import hashlib
import json
import os
import re
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from ._training import _hash
from .analyzer import Analyzer
from .models import resolve_model


class ModelRegistry:
    """One user-selected directory, independent of the default model cache."""

    def __init__(self, directory: str | Path):
        self.root = Path(directory)
        self.path = self.root / "pymecari-models.json"

    def _read(self) -> dict[str, Any]:
        if not self.path.exists():
            return {"format": "pymecari-registry-v1", "active": None, "models": {}}
        data = json.loads(self.path.read_text(encoding="utf-8"))
        if (
            not isinstance(data, dict)
            or data.get("format") != "pymecari-registry-v1"
            or not isinstance(data.get("models"), dict)
        ):
            raise ValueError("invalid model registry")
        return data

    def list(self) -> dict[str, Any]:
        return self._read()

    @contextmanager
    def _edit(self) -> Iterator[dict[str, Any]]:
        self.root.mkdir(mode=0o700, parents=True, exist_ok=True)
        lock = self.root / ".pymecari-models.lock"
        lock.mkdir()
        try:
            data = self._read()
            yield data
            with tempfile.TemporaryDirectory(dir=self.root) as directory:
                tmp = Path(directory) / self.path.name
                tmp.write_text(json.dumps(data, indent=2), encoding="utf-8")
                os.replace(tmp, self.path)
        finally:
            lock.rmdir()

    def register(self, name: str, folder: str | Path, *, description: str = "") -> None:
        """Record a candidate with a local note and a digest of its evaluation."""
        if not isinstance(description, str):
            raise TypeError("description must be a string")
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,63}", name):
            raise ValueError("invalid registry name")
        source = Path(folder).resolve(strict=True)
        raw = (source / "report.json").read_bytes()
        report = json.loads(raw.decode("utf-8"))
        if (
            report["format"] != "pymecari-training-v1"
            or resolve_model(report["model"]).bin_sha256 != report["base_sha256"]
        ):
            raise ValueError("unexpected training report or base model")
        entry = dict(
            description=description,
            report_sha256=hashlib.sha256(raw).hexdigest(),
            model=report["model"],
            path=str(source / "candidate.bin"),
            sha256=report["sha256"],
        )
        self._verify(entry)
        with self._edit() as data:
            if name in data["models"]:
                raise ValueError("name already registered")
            data["models"][name] = entry

    @staticmethod
    def _verify(entry: dict[str, Any]) -> Path:
        path = Path(entry["path"])
        if _hash(path) != entry["sha256"]:
            raise ValueError("candidate digest mismatch")
        return path

    def history(self) -> dict[str, Any]:
        """Verify registered candidates and summarize their original development scores."""
        result: dict[str, Any] = {}
        for name, entry in self._read()["models"].items():
            path = self._verify(entry).with_name("report.json")
            if "report_sha256" not in entry:
                result[name] = {"status": "untracked report"}
                continue
            raw = path.read_bytes()
            if hashlib.sha256(raw).hexdigest() != entry["report_sha256"]:
                raise ValueError(f"changed training report for {name}")
            report = json.loads(raw.decode("utf-8"))
            result[name] = dict(
                description=entry["description"],
                model=entry["model"],
                sha256=entry["sha256"],
                inputs=report.get("inputs"),
                epochs=report.get("epochs"),
                optimizer=report.get("optimizer"),
                metrics={
                    key: sum(
                        row["candidate"].get(key) is True
                        for row in report.get("scores", {}).values()
                    )
                    for key in ("pron", "boundary", "accent")
                },
                annotated={
                    key: sum(key in row["candidate"] for row in report.get("scores", {}).values())
                    for key in ("pron", "boundary", "accent")
                },
            )
        return result

    def activate(self, name: str | None) -> None:
        """Select a registered model. None restores the standard model."""
        with self._edit() as data:
            if name is not None:
                self._verify(data["models"][name])
            data["active"] = name

    def remove(self, name: str) -> None:
        """Delete an inactive reference only. Keep all files in the training folder."""
        with self._edit() as data:
            if data["active"] == name:
                raise ValueError("restore or switch before removing the active model")
            del data["models"][name]

    def analyzer(self, *, name: str | None = None, default: str = "prons_pitch") -> Analyzer:
        data = self._read()
        selected = name or data["active"]
        if selected is None:
            return Analyzer(default, offline=True)
        entry = data["models"][selected]
        return Analyzer(entry["model"], model_path=self._verify(entry), offline=True)
