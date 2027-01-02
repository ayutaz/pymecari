"""Offline, opt-in prons_pitch adaptation with a separately installed tool kit."""

from __future__ import annotations

import argparse
import contextlib
import csv
import hashlib
import json
import os
import platform
import re
import subprocess
import tempfile
from collections import Counter, defaultdict
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

from . import _accent_eval, _quality, models
from ._context import _unique_object
from ._diagnostics import error
from ._markup import UserDictionary
from .analyzer import Analyzer
from .phonemes import split_moras
from .training_kit import ensure_training_kit

_UPSTREAM = "4c44452e73ad097f327999efd3e6e4d7a26811dd"
_TOOLS = ("mecari_train_main", "quantize_model_main")
_MODEL = "prons_pitch"
_MAX_EPOCHS = 100
_MIN_PARAMETER = 1e-8
_MAX_PARAMETER = 1e4
_MAX_LATTICE_THREADS = 256
_ASCII_CONTROL_MIN = 0x20
_ASCII_DELETE = 0x7F
# Mecari's pinned trainer constructs ``std::mt19937_64`` with its standard
# default seed.  The trainer does not expose a seed flag, so record the pinned
# default rather than pretending that callers can choose one.
_UPSTREAM_DEFAULT_SEED = 5489


def _hash(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def _load_user_training_dictionary(path: Path | None) -> dict[str, str]:
    """Load an independent pronunciation dictionary for the upstream trainer."""
    if path is None:
        return {}
    source = path.expanduser().resolve(strict=True)
    if not source.is_file():
        raise ValueError("--user-dictionary must refer to a regular file")
    try:
        dictionary = UserDictionary.load(source, duplicate="error")
    except (OSError, ValueError) as exc:
        raise ValueError(f"invalid user training dictionary {source}: {exc}") from exc
    entries: dict[str, str] = {}
    for surface, pron, accent in dictionary:
        if any(
            ord(char) < _ASCII_CONTROL_MIN or ord(char) == _ASCII_DELETE for char in surface + pron
        ):
            raise ValueError(
                f"user training dictionary {source} contains a control character for {surface!r}"
            )
        if accent is not None:
            raise ValueError(
                f"user training dictionary {source} contains accent_type for {surface!r}; "
                "the upstream training dictionary accepts pronunciations only"
            )
        entries[surface] = pron
    if not entries:
        raise ValueError(f"user training dictionary {source} is empty")
    return entries


def _write_training_dictionary(folder: Path, train: list[Sample], extra: dict[str, str]) -> None:
    _validate_training_dictionary(train, extra)
    entries = {(sample.surface, sample.pron) for sample in train}
    entries.update(extra.items())
    (folder / "dictionary.ltsv").write_bytes(
        "".join(f"surface:{surface}\tpron:{pron}\n" for surface, pron in sorted(entries)).encode()
    )


def _validate_training_dictionary(train: list[Sample], extra: dict[str, str]) -> None:
    approved: dict[str, set[str]] = defaultdict(set)
    for sample in train:
        approved[sample.surface].add(sample.pron)
    for surface, pron in extra.items():
        previous = approved.get(surface)
        if previous and pron not in previous:
            raise ValueError(
                f"user training dictionary conflicts with approved training data for {surface!r}"
            )


@dataclass(frozen=True)
class Sample:
    key: str
    text: str
    start: int
    end: int
    surface: str
    pron: str
    reason: str
    accent_type: int | None = None

    def markup(self) -> str:
        return self.text[: self.start] + self.annotation() + self.text[self.end :]

    def annotation(self) -> str:
        if self.accent_type is None:
            annotation = "{" + self.pron + "}"
        else:
            moras = list(split_moras(self.pron))
            if self.accent_type > len(moras):
                raise ValueError("accent_type is larger than the pronunciation")
            body = (
                "".join(moras[: self.accent_type]) + "!" + "".join(moras[self.accent_type :])
                if self.accent_type
                else "".join(moras)
            )
            annotation = "(^" + body + ")"
        return f"[{self.surface}]{annotation}"


def _sample(row: dict[str, Any], *, allow_accent: bool = False) -> Sample:
    if not isinstance(row, dict) or row.get("approved") is not True:
        raise ValueError("expected approved=true")
    for name in ("id", "text", "surface", "pron", "reason"):
        if not isinstance(row.get(name), str) or not row[name].strip():
            raise ValueError(f"expected non-empty {name}")
        row[name].encode("utf-8")
    accent_type = row.get("accent_type")
    if accent_type is not None and not allow_accent:
        raise ValueError("only pronunciation training enabled, omit accent_type or enable pitch")
    if accent_type is not None and (type(accent_type) is not int or accent_type < 0):
        raise ValueError("accent_type must be null or an integer >= 0")
    text, start, end = row["text"], row.get("start"), row.get("end")
    if type(start) is not int or type(end) is not int or not 0 <= start < end <= len(text):
        raise ValueError("invalid start/end character range")
    if text[start:end] != row["surface"]:
        raise ValueError("surface differs from the source span")
    if text != text.strip() or re.search(r"[\[\]{}()<>#\\\x00-\x1f\x7f-\x9f]", text):
        raise ValueError("reserved markup, controls or edge whitespace in text")
    if not re.fullmatch("[ぁ-ゖー]+", row["pron"]):
        raise ValueError("expected hiragana pronunciation")
    if accent_type is not None and accent_type > len(split_moras(row["pron"])):
        raise ValueError("accent_type is larger than the pronunciation")
    UserDictionary().add(row["surface"], row["pron"])
    return Sample(
        row["id"], text, start, end, row["surface"], row["pron"], row["reason"], accent_type
    )


def _records(source: Path) -> Any:
    suffix = source.suffix.lower()
    if suffix == ".parquet":
        from .review import read_rows  # noqa: PLC0415

        yield from read_rows(source, all_columns=True)
        return
    with source.open(encoding="utf-8-sig", newline="") as stream:
        if suffix not in (".csv", ".tsv"):
            for line in stream:
                yield json.loads(line, object_pairs_hook=_unique_object)
            return
        reader = csv.DictReader(stream, delimiter="," if suffix == ".csv" else "\t", strict=True)
        if not reader.fieldnames or len(set(reader.fieldnames)) != len(reader.fieldnames):
            raise ValueError("missing or duplicate CSV header")
        for row in reader:
            if None in row or None in row.values():
                raise ValueError("column count differs from header")
            obj: dict[str, Any] = dict(row)
            for name in ("start", "end", "accent_type"):
                if name in obj:
                    obj[name] = int(obj[name]) if obj[name] else None
            obj["approved"] = obj.get("approved") == "true"
            yield obj


def _corpus(rows: list[Sample]) -> bytes:
    groups: dict[str, list[Sample]] = defaultdict(list)
    for item in rows:
        groups[item.text].append(item)
    pieces: list[str] = []
    for text, group in groups.items():
        pos = 0
        for item in sorted(group, key=lambda x: x.start):
            pieces.extend((text[pos : item.start], item.annotation()))
            pos = item.end
        pieces.extend((text[pos:], "\n"))
    return "".join(pieces).encode()


def _load(
    source: Path, keys: set[str], texts: set[str], *, allow_accent: bool = False
) -> list[Sample]:
    samples: list[Sample] = []
    ids: dict[str, str] = {}
    groups: dict[str, list[Sample]] = defaultdict(list)
    try:
        for row in _records(source):
            item = _sample(row, allow_accent=allow_accent)
            if (
                item.key in keys
                or item.text in texts
                or ids.setdefault(item.key, item.text) != item.text
            ):
                raise ValueError("duplicate ID or sentence across splits or distinct texts")
            if any(item.start < r.end and r.start < item.end for r in groups[item.text]):
                raise ValueError("duplicate or overlapping correction spans")
            groups[item.text].append(item)
            samples.append(item)
    except (ValueError, csv.Error) as exc:
        raise ValueError(f"{source.name}:{len(samples) + 1}: {exc}") from exc
    if not samples:
        raise ValueError(f"empty input: {source.name}")
    counts = Counter(item.key for item in samples)
    for i, item in enumerate(samples):
        if counts[item.key] > 1:
            key = f"{item.key}@{item.start}-{item.end}"
            if key in keys or key in ids:
                raise ValueError(f"{source.name}:{i + 1}: duplicate ID {key!r}")
            samples[i] = replace(item, key=key)
            keys.add(key)
    keys.update(ids)
    texts.update(groups)
    return samples


def _tools(root: Path) -> dict[str, str]:
    if platform.system() != "Linux" or platform.machine().lower() not in {
        "x86_64",
        "amd64",
        "aarch64",
        "arm64",
    }:
        raise ValueError("training requires Linux x86_64 or aarch64")
    data = json.loads((root / "tools.json").read_bytes(), object_pairs_hook=_unique_object)
    if not isinstance(data, dict) or data.get("upstream") != _UPSTREAM:
        raise ValueError("unexpected training kit revision")
    if data.get("format") != "pymecari-training-kit-v1":
        raise ValueError("unexpected training kit format")
    digests = {}
    for tool in _TOOLS:
        binary = root / "bin" / tool
        digest = _hash(binary)
        key = "tools/" + tool if tool == "quantize_model_main" else tool
        if digest != data["inputs"][key]["sha256"] or not os.access(binary, os.X_OK):
            raise ValueError(f"training tool verification failed: {tool}")
        digests[tool] = digest
    icu = root / "runfiles/_main/mecari/bazel/icudt78l.dat"
    expected = "2800bb8bade5c348481133a99b1b23dde77835d91f769a9e0b584b3c3a0dc259"
    if data.get("icu_sha256") != expected or _hash(icu) != expected:
        raise ValueError("unexpected training kit ICU data")
    return digests


def _check_candidates(folder: Path, args: argparse.Namespace) -> None:
    """Reject unmatched labels before quantization. Avoid echoing private sentences."""
    for split, source in (("train", args.train), ("test", args.dev)):
        unknown = folder / f"user_{split}.unknown_tokens"
        if not unknown.exists() or not unknown.stat().st_size:
            continue
        samples = _load(source, set(), set(), allow_accent=getattr(args, "_allow_accent", False))
        for entry in unknown.read_text(encoding="utf-8").splitlines():
            fields = dict(field.split(":", 1) for field in entry.split("\t") if ":" in field)
            for line, sample in enumerate(samples, 1):
                if sample.surface == fields.get("surface") and sample.pron == fields.get("pron"):
                    raise ValueError(
                        f"{source.name}:{line}: missing candidate, check the surface and pron "
                        "or add this reading in a different training sentence"
                    )
        raise ValueError(f"{source.name}: unmatched candidates, check surface and pron")


def _fit(folder: Path, tools: Path, base: Path, args: argparse.Namespace) -> Path:
    env = {**os.environ, "RUNFILES_DIR": str(tools / "runfiles")}
    spec = models.resolve_model(args.model)
    pron_type = getattr(spec, "pron_type", "prons")
    train_cmd = [
        str(tools / "bin" / _TOOLS[0]),
        "--logtostderr",
        f"--initial_model={base}",
        "--dictionary=dictionary.ltsv",
        "--model_prefix=user",
        f"--pron_type={pron_type}",
        f"--ja_train_accent={str(bool(args.train_accent)).lower()}",
        f"--train_best_path={str(bool(args.train_best_path)).lower()}",
        f"--optimizer_arow_fobos_r={args.arow_r}",
        f"--optimizer_arow_fobos_c={args.arow_c}",
        f"--margin_bonus={args.margin_bonus}",
        f"--max_epochs={args.epochs}",
        *([f"--ja_accent_max_epochs={args.epochs}"] if args.train_accent else []),
        f"--best_tolerant_epochs={args.best_tolerant_epochs}",
        f"--lattice_builder_threads={args.lattice_builder_threads}",
        f"--allow_uptraining_alignment_failures={str(bool(args.allow_uptraining_alignment_failures)).lower()}",
    ]
    if args.train_best_path:
        train_cmd.extend(("--training_data=train.mcorpus", "--test_data=dev.mcorpus"))
    elif args.accent_only_train or args.accent_only_dev:
        if not (args.accent_only_train and args.accent_only_dev):
            raise ValueError("--accent-only-train and --accent-only-dev must be supplied together")
        train_cmd.extend(
            (
                f"--accent_only_training_data={Path(args.accent_only_train).resolve()}",
                f"--accent_only_test_data={Path(args.accent_only_dev).resolve()}",
            )
        )
    commands = [
        train_cmd,
        [
            str(tools / "bin" / _TOOLS[1]),
            "--model=user.model",
            "--output=candidate.bin",
            "--type=fixed8",
        ],
    ]
    with (folder / "train.log").open("wb") as log:
        for index, cmd in enumerate(commands):
            subprocess.run(
                cmd, cwd=folder, env=env, stdout=log, stderr=subprocess.STDOUT, check=True
            )
            if index == 0:
                _check_candidates(folder, args)
    return folder / "candidate.bin"


def _snapshot(analyzer: Analyzer, samples: list[Sample]) -> list[_accent_eval.Snapshot]:
    results = []
    for sample in samples:
        analysis = analyzer.analyze(sample.text)
        phrases = tuple((p.start, p.end, p.pron, p.accent_type) for p in analysis.accent_phrases)
        results.append(
            (
                analysis.pron,
                phrases,
                _quality.score(analysis, sample.start, sample.end, sample.pron, sample.accent_type),
            )
        )
    return results


def _publish(folder: Path, dest: Path, result: Path, summary: dict[str, Any]) -> None:
    (folder / "report.json").write_bytes((json.dumps(summary, indent=2) + "\n").encode())
    created = []
    try:
        for name in ("report.json", "unquantized.bin"):
            if name == "unquantized.bin" and not summary.get("keep_unquantized"):
                continue
            source = "user.model" if name == "unquantized.bin" else name
            os.link(folder / source, dest / name)
            created.append(dest / name)
        os.link(result, dest / "candidate.bin")
    except BaseException:
        for path in created:
            path.unlink(missing_ok=True)
        raise


def _settings(args: argparse.Namespace) -> dict[str, float]:
    settings = {"arow_r": args.arow_r, "arow_c": args.arow_c, "margin_bonus": args.margin_bonus}
    for name, value in settings.items():
        if not _MIN_PARAMETER <= value <= _MAX_PARAMETER:
            raise ValueError(f"--{name.replace('_', '-')} must be finite in 1e-8..1e4")
    return settings


def _train(  # noqa: PLR0912, PLR0915
    args: argparse.Namespace, *, emit: bool = True
) -> dict[str, Any]:
    if args.tools is not None and getattr(args, "auto_tools", False):
        raise ValueError("choose either --tools or --auto-tools")
    spec = models.resolve_model(args.model)
    model_name = getattr(spec, "name", args.model)
    if model_name not in {"prons_pitch", "prons", "readings", "readings_pitch", "tenji"}:
        raise ValueError("training requires an analysis model")
    if args.train_accent is None:
        args.train_accent = False
    if args.accent_only_train or args.accent_only_dev:
        if not args.train_accent:
            raise ValueError("--accent-only-train/--accent-only-dev require --train-accent")
        if not (args.accent_only_train and args.accent_only_dev):
            raise ValueError("--accent-only-train and --accent-only-dev must be supplied together")
        if args.train_best_path:
            raise ValueError("--accent-only-train/--accent-only-dev require --no-train-best-path")
    elif not args.train_best_path:
        raise ValueError("--no-train-best-path requires --accent-only-train and --accent-only-dev")
    if args.train_accent and not getattr(spec, "has_pitch_accent", False):
        raise ValueError(f"model {model_name} has no pitch-accent output")
    args._allow_accent = bool(args.train_accent)
    keys: set[str] = set()
    texts: set[str] = set()
    train = _load(args.train, keys, texts, allow_accent=args._allow_accent)
    dev = _load(args.dev, keys, texts, allow_accent=args._allow_accent)
    held = _load(args.holdout, keys, texts, allow_accent=args._allow_accent) if args.holdout else []
    user_dictionary = _load_user_training_dictionary(getattr(args, "user_dictionary", None))
    _validate_training_dictionary(train, user_dictionary)
    if args._allow_accent:
        for label, rows in (("train", train), ("dev", dev)):
            if not any(row.accent_type is not None for row in rows):
                raise ValueError(f"--train-accent requires accent_type annotations in {label}")
    if not 1 <= args.epochs <= _MAX_EPOCHS:
        raise ValueError("epochs must be in 1..100")
    if not 1 <= args.best_tolerant_epochs <= _MAX_EPOCHS:
        raise ValueError("--best-tolerant-epochs must be in 1..100")
    if not 1 <= args.lattice_builder_threads <= _MAX_LATTICE_THREADS:
        raise ValueError("--lattice-builder-threads must be in 1..256")
    initial_model = (
        Path(args.initial_model).expanduser().resolve(strict=True) if args.initial_model else None
    )
    if initial_model is not None and not initial_model.is_file():
        raise ValueError("--initial-model must refer to a regular model file")
    if args.allow_uptraining_alignment_failures and initial_model is None:
        raise ValueError("--allow-uptraining-alignment-failures requires --initial-model")
    parent_sha256 = (
        _hash(initial_model) if initial_model is not None else getattr(spec, "bin_sha256", None)
    )
    summary: dict[str, Any] = {
        "format": "pymecari-training-v1",
        "sentences": {
            name: len({x.text for x in rows})
            for name, rows in (("train", train), ("dev", dev), ("holdout", held))
        },
        "train": len(train),
        "dev": len(dev),
        "holdout": len(held),
        "upstream": _UPSTREAM,
        "seed": _UPSTREAM_DEFAULT_SEED,
        "seed_source": "upstream std::mt19937_64::default_seed",
        "model": model_name,
        "pron_type": getattr(spec, "pron_type", "prons"),
        "accent_training": args._allow_accent,
        "path_training": bool(args.train_best_path),
        "accent_only": bool(args.accent_only_train),
        "epochs": args.epochs,
        "best_tolerant_epochs": args.best_tolerant_epochs,
        "lattice_builder_threads": args.lattice_builder_threads,
        "allow_uptraining_alignment_failures": bool(args.allow_uptraining_alignment_failures),
        "optimizer": _settings(args),
        "keep_unquantized": args.keep_unquantized,
        "inputs": {
            key: _hash(source)
            for key, source in (("train", args.train), ("dev", args.dev), ("holdout", args.holdout))
            if source is not None
        },
        "lineage": {
            "parent_model_sha256": parent_sha256,
            "parent_model_source": "custom" if initial_model is not None else "pinned-release",
            "training_kit_upstream": _UPSTREAM,
        },
        "environment": {
            "pymecari": getattr(__import__("pymecari"), "__version__", "unknown"),
            "python": platform.python_version(),
            "platform": platform.platform(),
            "machine": platform.machine(),
        },
    }
    if getattr(args, "user_dictionary", None) is not None:
        summary["inputs"]["user_dictionary"] = _hash(
            Path(args.user_dictionary).expanduser().resolve(strict=True)
        )
        summary["user_dictionary_entries"] = len(user_dictionary)
        summary["user_dictionary_dev_matches"] = sum(
            sample.surface in user_dictionary for sample in dev
        )
        summary["user_dictionary_holdout_matches"] = sum(
            sample.surface in user_dictionary for sample in held
        )
    if args.accent_only_train:
        summary["inputs"]["accent_only_train"] = _hash(Path(args.accent_only_train))
        summary["inputs"]["accent_only_dev"] = _hash(Path(args.accent_only_dev))
    if not args.check:
        _produce(args, train, dev, held, spec, summary, user_dictionary)
    if emit:
        print(json.dumps(summary))
    return summary


def _produce(  # noqa: PLR0913, PLR0915, PLR0917
    args: argparse.Namespace,
    train: list[Sample],
    dev: list[Sample],
    held: list[Sample],
    spec: models.ModelSpec,
    summary: dict[str, Any],
    user_dictionary: dict[str, str],
) -> None:
    model_name = summary["model"]
    initial_model = (
        Path(args.initial_model).expanduser().resolve(strict=True) if args.initial_model else None
    )
    if args.output is None:
        raise ValueError("provide a new --output directory")
    if args.tools is None:
        if not getattr(args, "auto_tools", False):
            raise ValueError("provide --tools, or opt in to --auto-tools")
        tools = ensure_training_kit(offline=True if args.offline else None)
    else:
        tools = args.tools.resolve(strict=True)
    summary["tools"] = _tools(tools)
    dest: Path = args.output
    dest.mkdir(mode=0o700)
    try:
        with tempfile.TemporaryDirectory(dir=dest) as tmp:
            folder = Path(tmp)
            for name, rows in [("train", train), ("dev", dev)]:
                file = folder / f"{name}.mcorpus"
                file.write_bytes(_corpus(rows))
                summary[name + "_sha256"] = _hash(file)
            _write_training_dictionary(folder, train, user_dictionary)
            if initial_model is not None:
                standard_analyzer = Analyzer(model_name, model_path=initial_model, offline=True)
            else:
                standard_analyzer = (
                    Analyzer(model_name, offline=True) if args.offline else Analyzer(model_name)
                )
            with standard_analyzer as standard:
                path = standard.model_info.path
                if path is None:
                    raise ValueError("training requires a local expanded model")
                base = Path(path).resolve()
                summary["base_sha256"] = _hash(base)
                if initial_model is None and summary["base_sha256"] != getattr(
                    spec, "bin_sha256", None
                ):
                    raise ValueError(f"expected pinned, expanded {model_name} model")
                before = _snapshot(standard, dev)
                holdout_before = _snapshot(standard, held) if held else []
            result = _fit(folder, tools, base, args)
            raw = folder / "user.model"
            summary["unquantized_sha256"] = _hash(raw)
            with Analyzer(model_name, model_path=raw, offline=True) as unquantized:
                intermediate = _snapshot(unquantized, dev)
            with Analyzer(model_name, model_path=result, offline=True) as candidate:
                after = _snapshot(candidate, dev)
                holdout_after = _snapshot(candidate, held) if held else []
            targets = {row.surface for row in train}
            comparisons = {"dev": _accent_eval.summarize(dev, before, intermediate, after, targets)}
            summary["accent_changes"] = comparisons

            if held:
                with Analyzer(model_name, model_path=raw, offline=True) as unquantized:
                    holdout_intermediate = _snapshot(unquantized, held)
                comparisons["holdout"] = _accent_eval.summarize(
                    held, holdout_before, holdout_intermediate, holdout_after, targets
                )

                summary["holdout_scores"] = {
                    row.key: dict(base=b[2], unquantized=u[2], candidate=c[2])
                    for row, b, u, c in zip(
                        held, holdout_before, holdout_intermediate, holdout_after, strict=True
                    )
                }
                summary["holdout_validation_ids"] = [row.key for row in held]
            for label, baseline in [("", before), ("quantization_", intermediate)]:
                summary[label + "changed_ids"] = [
                    x.key for x, b, a in zip(dev, baseline, after, strict=True) if a[0] != b[0]
                ]
                summary[label + "phrase_changed_ids"] = [
                    x.key for x, b, a in zip(dev, baseline, after, strict=True) if a[1] != b[1]
                ]
            summary["scores"] = {
                row.key: dict(base=b[2], unquantized=u[2], candidate=c[2])
                for row, b, u, c in zip(dev, before, intermediate, after, strict=True)
            }
            summary["validation_ids"] = [row.key for row in dev]
            summary["sha256"] = _hash(result)
            _publish(folder, dest, result, summary)
    except BaseException:
        with contextlib.suppress(OSError):
            dest.rmdir()
        raise


def command(args: argparse.Namespace) -> int:
    try:
        _train(args)
    except (
        ValueError,
        OSError,
        KeyError,
        TypeError,
        RuntimeError,
        ImportError,
        subprocess.CalledProcessError,
    ) as exc:
        error(str(exc), "train")
        return 1
    return 0


def register(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--train", required=True, type=Path, help="approved JSONL, CSV, TSV or Parquet corrections"
    )
    parser.add_argument("--dev", required=True, type=Path, help="disjoint validation corrections")
    parser.add_argument(
        "--holdout", type=Path, help="check overlap and evaluate separately after training"
    )
    parser.add_argument(
        "--model",
        choices=("readings", "readings_pitch", "prons", "prons_pitch", "tenji"),
        default=_MODEL,
        help="released model to adapt; pitch models accept accent_type annotations",
    )
    parser.add_argument(
        "--train-accent",
        action=argparse.BooleanOptionalAction,
        default=False,
        help="also train pitch accents for a pitch-capable model",
    )
    parser.add_argument(
        "--train-best-path",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="train the pronunciation/path model (disable for accent-only uptraining)",
    )
    parser.add_argument(
        "--accent-only-train",
        type=Path,
        help="existing .mcorpus file used only for pitch-accent training",
    )
    parser.add_argument(
        "--accent-only-dev",
        type=Path,
        help="existing .mcorpus file used only for pitch-accent validation",
    )
    parser.add_argument(
        "--initial-model",
        type=Path,
        help="custom compatible model to continue training from; never modified",
    )
    parser.add_argument(
        "--user-dictionary",
        type=Path,
        help="independent UTF-8 TSV or CSV surface/pron dictionary to add to training",
    )
    parser.add_argument(
        "--allow-uptraining-alignment-failures",
        action=argparse.BooleanOptionalAction,
        default=False,
        help="keep aligned fragments when custom-model alignment fails (opt-in)",
    )
    parser.add_argument("--check", action="store_true", help="validate input only")
    parser.add_argument(
        "--keep-unquantized", action="store_true", help="also save unquantized.bin for comparison"
    )
    parser.add_argument("--tools", type=Path, help="trusted local Linux training kit for this CPU")
    parser.add_argument(
        "--auto-tools",
        action="store_true",
        help="download and verify the pinned Linux kit for this CPU when --tools is omitted",
    )
    parser.add_argument(
        "--offline",
        action="store_true",
        help="use only a cached training kit and model",
    )
    parser.add_argument("--output", type=Path, help="new private directory for the candidate")
    parser.add_argument("--epochs", type=int, default=10)
    parser.add_argument("--best-tolerant-epochs", type=int, default=5)
    parser.add_argument("--lattice-builder-threads", type=int, default=2)
    parser.add_argument("--arow-r", type=float, default=5.0, help="AROW regularization parameter")
    parser.add_argument(
        "--arow-c", type=float, default=0.0001, help="FOBOS regularization parameter"
    )
    parser.add_argument("--margin-bonus", type=float, default=0.25, help="structured SVM margin")
    parser.set_defaults(func=command)
