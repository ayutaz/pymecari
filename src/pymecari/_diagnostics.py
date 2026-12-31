"""Non-mutating CLI diagnostics and actionable stderr messages."""

from __future__ import annotations

import argparse
import json
import platform
import sys
from importlib.util import find_spec
from typing import Any

from . import models
from .errors import PymecariError

_NATIVE = "Install the wheel for this Python and architecture and check PYMECARI_NATIVE_LIB."


def _hint(message: str, command: str) -> str:
    text = message.lower()
    for words, hint in (
        (("--config",), "Check the JSON keys and types in the analyze configuration."),
        (
            ("checkpoint", "--resume"),
            "Resume with the original input and settings or choose a new output path.",
        ),
        (("exists", "fileexistserror"), "Choose an unused output path to preserve existing files."),
        (
            ("duplicate id", "overlapping", "across splits"),
            "Use unique correction IDs and disjoint spans. Keep each sentence in one split.",
        ),
        (("native library", "abi version", "shared library"), _NATIVE),
        (
            ("model", "offline", "sha-256"),
            "Run pymecari doctor -m MODEL and verify PYMECARI_CACHE_DIR.",
        ),
        (("jsonl", "utf-8", "column"), "Check the input encoding, format and field names."),
    ):
        if any(word in text for word in words):
            return hint
    return f"Check paths and options with pymecari {command + ' ' if command else ''}--help."


def error(message: str, command: str = "", *, hint: str | None = None) -> None:
    prefix = "pymecari " + command if command else "pymecari: error"
    print(f"{prefix}: {message}\nhint: {hint or _hint(message, command)}", file=sys.stderr)


def doctor(args: argparse.Namespace) -> int:
    from . import __version__, _native  # noqa: PLC0415
    from ._cache_cli import inspect_model, model_hint  # noqa: PLC0415
    from .training_kit import is_supported_platform  # noqa: PLC0415

    checks: dict[str, Any] = {}
    result: dict[str, Any] = dict(
        pymecari=__version__,
        python=platform.python_version(),
        platform=platform.system(),
        architecture=platform.machine(),
        cache_dir=str(models.cache_dir()),
        optional={name: find_spec(name) is not None for name in ("pyarrow", "zstandard")},
        training_platform_supported=is_supported_platform(),
        models=checks,
    )
    try:
        result["native"] = dict(
            build=_native.build_info(), abi=_native.abi_version(), minor=_native.abi_minor_version()
        )
    except (PymecariError, OSError, ValueError) as exc:
        result["native"] = dict(error=str(exc), hint=_NATIVE)
    for name in args.model or ["prons_pitch"]:
        try:
            spec = models.resolve_model(name)
            item = inspect_model(spec)
            if item["state"] != "verified":
                item["hint"] = model_hint(spec, item["state"])
            checks[name] = item
        except (PymecariError, OSError, ValueError) as exc:
            checks[name] = dict(
                state="error", error=str(exc), hint="Check the model name and cache permissions."
            )
    ok = "error" not in result["native"] and all(
        item["state"] == "verified" for item in checks.values()
    )
    print(json.dumps(dict(result, ok=ok), ensure_ascii=False, indent=2))
    return int(not ok)
