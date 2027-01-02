"""CLI for the opt-in disk-backed dataset review index."""

from __future__ import annotations

import argparse
import contextlib
import json
from pathlib import Path
from typing import Any

from .analyzer import Analyzer
from .review_index import STATUSES, ReviewIndex

DEFAULT_PAGE_SIZE = 100


def register(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "source", nargs="?", type=Path, help="JSONL or Parquet result file to index"
    )
    parser.add_argument("--database", required=True, type=Path, help="SQLite review sidecar")
    parser.add_argument("--id-field", default="id")
    parser.add_argument("--text-field", default="text")
    parser.add_argument(
        "-k",
        "--candidates",
        type=int,
        default=5,
        help="number of N-best candidates to retain when analyzing (default: 5)",
    )
    parser.add_argument("-m", "--model", default="prons_pitch", help="analysis model")
    parser.add_argument("--model-path", type=Path, help="local model file")
    parser.add_argument("--offline", action="store_true", help="do not download a model")
    parser.add_argument(
        "--no-analyze",
        action="store_true",
        help="index candidate/ambiguity fields already present in the input",
    )
    parser.add_argument("--replace", action="store_true", help="replace an existing sidecar")
    parser.add_argument("--no-resume", action="store_true", help="do not preserve human decisions")
    parser.add_argument("--status", choices=STATUSES, help="filter page/export rows by status")
    parser.add_argument("--offset", type=int, default=0)
    parser.add_argument("--limit", type=int, default=DEFAULT_PAGE_SIZE)
    parser.add_argument("--export", type=Path, help="write filtered records to a new JSONL file")
    parser.add_argument(
        "--set-status",
        action="append",
        default=[],
        metavar="ID=STATUS",
        help="record a human decision, repeatable",
    )
    parser.set_defaults(func=_command)


def _command(args: argparse.Namespace) -> int:
    index = None
    try:
        if args.source is not None:
            analyzer_context: Any = contextlib.nullcontext(None)
            if not args.no_analyze:
                analyzer_context = Analyzer(
                    args.model,
                    model_path=args.model_path,
                    offline=args.offline,
                )
            with analyzer_context as analyzer:
                index = ReviewIndex.ingest(
                    args.source,
                    args.database,
                    id_field=args.id_field,
                    text_field=args.text_field,
                    resume=not args.no_resume,
                    replace=args.replace,
                    analyzer=analyzer,
                    k=args.candidates,
                    config={
                        "model": args.model if not args.no_analyze else None,
                        "model_path": str(args.model_path) if args.model_path else None,
                        "offline": args.offline,
                        "analyze": not args.no_analyze,
                    },
                )
        else:
            index = ReviewIndex(args.database)
        for item in args.set_status:
            if "=" not in item:
                raise ValueError("--set-status expects ID=STATUS")
            record_id, status = item.split("=", 1)
            index.set_status(record_id, status)
        if args.export:
            print(
                json.dumps(
                    {"exported": index.export(args.export, status=args.status)}, ensure_ascii=False
                )
            )
        elif args.status or args.offset or args.limit != DEFAULT_PAGE_SIZE:
            print(
                json.dumps(
                    index.page(offset=args.offset, limit=args.limit, status=args.status),
                    ensure_ascii=False,
                    indent=2,
                )
            )
        else:
            print(json.dumps(index.summary(), ensure_ascii=False, indent=2))
        return 0
    except (OSError, ValueError, KeyError, ImportError) as exc:
        print(f"pymecari review-dataset: {exc}", flush=True)
        return 1
    finally:
        if index is not None:
            index.close()
