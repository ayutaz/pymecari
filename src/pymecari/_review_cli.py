"""Entry points for the opt-in dictionary and training review workflow."""

from __future__ import annotations

import argparse
import csv
import json
import os
import tempfile
from contextlib import ExitStack
from pathlib import Path
from typing import Any

from . import profiles, review, training
from ._context import ContextDictionary
from ._diagnostics import error
from ._review_page import PAGE
from .analyzer import Analyzer
from .registry import ModelRegistry


def register(parser: argparse.ArgumentParser) -> None:
    parser.set_defaults(func=_command)
    actions = parser.add_subparsers(dest="action", required=True)
    for name, fields in {
        "generate": "dest",
        "inspect": "before",
        "merge": "dest",
        "import": "source dest",
        "diff": "before after",
        "scan": "source before dest",
        "page": "dest",
        "review": "source before after report changed",
        "apply": "source history before dest",
        "report": "report",
        "list": "registry",
        "history": "registry",
        "register": "registry name folder",
        "activate": "registry name",
        "restore": "registry",
        "remove": "registry name",
        "compare": "registry name other text",
    }.items():
        cmd = actions.add_parser(name)
        for field in fields.split():
            cmd.add_argument(field, type=str if field in {"name", "other", "text"} else Path)
        if name == "register":
            cmd.add_argument("--description", default="")
        if name == "merge":
            cmd.add_argument("sources", type=Path, nargs="+")
        if name == "import":
            cmd.add_argument("--open-jtalk", action="store_true")
            cmd.add_argument("--normalize", action="store_true")
        if name == "inspect":
            cmd.add_argument("--against", type=Path, help="compare against an existing dictionary")
            cmd.add_argument("--strict", action="store_true", help="fail on issues or conflicts")
            cmd.add_argument("--source", type=Path)
        if name == "generate":
            cmd.add_argument("--source", type=Path)
            cmd.add_argument(
                "--groups", nargs="+", choices=profiles.AVAILABLE_GROUPS, default=profiles.GROUPS
            )
        if name == "scan":
            cmd.add_argument("--model", default="prons_pitch")
            cmd.add_argument("--compare")
            cmd.add_argument("--registry", type=Path)


def _write(args: argparse.Namespace) -> None:
    dest = args.dest
    dest.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=dest.parent) as folder, ExitStack() as stack:
        staged = Path(folder) / dest.name
        if args.action in {"generate", "import", "merge"} and not dest.name.endswith(
            ".context.json"
        ):
            raise ValueError("expected *.context.json")
        if args.action == "generate":
            texts = (
                (row["text"] for row in review.read_rows(args.source)) if args.source else iter(())
            )
            profiles.profile(texts, groups=args.groups).save(staged)
        elif args.action == "merge":
            profiles.merge(*(ContextDictionary.load(path) for path in args.sources)).save(staged)
        elif args.action == "import":
            profiles.import_rules(
                args.source, open_jtalk=args.open_jtalk, normalize=args.normalize
            ).save(staged)
        elif args.action == "page":
            staged.write_text(PAGE, encoding="utf-8")
        else:
            reader = stack.enter_context(
                ModelRegistry(args.registry).analyzer(default=args.model)
                if args.registry
                else Analyzer(args.model)
            )
            other = stack.enter_context(Analyzer(args.compare)) if args.compare else None
            rules = ContextDictionary.load(args.before)
            with staged.open("w", encoding="utf-8") as out:
                for row in review.scan(review.read_rows(args.source), rules, reader, compare=other):
                    out.write(json.dumps(row, ensure_ascii=False) + "\n")
        os.link(staged, dest)


def _manage(args: argparse.Namespace) -> Any:
    store = ModelRegistry(args.registry)
    match args.action:
        case "register":
            store.register(args.name, args.folder, description=args.description)
        case "history":
            return store.history()
        case "activate":
            store.activate(args.name)
        case "restore":
            store.activate(None)
        case "remove":
            store.remove(args.name)
        case "compare":
            with store.analyzer(name=args.name) as a, store.analyzer(name=args.other) as b:
                return [reader.analyze(args.text).to_dict() for reader in (a, b)]
    return store.list()


def _inspect(args: argparse.Namespace) -> dict[str, Any]:
    rules, normalize = ContextDictionary._parse(args.before.read_bytes())
    report = profiles.inspect_rules(rules, normalize=normalize)
    candidate = ContextDictionary(dict.fromkeys(rules), normalize=normalize)
    if args.against:
        old = ContextDictionary.load(args.against)
        report["difference"] = profiles.difference(old, candidate)
    if args.source:
        report.update(
            profiles.usage(candidate, (row["text"] for row in review.read_rows(args.source)))
        )
        if args.against:
            impact: dict[str, list[str]] = {"reprocess": [], "conflict": [], "evidence_only": []}
            for row in review.review(review.read_rows(args.source), old, candidate):
                key = (
                    "conflict"
                    if row["conflict"]
                    else "reprocess"
                    if row["reprocess"]
                    else "evidence_only"
                )
                impact[key].append(row["id"])
            report["impact"] = impact
    return report


def _command(args: argparse.Namespace) -> int:
    try:
        data: Any = None
        match args.action:
            case "generate" | "page" | "scan" | "merge" | "import":
                _write(args)
            case "inspect":
                data = _inspect(args)
            case "diff":
                data = profiles.difference(
                    ContextDictionary.load(args.before), ContextDictionary.load(args.after)
                )
            case "review":
                review.review_file(args.source, args.before, args.after, args.report, args.changed)
            case "apply":
                review.apply(args.source, args.history, args.before, args.dest)
            case "report":
                print(training.render_report(json.loads(args.report.read_text(encoding="utf-8"))))
            case _:
                data = _manage(args)
        if data is not None:
            print(json.dumps(data, ensure_ascii=False, indent=2))
        if args.action == "inspect" and args.strict and (data["issues"] or data.get("conflicts")):
            error(
                "dictionary inspection failed",
                "readings",
                hint="Resolve the reported rules before applying the dictionary.",
            )
            return 1
        return 0
    except (OSError, ValueError, KeyError, TypeError, ImportError, csv.Error) as exc:
        error(str(exc), "readings")
        return 1
