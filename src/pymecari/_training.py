"""Offline, opt-in prons_pitch adaptation with a separately installed tool kit."""

from __future__ import annotations

import argparse
import contextlib
import hashlib
import json
import os
import platform
import re
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from . import models
from ._context import _unique_object
from ._markup import UserDictionary
from .analyzer import Analyzer

_UPSTREAM = "651b2de4fb15f51c9ceccc2aceebbc10442ab7a1"
_TOOLS = ("mecari_train_main", "quantize_model_main")
_MODEL = "prons_pitch"
_MAX_EPOCHS = 100


def _hash(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


@dataclass(frozen=True)
class Sample:
    key: str
    text: str
    start: int
    end: int
    surface: str
    pron: str

    def markup(self) -> str:
        return f"{self.text[: self.start]}[{self.surface}]{{{self.pron}}}{self.text[self.end :]}"


def _sample(row: dict[str, Any]) -> Sample:
    if not isinstance(row, dict) or row.get("approved") is not True:
        raise ValueError("expected approved=true")
    for name in ("id", "text", "surface", "pron", "reason"):
        if not isinstance(row.get(name), str) or not row[name].strip():
            raise ValueError(f"expected non-empty {name}")
        row[name].encode("utf-8")
    if row.get("accent_type") is not None:
        raise ValueError("only pronunciation training is supported, omit accent_type")
    text, start, end = row["text"], row.get("start"), row.get("end")
    if type(start) is not int or type(end) is not int or not 0 <= start < end <= len(text):
        raise ValueError("invalid start/end character range")
    if text[start:end] != row["surface"]:
        raise ValueError("surface differs from the source span")
    if text != text.strip() or re.search(r"[\[\]{}\\\x00-\x1f]", text):
        raise ValueError("reserved markup, controls or edge whitespace in text")
    if not re.fullmatch("[ぁ-ゖー]+", row["pron"]):
        raise ValueError("expected hiragana pronunciation")
    UserDictionary().add(row["surface"], row["pron"])
    return Sample(row["id"], text, start, end, row["surface"], row["pron"])


def _load(source: Path, keys: set[str], texts: set[str]) -> list[Sample]:
    samples = []
    with source.open(encoding="utf-8-sig") as stream:
        for line_number, line in enumerate(stream, 1):
            try:
                item = _sample(json.loads(line, object_pairs_hook=_unique_object))
                if item.key in keys or item.text in texts:
                    raise ValueError("duplicate ID or sentence within or across splits")
            except ValueError as exc:
                raise ValueError(f"{source.name}:{line_number}: {exc}") from exc
            keys.add(item.key)
            texts.add(item.text)
            samples.append(item)
    if not samples:
        raise ValueError(f"empty input: {source.name}")
    return samples


def _tools(root: Path) -> dict[str, str]:
    if platform.system() != "Linux" or platform.machine() != "x86_64":
        raise ValueError("training requires Linux x86_64 or WSL2 x86_64")
    data = json.loads((root / "tools.json").read_bytes(), object_pairs_hook=_unique_object)
    if not isinstance(data, dict) or data.get("upstream") != _UPSTREAM:
        raise ValueError("unexpected training kit revision")
    digests = {}
    for tool in _TOOLS:
        binary = root / "bin" / tool
        digest = _hash(binary)
        key = "tools/" + tool if tool == "quantize_model_main" else tool
        if digest != data["inputs"][key]["sha256"] or not os.access(binary, os.X_OK):
            raise ValueError(f"training tool verification failed: {tool}")
        digests[tool] = digest
    icu = root / "runfiles/_main/mecari/bazel/icudt78l.dat"
    if _hash(icu) != "2800bb8bade5c348481133a99b1b23dde77835d91f769a9e0b584b3c3a0dc259":
        raise ValueError("unexpected training kit ICU data")
    return digests


def _fit(folder: Path, tools: Path, base: Path, epochs: int) -> Path:
    env = {**os.environ, "RUNFILES_DIR": str(tools / "runfiles")}
    commands = [
        [
            str(tools / "bin" / _TOOLS[0]),
            f"--initial_model={base}",
            "--dictionary=dictionary.ltsv",
            "--training_data=train.mcorpus",
            "--test_data=dev.mcorpus",
            "--model_prefix=user",
            "--optimizer_arow_fobos_r=5.0",
            "--optimizer_arow_fobos_c=0.0001",
            f"--max_epochs={epochs}",
            "--best_tolerant_epochs=5",
            "--lattice_builder_threads=2",
        ],
        [
            str(tools / "bin" / _TOOLS[1]),
            "--model=user.model",
            "--output=candidate.bin",
            "--type=fixed8",
        ],
    ]
    with (folder / "train.log").open("wb") as log:
        for cmd in commands:
            subprocess.run(
                cmd, cwd=folder, env=env, stdout=log, stderr=subprocess.STDOUT, check=True
            )
    return folder / "candidate.bin"


def _train(args: argparse.Namespace) -> None:
    keys: set[str] = set()
    texts: set[str] = set()
    train = _load(args.train, keys, texts)
    dev = _load(args.dev, keys, texts)
    if args.holdout:
        _load(args.holdout, keys, texts)
    if not 1 <= args.epochs <= _MAX_EPOCHS:
        raise ValueError("epochs must be in 1..100")
    summary: dict[str, Any] = {
        "format": "pymecari-training-v1",
        "train": len(train),
        "dev": len(dev),
        "upstream": _UPSTREAM,
        "model": _MODEL,
        "epochs": args.epochs,
    }
    if args.check:
        print(json.dumps(summary))
        return
    if args.tools is None or args.output is None:
        raise ValueError("provide --tools and a new --output directory")
    tools = args.tools.resolve(strict=True)
    summary["tools"] = _tools(tools)
    dest: Path = args.output
    dest.mkdir(mode=0o700)
    try:
        with tempfile.TemporaryDirectory(dir=dest) as tmp:
            folder = Path(tmp)
            for name, rows in [("train", train), ("dev", dev)]:
                file = folder / f"{name}.mcorpus"
                file.write_bytes("".join(x.markup() + "\n" for x in rows).encode())
                summary[name + "_sha256"] = _hash(file)
            dictionary = sorted({(s.surface, s.pron) for s in train})
            (folder / "dictionary.ltsv").write_bytes(
                "".join(f"surface:{s}\tpron:{p}\n" for s, p in dictionary).encode()
            )
            with Analyzer(_MODEL) as standard:
                path = standard.model_info.path
                if path is None:
                    raise ValueError("training requires a local expanded model")
                base = Path(path).resolve()
                summary["base_sha256"] = _hash(base)
                if summary["base_sha256"] != models.resolve_model(_MODEL).bin_sha256:
                    raise ValueError("expected pinned, expanded prons_pitch model")
                before = standard.reading_batch([x.text for x in dev], num_threads=1)
            result = _fit(folder, tools, base, args.epochs)
            with Analyzer(_MODEL, model_path=result) as candidate:
                after = candidate.reading_batch([x.text for x in dev], num_threads=1)
            summary["changed_ids"] = [
                x.key for x, b, a in zip(dev, before, after, strict=True) if a != b
            ]
            summary["sha256"] = _hash(result)
            (folder / "report.json").write_bytes((json.dumps(summary, indent=2) + "\n").encode())
            os.link(folder / "report.json", dest / "report.json")
            os.link(result, dest / "candidate.bin")
    except BaseException:
        with contextlib.suppress(OSError):
            dest.rmdir()
        raise
    print(json.dumps(summary))


def command(args: argparse.Namespace) -> int:
    try:
        _train(args)
    except (ValueError, OSError, KeyError, TypeError, subprocess.CalledProcessError) as exc:
        print(f"pymecari train: {exc}", file=sys.stderr)
        return 1
    return 0


def register(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--train", required=True, type=Path, help="approved JSONL corrections")
    parser.add_argument("--dev", required=True, type=Path, help="disjoint validation corrections")
    parser.add_argument(
        "--holdout", type=Path, help="check overlap only, never passed to the trainer"
    )
    parser.add_argument("--check", action="store_true", help="validate input only")
    parser.add_argument("--tools", type=Path, help="trusted local Linux x86_64 training kit")
    parser.add_argument("--output", type=Path, help="new private directory for the candidate")
    parser.add_argument("--epochs", type=int, default=10)
    parser.set_defaults(func=command)
