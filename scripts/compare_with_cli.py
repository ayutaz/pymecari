#!/usr/bin/env python3
"""Compare pymecari's native engine with the official ``mecari_analyze_main`` CLI.

Two kinds of comparison are made for every test sentence:

(A) byte-exact: ``NativeEngine.analyze_corpus(text, fmt)`` vs. the CLI output for
    ``--output_format=mcorpus`` and ``--output_format=ltsv``.
(B) structural: the CLI LTSV output is parsed into tokens / pron parts / accent
    nucleus / accent phrase starts and compared with ``NativeEngine.analyze()``
    (the JSON of ``mecari_engine_analyze_json``). The CLI prints normalized
    text, so CLI surfaces are compared with ``normalized_surface``.

How sentences are turned into CLI input lines (see tests/data/README.md):

* The CLI reads one sentence per line (``std::getline``, split on LF only) and
  silently skips empty lines. A sentence that is the empty string therefore has
  no CLI counterpart; it is listed as "skipped" and only checked for pymecari
  errors.
* A sentence that contains LF is split on LF; every non-empty segment becomes
  its own comparison unit (``<id>#1``, ``<id>#2``, ...), exactly what the CLI
  does with such input. CR is not a line separator for the CLI and stays in the
  segment. The whole multi-line string is still run through pymecari (to catch
  errors), but it has no CLI counterpart.

Usage::

    python scripts/compare_with_cli.py --cli build/bin/mecari_analyze_main \
        --model .cache/models/models-20261217/mecari_prons_pitch.bin.xz \
        --input tests/data/test_sentences.tsv --report out.md --json out.json

For pronunciation-only models such as Tenji, pass ``--no-predict-accents
--no-accent-metrics``. This compares the plain corpus output with the official
CLI's explicit ``--predict_accents=false`` mode and leaves pitch fields
undefined.

``--self-check`` runs without the CLI (it only builds on Linux): pymecari's own
CLI-format output stands in for the CLI, so the byte metrics are skipped and the
structural metrics compare pymecari's two code paths.

Accepted difference: the JSON API maps tokens onto the original text, so CLI tokens that
come from one indivisible normalization edit ("㈱" -> "(株)") form one JSON token; the
``tokenization`` metric allows this, ``tokenization_exact`` (informational) does not.

Exit code: 0 if every unit matches on every metric (or ``--allow-diff``),
1 if there are differences or errors, 2 for setup errors.
"""

from __future__ import annotations

import argparse
import concurrent.futures
import ctypes
import dataclasses
import datetime as _dt
import difflib
import hashlib
import json
import os
import platform
import re
import subprocess
import sys
import tempfile
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any
from collections.abc import Callable, Iterable, Sequence

REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_INPUT = REPO_ROOT / "tests" / "data" / "test_sentences.tsv"

BYTE_METRICS = ("mcorpus_bytes", "ltsv_bytes")
STRUCT_METRICS = (
    "tokenization",
    "preceding_space",
    "pron",
    "accent_nucleus",
    "phrase_boundary",
    "normalized_text",
)
# pymecari-internal consistency: the prons in its mcorpus line equal those in its LTSV.
SELF_METRICS = ("pymecari_mcorpus_vs_ltsv",)
ALL_METRICS = BYTE_METRICS + STRUCT_METRICS + SELF_METRICS
# Informational only (never fails a line): token lists identical without the
# normalization-merge allowance described in compare_structure().
INFO_METRICS = ("tokenization_exact",)


# --------------------------------------------------------------------------
# Test sentence TSV
# --------------------------------------------------------------------------


@dataclasses.dataclass(frozen=True)
class Sentence:
    id: str
    category: str
    text: str
    line_no: int


_ESCAPE_RE = re.compile(r"\\(u\{([0-9A-Fa-f]{1,6})\}|.)", re.DOTALL)
_SIMPLE_ESCAPES = {"\\": "\\", "n": "\n", "r": "\r", "t": "\t"}


def unescape_text(s: str) -> str:
    """Decodes the text column (see tests/data/README.md)."""

    def repl(m: re.Match[str]) -> str:
        if m.group(2) is not None:
            cp = int(m.group(2), 16)
            if cp > 0x10FFFF or 0xD800 <= cp <= 0xDFFF:
                raise ValueError(f"invalid code point escape {m.group(0)!r}")
            return chr(cp)
        c = m.group(1)
        if c in _SIMPLE_ESCAPES:
            return _SIMPLE_ESCAPES[c]
        raise ValueError(f"unknown escape {m.group(0)!r}")

    if s.endswith("\\") and not s.endswith("\\\\"):
        # A lone trailing backslash; let the regex path report it precisely.
        n = len(s) - len(s.rstrip("\\"))
        if n % 2 == 1:
            raise ValueError("dangling backslash at end of text")
    return _ESCAPE_RE.sub(repl, s)


def escape_text(s: str) -> str:
    """Inverse of :func:`unescape_text` (for display / writing TSV)."""
    out = []
    for ch in s:
        if ch == "\\":
            out.append("\\\\")
        elif ch == "\n":
            out.append("\\n")
        elif ch == "\r":
            out.append("\\r")
        elif ch == "\t":
            out.append("\\t")
        elif _is_invisible(ch):
            out.append(f"\\u{{{ord(ch):X}}}")
        else:
            out.append(ch)
    return "".join(out)


def _is_invisible(ch: str) -> bool:
    import unicodedata

    cat = unicodedata.category(ch)
    if cat in ("Cc", "Cf", "Mn", "Me", "Zl", "Zp", "Co", "Cs", "Cn"):
        return True
    if cat == "Zs" and ch != " ":
        return True
    return 0xFE00 <= ord(ch) <= 0xFE0F or 0xE0100 <= ord(ch) <= 0xE01EF


def load_sentences(path: str | os.PathLike[str]) -> list[Sentence]:
    """Loads tests/data/test_sentences.tsv (id, category, text)."""
    raw = Path(path).read_bytes()
    if raw.startswith(b"\xef\xbb\xbf"):
        raise ValueError(f"{path}: BOM is not allowed")
    lines = raw.decode("utf-8").split("\n")
    sentences: list[Sentence] = []
    seen: set[str] = set()
    header_seen = False
    for i, line in enumerate(lines, start=1):
        if line.endswith("\r"):
            raise ValueError(f"{path}:{i}: CRLF line ending (use \\r escape)")
        if not line or line.startswith("#"):
            continue
        cols = line.split("\t")
        if not header_seen:
            if cols != ["id", "category", "text"]:
                raise ValueError(f"{path}:{i}: bad header {cols!r}")
            header_seen = True
            continue
        if len(cols) != 3:
            raise ValueError(f"{path}:{i}: expected 3 columns, got {len(cols)}")
        sid, cat, text = cols
        if not sid or not cat:
            raise ValueError(f"{path}:{i}: empty id or category")
        if sid in seen:
            raise ValueError(f"{path}:{i}: duplicate id {sid}")
        seen.add(sid)
        try:
            decoded = unescape_text(text)
        except ValueError as e:
            raise ValueError(f"{path}:{i}: {e}") from None
        sentences.append(Sentence(sid, cat, decoded, i))
    if not header_seen:
        raise ValueError(f"{path}: missing header")
    return sentences


@dataclasses.dataclass
class Unit:
    """One CLI input line."""

    uid: str
    sid: str
    category: str
    text: str


def build_units(sentences: Sequence[Sentence]) -> tuple[list[Unit], list[dict[str, Any]]]:
    units: list[Unit] = []
    skipped: list[dict[str, Any]] = []
    for s in sentences:
        if s.text == "":
            skipped.append(
                {"id": s.id, "category": s.category, "reason": "empty: the CLI skips empty lines"}
            )
            continue
        if "\n" in s.text:
            segs = s.text.split("\n")
            kept = [seg for seg in segs if seg != ""]
            dropped = len(segs) - len(kept)
            skipped.append(
                {
                    "id": s.id,
                    "category": s.category,
                    "reason": f"contains LF: split into {len(kept)} CLI line(s); {dropped} empty segment(s) dropped "
                    "(the whole multi-line text is only checked for pymecari errors)",
                }
            )
            for k, seg in enumerate(kept, start=1):
                units.append(Unit(f"{s.id}#{k}", s.id, s.category, seg))
            continue
        units.append(Unit(s.id, s.id, s.category, s.text))
    return units, skipped


# --------------------------------------------------------------------------
# Native backends
# --------------------------------------------------------------------------


class Backend:
    name = "?"

    def analyze(self, text: str) -> dict[str, Any]:
        raise NotImplementedError

    def analyze_corpus(self, text: str, output_format: str) -> str:
        raise NotImplementedError

    def split_moras(self, pron: str) -> list[str]:
        raise NotImplementedError

    def info(self) -> dict[str, Any]:
        return {}

    def build_info(self) -> dict[str, Any]:
        return {}

    def close(self) -> None:
        pass


class PymecariBackend(Backend):
    name = "pymecari._native"

    def __init__(self, model_bytes: bytes) -> None:
        from pymecari import _native  # type: ignore[import-not-found]

        self._mod = _native
        self._engine = _native.NativeEngine(model_bytes)

    def analyze(self, text: str) -> dict[str, Any]:
        return self._engine.analyze(text)

    def analyze_corpus(self, text: str, output_format: str) -> str:
        return self._engine.analyze_corpus(text, output_format)

    def split_moras(self, pron: str) -> list[str]:
        return list(self._mod.split_moras(pron))

    def info(self) -> dict[str, Any]:
        return self._engine.info()

    def build_info(self) -> dict[str, Any]:
        return self._mod.build_info()

    def close(self) -> None:
        self._engine.close()


class CtypesError(RuntimeError):
    pass


class CtypesBackend(Backend):
    """Direct ctypes binding following native/include/pymecari/mecari_capi.h."""

    name = "ctypes"

    def __init__(self, lib_path: str, model_bytes: bytes) -> None:
        lib = ctypes.CDLL(lib_path)
        c_char_pp = ctypes.POINTER(ctypes.c_void_p)
        lib.mecari_capi_abi_version.restype = ctypes.c_uint32
        lib.mecari_build_info.restype = ctypes.c_char_p
        lib.mecari_free.argtypes = [ctypes.c_void_p]
        lib.mecari_free.restype = None
        lib.mecari_engine_create.argtypes = [
            ctypes.c_char_p,
            ctypes.c_size_t,
            ctypes.c_uint64,
            ctypes.POINTER(ctypes.c_void_p),
            c_char_pp,
        ]
        lib.mecari_engine_create.restype = ctypes.c_int
        lib.mecari_engine_destroy.argtypes = [ctypes.c_void_p]
        lib.mecari_engine_destroy.restype = None
        out_sig = [ctypes.POINTER(ctypes.c_void_p), ctypes.POINTER(ctypes.c_size_t), c_char_pp]
        lib.mecari_engine_info_json.argtypes = [ctypes.c_void_p, *out_sig]
        lib.mecari_engine_info_json.restype = ctypes.c_int
        lib.mecari_engine_analyze_json.argtypes = [
            ctypes.c_void_p,
            ctypes.c_char_p,
            ctypes.c_size_t,
            *out_sig,
        ]
        lib.mecari_engine_analyze_json.restype = ctypes.c_int
        lib.mecari_engine_analyze_corpus.argtypes = [
            ctypes.c_void_p,
            ctypes.c_char_p,
            ctypes.c_size_t,
            ctypes.c_char_p,
            *out_sig,
        ]
        lib.mecari_engine_analyze_corpus.restype = ctypes.c_int
        lib.mecari_split_moras_json.argtypes = [ctypes.c_char_p, ctypes.c_size_t, *out_sig]
        lib.mecari_split_moras_json.restype = ctypes.c_int
        self._lib = lib
        engine = ctypes.c_void_p()
        err = ctypes.c_void_p()
        st = lib.mecari_engine_create(
            model_bytes, len(model_bytes), 0, ctypes.byref(engine), ctypes.byref(err)
        )
        if st != 0:
            raise CtypesError(f"mecari_engine_create failed ({st}): {self._take(err, None)}")
        self._engine = engine

    def _take(self, ptr: ctypes.c_void_p, length: ctypes.c_size_t | None) -> str:
        if not ptr.value:
            return ""
        try:
            if length is None:
                data = ctypes.string_at(ptr.value)
            else:
                data = ctypes.string_at(ptr.value, length.value)
            return data.decode("utf-8")
        finally:
            self._lib.mecari_free(ptr)

    def _call(self, fn: Callable[..., int], *args: Any) -> str:
        out = ctypes.c_void_p()
        out_len = ctypes.c_size_t()
        err = ctypes.c_void_p()
        st = fn(*args, ctypes.byref(out), ctypes.byref(out_len), ctypes.byref(err))
        if st != 0:
            msg = self._take(err, None)
            self._take(out, None)
            raise CtypesError(f"{fn.__name__} failed ({st}): {msg}")
        self._take(err, None)
        return self._take(out, out_len)

    def analyze(self, text: str) -> dict[str, Any]:
        b = text.encode("utf-8")
        return json.loads(self._call(self._lib.mecari_engine_analyze_json, self._engine, b, len(b)))

    def analyze_corpus(self, text: str, output_format: str) -> str:
        b = text.encode("utf-8")
        return self._call(
            self._lib.mecari_engine_analyze_corpus,
            self._engine,
            b,
            len(b),
            output_format.encode("ascii"),
        )

    def split_moras(self, pron: str) -> list[str]:
        b = pron.encode("utf-8")
        return json.loads(self._call(self._lib.mecari_split_moras_json, b, len(b)))

    def info(self) -> dict[str, Any]:
        return json.loads(self._call(self._lib.mecari_engine_info_json, self._engine))

    def build_info(self) -> dict[str, Any]:
        raw = self._lib.mecari_build_info()
        return json.loads(raw.decode("utf-8")) if raw else {}

    def close(self) -> None:
        if self._engine:
            self._lib.mecari_engine_destroy(self._engine)
            self._engine = ctypes.c_void_p()


def default_native_lib() -> Path:
    if sys.platform == "win32":
        name = "mecari_capi.dll"
    elif sys.platform == "darwin":
        name = "libmecari_capi.dylib"
    else:
        name = "libmecari_capi.so"
    return REPO_ROOT / "src" / "pymecari" / "_lib" / name


def make_backend(kind: str, native_lib: str | None, model_bytes: bytes) -> Backend:
    """kind: auto | pymecari | ctypes."""
    if native_lib:
        # pymecari._native honours this variable (python_api_contract.md).
        os.environ["PYMECARI_NATIVE_LIB"] = str(Path(native_lib).resolve())
    errors = []
    if kind in ("auto", "pymecari"):
        src = REPO_ROOT / "src"
        if str(src) not in sys.path:
            sys.path.insert(0, str(src))
        try:
            return PymecariBackend(model_bytes)
        except Exception as e:
            if kind == "pymecari":
                raise
            errors.append(f"pymecari._native: {type(e).__name__}: {e}")
    lib = native_lib or str(default_native_lib())
    try:
        return CtypesBackend(lib, model_bytes)
    except Exception as e:
        errors.append(f"ctypes({lib}): {type(e).__name__}: {e}")
        raise RuntimeError("no usable native backend:\n  " + "\n  ".join(errors)) from None


# --------------------------------------------------------------------------
# Official CLI
# --------------------------------------------------------------------------


@dataclasses.dataclass
class CliRun:
    outputs: dict[str, str]  # uid -> chunk (exact bytes decoded as UTF-8)
    errors: dict[str, str]  # uid -> error message
    invocations: int = 0
    commands: list[list[str]] = dataclasses.field(default_factory=list)


def split_mcorpus(out: str) -> list[str]:
    """One sentence per line; each chunk keeps its trailing LF."""
    if not out:
        return []
    parts = out.split("\n")
    if parts[-1] != "":
        raise ValueError("mcorpus output does not end with LF")
    return [p + "\n" for p in parts[:-1]]


def split_ltsv(out: str) -> list[str]:
    """Token lines followed by one blank line per sentence (an empty sentence is just a blank line)."""
    chunks: list[str] = []
    cur: list[str] = []
    if out and not out.endswith("\n"):
        raise ValueError("ltsv output does not end with LF")
    for line in out.split("\n")[:-1] if out else []:
        if line == "":
            chunks.append("".join(x + "\n" for x in cur) + "\n")
            cur = []
        else:
            cur.append(line)
    if cur:
        raise ValueError("ltsv output ends without a sentence terminator")
    return chunks


def _cli_env(cli: str) -> dict[str, str]:
    """Points Bazel's runfiles library at <cli>.runfiles (copied by build_native.py
    --with-cli). ICU finds its data through runfiles; without them the CLI crashes."""
    env = dict(os.environ)
    runfiles = Path(f"{cli}.runfiles")
    if runfiles.is_dir() and "RUNFILES_DIR" not in env:
        env["RUNFILES_DIR"] = str(runfiles.resolve())
    manifest = Path(f"{cli}.runfiles_manifest")
    if manifest.is_file() and "RUNFILES_MANIFEST_FILE" not in env:
        env["RUNFILES_MANIFEST_FILE"] = str(manifest.resolve())
    return env


def _run_cli_once(
    cli: str,
    model: str,
    fmt: str,
    texts: Sequence[str],
    workdir: Path,
    timeout: float,
    *,
    predict_accents: bool = True,
) -> tuple[int, str, str, list[str]]:
    fd, in_path = tempfile.mkstemp(prefix="in_", suffix=".txt", dir=workdir)
    with os.fdopen(fd, "wb") as f:
        f.write(b"".join(t.encode("utf-8") + b"\n" for t in texts))
    out_path = in_path[:-4] + "." + fmt
    cmd = [
        cli,
        f"--model={model}",
        f"--input={in_path}",
        "--input_format=plain",
        f"--predict_accents={'true' if predict_accents else 'false'}",
        f"--output={out_path}",
        f"--output_format={fmt}",
    ]
    try:
        p = subprocess.run(cmd, capture_output=True, timeout=timeout, env=_cli_env(cli))
        rc, stderr = p.returncode, p.stderr.decode("utf-8", "replace")
    except subprocess.TimeoutExpired:
        rc, stderr = -999, f"timeout after {timeout}s"
    out = ""
    if os.path.exists(out_path):
        out = Path(out_path).read_bytes().decode("utf-8", "surrogateescape")
        os.unlink(out_path)
    os.unlink(in_path)
    return rc, out, stderr, cmd


class CliUnusableError(RuntimeError):
    """The official CLI fails even on a trivial sentence (broken build or environment)."""


def preflight_cli(
    cli: str, model: str, timeout: float, *, predict_accents: bool = True
) -> None:
    """Runs the CLI once on a trivial sentence before the real comparison.

    run_cli() bisects a failing batch to isolate bad lines; if the CLI cannot run at
    all, that turns into ~2 invocations per line (hours). Fail fast instead.
    """
    with tempfile.TemporaryDirectory(prefix="mecari_cli_preflight_") as td:
        for fmt in ("mcorpus", "ltsv"):
            rc, out, stderr, cmd = _run_cli_once(
                cli,
                model,
                fmt,
                ["テスト"],
                Path(td),
                timeout,
                predict_accents=predict_accents,
            )
            if rc != 0 or not out.strip():
                raise CliUnusableError(
                    f"the official CLI fails on a trivial sentence ({fmt}): exit code {rc}\n"
                    f"command: {' '.join(cmd)}\n{stderr.strip()[-4000:]}"
                )


def run_cli(
    cli: str,
    model: str,
    fmt: str,
    units: Sequence[Unit],
    workdir: Path,
    timeout: float,
    *,
    predict_accents: bool = True,
) -> CliRun:
    """Runs the CLI once over all units; bisects on failure to isolate bad lines."""
    splitter = split_mcorpus if fmt == "mcorpus" else split_ltsv
    result = CliRun({}, {})

    def go(batch: Sequence[Unit]) -> None:
        if not batch:
            return
        rc, out, stderr, cmd = _run_cli_once(
            cli,
            model,
            fmt,
            [u.text for u in batch],
            workdir,
            timeout,
            predict_accents=predict_accents,
        )
        result.invocations += 1
        if len(result.commands) < 3:
            result.commands.append(cmd)
        err = None
        chunks: list[str] = []
        if rc != 0:
            err = f"exit code {rc}: {stderr.strip()[-2000:]}"
        else:
            try:
                chunks = splitter(out)
            except ValueError as e:
                err = f"cannot split output: {e}"
            else:
                if len(chunks) != len(batch):
                    err = f"expected {len(batch)} sentences, got {len(chunks)}"
        if err is None:
            for u, c in zip(batch, chunks):
                result.outputs[u.uid] = c
            return
        if len(batch) == 1:
            result.errors[batch[0].uid] = err
            return
        mid = len(batch) // 2
        go(batch[:mid])
        go(batch[mid:])

    go(list(units))
    return result


# --------------------------------------------------------------------------
# Parsing and structural comparison
# --------------------------------------------------------------------------


@dataclasses.dataclass(frozen=True)
class Part:
    pron: str
    has_accent: bool
    phrase_start: bool
    accent_type: int | None


@dataclasses.dataclass
class Tok:
    surface: str
    parts: list[Part]
    preceding_space: bool
    extra: dict[str, str] = dataclasses.field(default_factory=dict)
    orig: str | None = None  # JSON only: slice of the original (un-normalized) input


def parse_cli_part(raw: str, split_moras: Callable[[str], list[str]]) -> Part:
    has_accent = phrase_start = False
    s = raw
    if s.startswith("^"):
        has_accent = phrase_start = True
        s = s[1:]
    elif s.startswith(">"):
        has_accent = True
        s = s[1:]
    accent_type: int | None = None
    if has_accent:
        if "!" in s:
            i = s.index("!")
            accent_type = len(split_moras(s[:i])) if i else 0
            s = s[:i] + s[i + 1 :]
        else:
            accent_type = 0
    return Part(s, has_accent, phrase_start, accent_type)


def parse_cli_ltsv(chunk: str, split_moras: Callable[[str], list[str]]) -> list[Tok]:
    toks: list[Tok] = []
    for line in chunk.split("\n"):
        if not line:
            continue
        fields: dict[str, str] = {}
        for i, f in enumerate(line.split("\t")):
            k, sep, v = f.partition(":")
            if not sep:
                raise ValueError(f"bad LTSV field {f!r}")
            if i == 0 and k != "surface":
                raise ValueError(f"LTSV line does not start with surface: {line!r}")
            fields[k] = v
        prons = fields.pop("pron", None)
        parts = (
            [parse_cli_part(p, split_moras) for p in prons.split(" ")] if prons is not None else []
        )
        surface = fields.pop("surface")
        sp = fields.pop("has_preceding_space", "false") == "true"
        toks.append(Tok(surface, parts, sp, fields))
    return toks


def json_tokens(res: dict[str, Any]) -> list[Tok]:
    norm = res.get("normalized_text", "").encode("utf-8")
    toks: list[Tok] = []
    prev_end = 0
    for t in res.get("tokens", []):
        nb, ne = t.get("norm_byte_begin"), t.get("norm_byte_end")
        sp = False
        if isinstance(nb, int):
            sp = nb > prev_end and norm[prev_end:nb].strip() == b"" and len(norm[prev_end:nb]) > 0
            prev_end = ne if isinstance(ne, int) else prev_end
        parts = []
        for p in t.get("pron_parts", []):
            ha = bool(p.get("has_accent"))
            parts.append(
                Part(
                    p.get("pron", ""),
                    ha,
                    bool(p.get("phrase_start")) if ha else False,
                    p.get("accent_type") if ha else None,
                )
            )
        toks.append(Tok(t.get("normalized_surface", ""), parts, sp, orig=t.get("surface")))
    return toks


def mcorpus_prons(line: str) -> list[str]:
    """Pron groups (``{...}`` / ``(...)``) of one mcorpus line, unescaped, in order."""
    out: list[str] = []
    cur: list[str] | None = None
    close = ""
    i = 0
    while i < len(line):
        ch = line[i]
        if ch == "\\" and i + 1 < len(line):
            if cur is not None:
                cur.append(line[i + 1])
            i += 2
            continue
        if cur is None and ch in "{(":
            cur, close = [], "}" if ch == "{" else ")"
        elif cur is not None and ch == close:
            out.append("".join(cur))
            cur = None
        elif cur is not None:
            cur.append(ch)
        i += 1
    if cur is not None:
        raise ValueError(f"unterminated pron group in {line!r}")
    return out


def ltsv_to_mcorpus_prons(chunk: str) -> list[str]:
    """The pron groups an mcorpus line should contain, derived from the LTSV of the same
    sentence (SerializeMcorpusLine: no ``>`` markers, ``∅`` removed, ``*``/LITERAL and
    pron-less tokens unannotated)."""
    out: list[str] = []
    for line in chunk.split("\n"):
        if not line:
            continue
        fields = dict(f.partition(":")[::2] for f in line.split("\t"))
        pron = fields.get("pron")
        if pron is None or pron == "*" or fields.get("token_type") == "LITERAL":
            continue
        parts = [p[1:] if p.startswith(">") else p for p in pron.split(" ")]
        out.append(" ".join(parts).replace("∅", ""))
    return out


def reconstruct_text(toks: Sequence[Tok]) -> str:
    return "".join((" " if t.preceding_space else "") + t.surface for t in toks)


def compare_structure(
    cli: Sequence[Tok],
    py: Sequence[Tok],
    py_norm: str,
    *,
    compare_accents: bool = True,
) -> dict[str, bool | None]:
    """Structural comparison of CLI tokens and JSON tokens.

    ``tokenization`` allows one documented difference: the JSON API maps tokens back onto the
    original input, so CLI tokens that come from one indivisible normalization edit (e.g.
    "㈱" -> "(株)" gives CLI tokens "(", "株", ")") are one JSON token. Such a merge is
    accepted only when the JSON token's original surface differs from its normalized surface.
    ``tokenization_exact`` (informational) has no allowance.
    """
    r: dict[str, bool | None] = {}
    r["tokenization_exact"] = [t.surface for t in cli] == [t.surface for t in py]
    groups = _group_cli_tokens(cli, py)
    r["tokenization"] = groups is not None
    r["preceding_space"] = (
        [cli[g[0]].preceding_space for g in groups] == [t.preceding_space for t in py]
        if groups is not None
        else None
    )
    cp = [p for t in cli for p in t.parts]
    pp = [p for t in py for p in t.parts]
    r["pron"] = [p.pron for p in cp] == [p.pron for p in pp]
    if compare_accents:
        r["accent_nucleus"] = [(p.has_accent, p.accent_type) for p in cp] == [
            (p.has_accent, p.accent_type) for p in pp
        ]
        r["phrase_boundary"] = [p.phrase_start for p in cp] == [p.phrase_start for p in pp]
    else:
        # Tenji is pronunciation-only. Its contract is the plain corpus
        # output; pitch metrics are deliberately not fabricated or required.
        r["accent_nucleus"] = None
        r["phrase_boundary"] = None
    r["normalized_text"] = reconstruct_text(cli) == py_norm
    return r


def _group_cli_tokens(cli: Sequence[Tok], py: Sequence[Tok]) -> list[list[int]] | None:
    """Assigns consecutive CLI tokens to each JSON token, or returns None if impossible."""
    groups: list[list[int]] = []
    i = 0
    for t in py:
        if i >= len(cli):
            return None
        idx = [i]
        acc = cli[i].surface
        i += 1
        while acc != t.surface and i < len(cli) and len(acc) < len(t.surface):
            acc += (" " if cli[i].preceding_space else "") + cli[i].surface
            idx.append(i)
            i += 1
        if acc != t.surface:
            return None
        if len(idx) > 1 and (t.orig is None or t.orig == t.surface):
            return None  # merged although normalization did not change this span
        groups.append(idx)
    return groups if i == len(cli) else None


def render_toks(toks: Sequence[Tok]) -> str:
    out = []
    for t in toks:
        ps = " ".join(
            ("^" if p.phrase_start else (">" if p.has_accent else ""))
            + p.pron
            + (f"[{p.accent_type}]" if p.has_accent else "")
            for p in t.parts
        )
        out.append(("␣" if t.preceding_space else "") + f"{t.surface}/{ps}")
    return " | ".join(out)


def classify_byte_diff(a: str, b: str) -> str:
    if a.rstrip("\n") == b.rstrip("\n"):
        return "trailing_newline_only"
    if "".join(a.split()) == "".join(b.split()):
        return "whitespace_only"
    return "content"


def first_diff(a: str, b: str, ctx: int = 30) -> dict[str, Any]:
    i = 0
    n = min(len(a), len(b))
    while i < n and a[i] == b[i]:
        i += 1
    return {
        "index": i,
        "cli": a[max(0, i - ctx) : i + ctx],
        "pymecari": b[max(0, i - ctx) : i + ctx],
    }


# --------------------------------------------------------------------------
# Driver
# --------------------------------------------------------------------------


@dataclasses.dataclass
class CompareResult:
    meta: dict[str, Any]
    summary: dict[str, Any]
    units: list[dict[str, Any]]
    skipped: list[dict[str, Any]]
    extra_errors: list[dict[str, Any]]

    @property
    def ok(self) -> bool:
        return self.summary["all_match"]

    def to_json(self) -> dict[str, Any]:
        return {
            "meta": self.meta,
            "summary": self.summary,
            "skipped": self.skipped,
            "extra_errors": self.extra_errors,
            "units": self.units,
        }


def _sha256(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def run_compare(
    cli: str | None,
    model: str,
    input_path: str | os.PathLike[str] = DEFAULT_INPUT,
    *,
    native_lib: str | None = None,
    backend: str = "auto",
    timeout: float = 1800.0,
    threads: int = 8,
    categories: Iterable[str] | None = None,
    predict_accents: bool = True,
    compare_accents: bool = True,
    log: Callable[[str], None] = lambda s: print(s, file=sys.stderr),
) -> CompareResult:
    sentences = load_sentences(input_path)
    if categories:
        cats = set(categories)
        sentences = [s for s in sentences if s.category in cats]
    units, skipped = build_units(sentences)
    model_bytes = Path(model).read_bytes()
    be = make_backend(backend, native_lib, model_bytes)
    engine_info = be.info()
    build_info = be.build_info()
    # The Tenji JSON/web-demo path uses NormalizeTextOptions{for_braille=true}
    # so circled numbers and other braille-sensitive compatibility characters
    # are preserved.  mecari_analyze_main's plain corpus/LTSV path has no
    # for_braille flag and uses the ordinary normalization.  Detect this from
    # the loaded model capability, rather than from a filename supplied by a
    # caller. Its byte outputs remain directly comparable; JSON structural
    # normalization is not.
    is_tenji_model = engine_info.get("pron_type") == "tenji"
    log(f"[compare] backend={be.name} model={model} units={len(units)} skipped={len(skipped)}")
    if cli is not None:
        preflight_cli(
            cli, model, timeout=min(timeout, 300.0), predict_accents=predict_accents
        )
    try:
        with tempfile.TemporaryDirectory(prefix="mecari_cli_") as td:
            with concurrent.futures.ThreadPoolExecutor(max_workers=2 + threads) as pool:
                cli_futs = (
                    {
                        fmt: pool.submit(
                            run_cli,
                            cli,
                            model,
                            fmt,
                            units,
                            Path(td),
                            timeout,
                            predict_accents=predict_accents,
                        )
                        for fmt in ("mcorpus", "ltsv")
                    }
                    if cli is not None
                    else {}
                )

                def py_one(u: Unit) -> dict[str, Any]:
                    r: dict[str, Any] = {}
                    for key, fn in (
                        ("json", lambda: be.analyze(u.text)),
                        ("mcorpus", lambda: be.analyze_corpus(u.text, "mcorpus")),
                        ("ltsv", lambda: be.analyze_corpus(u.text, "ltsv")),
                    ):
                        try:
                            r[key] = fn()
                        except Exception as e:
                            r[key + "_error"] = f"{type(e).__name__}: {e}"
                    return r

                py_futs = [pool.submit(py_one, u) for u in units]
                # Texts with no CLI counterpart are still run through pymecari.
                extra_texts = [s for s in sentences if s.text == "" or "\n" in s.text]
                extra_futs = [
                    pool.submit(py_one, Unit(s.id, s.id, s.category, s.text)) for s in extra_texts
                ]
                py_res = [f.result() for f in py_futs]
                extra_res = [f.result() for f in extra_futs]
                cli_res = {fmt: f.result() for fmt, f in cli_futs.items()}
        if cli is None:
            # --self-check: no CLI; pymecari's own CLI-format output stands in for it, so the
            # byte metrics are not evaluated and the structural ones compare the two
            # pymecari code paths (PopulateAnalyzerResult vs. the JSON token extraction).
            for fmt in ("mcorpus", "ltsv"):
                cli_res[fmt] = CliRun(
                    {u.uid: r[fmt] for u, r in zip(units, py_res, strict=True) if fmt in r}, {}
                )
        extra_errors = []
        for s, r in zip(extra_texts, extra_res):
            errs = {k: v for k, v in r.items() if k.endswith("_error")}
            if errs:
                extra_errors.append(
                    {"id": s.id, "category": s.category, "text": escape_text(s.text), **errs}
                )

        unit_rows: list[dict[str, Any]] = []
        for u, pr in zip(units, py_res):
            row: dict[str, Any] = {
                "uid": u.uid,
                "id": u.sid,
                "category": u.category,
                "text": u.text,
            }
            m: dict[str, bool | None] = {}
            errors: dict[str, str] = {}
            details: dict[str, Any] = {}
            for fmt, metric in (("mcorpus", "mcorpus_bytes"), ("ltsv", "ltsv_bytes")):
                c = cli_res[fmt].outputs.get(u.uid)
                if u.uid in cli_res[fmt].errors:
                    errors[f"cli_{fmt}"] = cli_res[fmt].errors[u.uid]
                if fmt + "_error" in pr:
                    errors[f"pymecari_{fmt}"] = pr[fmt + "_error"]
                p = pr.get(fmt)
                if c is None or p is None or cli is None:
                    m[metric] = None  # not evaluated (see errors / --self-check)
                else:
                    m[metric] = c == p
                    if c != p:
                        details[metric] = {
                            "kind": classify_byte_diff(c, p),
                            "first_diff": first_diff(c, p),
                            "cli": c,
                            "pymecari": p,
                        }
            if "json_error" in pr:
                errors["pymecari_json"] = pr["json_error"]
            c_ltsv = cli_res["ltsv"].outputs.get(u.uid)
            if is_tenji_model:
                for k in STRUCT_METRICS:
                    m[k] = None
                details["structure"] = {
                    "skipped": "Tenji JSON uses braille-specific normalization; "
                    "official CLI corpus/LTSV has no equivalent flag"
                }
            elif c_ltsv is not None and "json" in pr:
                try:
                    ct = parse_cli_ltsv(c_ltsv, be.split_moras)
                    pt = json_tokens(pr["json"])
                    sm = compare_structure(
                        ct,
                        pt,
                        pr["json"].get("normalized_text", ""),
                        compare_accents=compare_accents,
                    )
                    m.update(sm)
                    if not all(v is not False for v in sm.values()):
                        details["structure"] = {
                            "cli_tokens": render_toks(ct),
                            "pymecari_tokens": render_toks(pt),
                            "cli_text": reconstruct_text(ct),
                            "pymecari_normalized_text": pr["json"].get("normalized_text", ""),
                        }
                except Exception as e:
                    errors["structure_parse"] = f"{type(e).__name__}: {e}"
                    for k in STRUCT_METRICS:
                        m[k] = None
            else:
                for k in STRUCT_METRICS:
                    m[k] = None
            if "mcorpus" in pr and "ltsv" in pr:
                try:
                    a = mcorpus_prons(pr["mcorpus"])
                    b = ltsv_to_mcorpus_prons(pr["ltsv"])
                    m["pymecari_mcorpus_vs_ltsv"] = a == b
                    if a != b:
                        details["pymecari_mcorpus_vs_ltsv"] = {"mcorpus": a, "ltsv": b}
                except Exception as e:
                    errors["self_parse"] = f"{type(e).__name__}: {e}"
                    m["pymecari_mcorpus_vs_ltsv"] = None
            else:
                m["pymecari_mcorpus_vs_ltsv"] = None
            row["metrics"] = m
            row["match"] = (
                all(v is not False for k, v in m.items() if k not in INFO_METRICS) and not errors
            )
            if errors:
                row["errors"] = errors
            if details:
                row["details"] = details
            unit_rows.append(row)

        summary = summarize(unit_rows, skipped, extra_errors)
        meta = {
            "timestamp": _dt.datetime.now(_dt.UTC).isoformat(timespec="seconds"),
            "cli": str(cli),
            "model": str(model),
            "model_sha256": _sha256(model),
            "input": str(input_path),
            "backend": be.name,
            "engine_info": engine_info,
            "json_structure_comparison": (
                "not_comparable_braille_normalization" if is_tenji_model else "comparable"
            ),
            "build_info": build_info,
            "python": sys.version.split()[0],
            "platform": platform.platform(),
            "cli_invocations": {fmt: r.invocations for fmt, r in cli_res.items()},
            "cli_commands": {fmt: r.commands[:1] for fmt, r in cli_res.items()},
            "num_sentences": len(sentences),
        }
        return CompareResult(meta, summary, unit_rows, skipped, extra_errors)
    finally:
        be.close()


def _struct_ok(r: dict[str, Any]) -> bool:
    return all(r["metrics"].get(k) is not False for k in STRUCT_METRICS)


def summarize(
    rows: Sequence[dict[str, Any]], skipped: Sequence[Any], extra_errors: Sequence[Any]
) -> dict[str, Any]:
    metrics: dict[str, dict[str, Any]] = {}
    for k in ALL_METRICS + INFO_METRICS:
        ev = [r for r in rows if r["metrics"].get(k) is not None]
        ok = sum(1 for r in ev if r["metrics"][k])
        metrics[k] = {"matched": ok, "evaluated": len(ev), "rate": (ok / len(ev)) if ev else None}
    struct_ev = [r for r in rows if r["metrics"].get("tokenization") is not None]
    struct_ok = sum(1 for r in struct_ev if _struct_ok(r))
    metrics["structure_all"] = {
        "matched": struct_ok,
        "evaluated": len(struct_ev),
        "rate": (struct_ok / len(struct_ev)) if struct_ev else None,
    }
    full = sum(1 for r in rows if r["match"])
    metrics["all"] = {
        "matched": full,
        "evaluated": len(rows),
        "rate": (full / len(rows)) if rows else None,
    }

    by_cat: dict[str, dict[str, list[int]]] = defaultdict(lambda: defaultdict(lambda: [0, 0]))
    for r in rows:
        c = by_cat[r["category"]]
        for k in ("mcorpus_bytes", "ltsv_bytes", "pymecari_mcorpus_vs_ltsv"):
            if r["metrics"].get(k) is not None:
                c[k][1] += 1
                c[k][0] += bool(r["metrics"][k])
        if r["metrics"].get("tokenization") is not None:
            c["structure_all"][1] += 1
            c["structure_all"][0] += _struct_ok(r)
        c["all"][1] += 1
        c["all"][0] += bool(r["match"])

    kinds: Counter[str] = Counter()
    for r in rows:
        for k, v in r["metrics"].items():
            if v is False:
                kind = f"info:{k}" if k in INFO_METRICS else k
                d = r.get("details", {}).get(k)
                if d and "kind" in d:
                    kind = f"{k}:{d['kind']}"
                kinds[kind] += 1
        for e in r.get("errors", {}):
            kinds[f"error:{e}"] += 1

    rows_by_sid: dict[str, bool] = {}
    for r in rows:
        rows_by_sid[r["id"]] = rows_by_sid.get(r["id"], True) and r["match"]
    all_match = all(r["match"] for r in rows) and not extra_errors
    return {
        "units": len(rows),
        "sentences_compared": len(rows_by_sid),
        "sentences_fully_matched": sum(rows_by_sid.values()),
        "skipped": len(skipped),
        "extra_errors": len(extra_errors),
        "metrics": metrics,
        "by_category": {
            c: {k: {"matched": v[0], "evaluated": v[1]} for k, v in d.items()}
            for c, d in sorted(by_cat.items())
        },
        "diff_kinds": dict(kinds.most_common()),
        "all_match": all_match,
    }


def _pct(m: dict[str, Any]) -> str:
    if not m["evaluated"]:
        return "-"
    return f"{m['matched']}/{m['evaluated']} ({100.0 * m['matched'] / m['evaluated']:.1f}%)"


def _md_code(s: str, limit: int = 1500) -> str:
    if len(s) > limit:
        s = s[:limit] + f"... (+{len(s) - limit} chars)"
    s = s.replace("```", "`\u200b``")
    return "```\n" + s + ("" if s.endswith("\n") else "\n") + "```\n"


def to_markdown(res: CompareResult, max_examples: int = 10) -> str:
    s = res.summary
    meta = res.meta
    out = [f"# Mecari CLI compatibility report: `{Path(meta['model']).name}`\n"]
    out.append(
        f"- time: {meta['timestamp']}\n- cli: `{meta['cli']}`\n- model: `{meta['model']}` (sha256 `{meta['model_sha256'][:16]}…`)\n"
        f"- input: `{meta['input']}` ({meta['num_sentences']} sentences -> {s['units']} CLI lines, {s['skipped']} skipped/split)\n"
        f"- backend: {meta['backend']}; engine: `{json.dumps(meta['engine_info'], ensure_ascii=False)}`\n"
        f"- native build: `{json.dumps(meta['build_info'], ensure_ascii=False)}`\n"
        f"- CLI invocations: {meta['cli_invocations']}\n"
        f"- overall: **{'ALL MATCH' if s['all_match'] else 'DIFFERENCES FOUND'}** "
        f"(sentences fully matched: {s['sentences_fully_matched']}/{s['sentences_compared']})\n"
    )
    out.append("\n## Match rate per metric (per CLI line)\n\n| metric | matched |\n|---|---|\n")
    for k, v in s["metrics"].items():
        out.append(f"| {k} | {_pct(v)} |\n")
    cat_cols = ("mcorpus_bytes", "ltsv_bytes", "structure_all", "pymecari_mcorpus_vs_ltsv", "all")
    out.append(
        "\n## Per category\n\n| category | "
        + " | ".join(cat_cols)
        + " |\n|---|"
        + "---|" * len(cat_cols)
        + "\n"
    )
    empty = {"matched": 0, "evaluated": 0}
    for c, d in s["by_category"].items():
        out.append(f"| {c} | " + " | ".join(_pct(d.get(k, empty)) for k in cat_cols) + " |\n")
    if s["diff_kinds"]:
        out.append("\n## Difference kinds\n\n| kind | lines |\n|---|---|\n")
        for k, v in s["diff_kinds"].items():
            out.append(f"| {k} | {v} |\n")
    if res.skipped:
        out.append("\n## Not compared as-is\n\n")
        for sk in res.skipped:
            out.append(f"- `{sk['id']}` ({sk['category']}): {sk['reason']}\n")
    if res.extra_errors:
        out.append("\n## pymecari errors on texts without a CLI counterpart\n\n")
        for e in res.extra_errors:
            out.append(
                f"- `{e['id']}`: {json.dumps({k: v for k, v in e.items() if k.endswith('_error')}, ensure_ascii=False)}\n"
            )

    merged = [
        r
        for r in res.units
        if r["metrics"].get("tokenization_exact") is False and r["metrics"].get("tokenization")
    ]
    if merged:
        out.append(
            "\n## Accepted differences: CLI tokens merged into one JSON token by normalization\n\n"
            "The JSON API maps tokens onto the original text, so CLI tokens produced from one "
            "indivisible normalization edit (e.g. `㈱` -> `(株)`) form one JSON token.\n"
        )
        for r in merged[:max_examples]:
            st = r.get("details", {}).get("structure", {})
            out.append(
                f"\n**`{r['uid']}`** ({r['category']}): `{escape_text(r['text'])[:200]}`\n\n"
            )
            out.append(
                _md_code(f"cli:      {st.get('cli_tokens')}\npymecari: {st.get('pymecari_tokens')}")
            )
    bad = [r for r in res.units if not r["match"]]
    if bad:
        out.append(f"\n## Examples (up to {max_examples} per kind)\n")
        groups: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for r in bad:
            for e in r.get("errors", {}):
                groups[f"error:{e}"].append(r)
            for k, v in r["metrics"].items():
                if v is False and k not in INFO_METRICS:
                    groups[k].append(r)
        for g, rs in groups.items():
            out.append(f"\n### {g} ({len(rs)})\n")
            for r in rs[:max_examples]:
                out.append(
                    f"\n**`{r['uid']}`** ({r['category']}): `{escape_text(r['text'])[:200]}`\n\n"
                )
                if g.startswith("error:"):
                    out.append(_md_code(r["errors"][g[6:]]))
                    continue
                d = r.get("details", {})
                if g in BYTE_METRICS and g in d:
                    dd = d[g]
                    out.append(
                        f"kind: `{dd['kind']}`, first diff at char {dd['first_diff']['index']}\n\n"
                    )
                    diff = difflib.unified_diff(
                        dd["cli"].splitlines(keepends=True),
                        dd["pymecari"].splitlines(keepends=True),
                        "cli",
                        "pymecari",
                        n=1,
                    )
                    out.append(_md_code("".join(diff) or repr((dd["cli"], dd["pymecari"]))))
                elif g in SELF_METRICS and g in d:
                    out.append(_md_code(f"mcorpus: {d[g]['mcorpus']}\nltsv:    {d[g]['ltsv']}"))
                elif "structure" in d:
                    st = d["structure"]
                    out.append(
                        _md_code(f"cli:      {st['cli_tokens']}\npymecari: {st['pymecari_tokens']}")
                    )
                    if g == "normalized_text":
                        out.append(
                            _md_code(
                                f"cli text:      {st['cli_text']!r}\npymecari norm: {st['pymecari_normalized_text']!r}"
                            )
                        )
    return "".join(out)


def main(argv: Sequence[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--cli", help="path to mecari_analyze_main (required unless --self-check)")
    ap.add_argument(
        "--self-check",
        action="store_true",
        help="no CLI: compare pymecari's CLI-format output with its JSON (byte metrics skipped)",
    )
    ap.add_argument("--model", required=True, help="model file (*.bin.xz or *.bin)")
    ap.add_argument("--input", default=str(DEFAULT_INPUT), help="test sentences TSV")
    ap.add_argument("--report", help="write a Markdown report here")
    ap.add_argument("--json", help="write a JSON report here")
    ap.add_argument(
        "--native-lib",
        help="native library path (sets PYMECARI_NATIVE_LIB; used by the ctypes fallback)",
    )
    ap.add_argument("--backend", choices=("auto", "pymecari", "ctypes"), default="auto")
    ap.add_argument("--max-examples", type=int, default=10)
    ap.add_argument("--category", action="append", help="only these categories (repeatable)")
    ap.add_argument("--threads", type=int, default=8)
    ap.add_argument("--timeout", type=float, default=1800.0, help="timeout per CLI invocation (s)")
    ap.add_argument(
        "--no-predict-accents",
        action="store_true",
        help="pass --predict_accents=false to the official CLI (for pronunciation-only models)",
    )
    ap.add_argument(
        "--no-accent-metrics",
        action="store_true",
        help="do not evaluate pitch-accent JSON metrics (for pronunciation-only models)",
    )
    ap.add_argument(
        "--allow-diff", action="store_true", help="exit 0 even if differences are found"
    )
    args = ap.parse_args(argv)

    if not args.cli and not args.self_check:
        ap.error("--cli is required (or use --self-check)")
    cli = None if args.self_check else args.cli
    checks = [(args.model, "--model"), (args.input, "--input")]
    if cli is not None:
        checks.insert(0, (cli, "--cli"))
    for p, what in checks:
        if not Path(p).is_file():
            print(f"error: {what} {p} not found", file=sys.stderr)
            return 2
    try:
        res = run_compare(
            cli,
            args.model,
            args.input,
            native_lib=args.native_lib,
            backend=args.backend,
            timeout=args.timeout,
            threads=args.threads,
            categories=args.category,
            predict_accents=not args.no_predict_accents,
            compare_accents=not args.no_accent_metrics,
        )
    except (RuntimeError, ValueError, OSError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    md = to_markdown(res, args.max_examples)
    if args.report:
        Path(args.report).write_text(md, encoding="utf-8")
    if args.json:
        Path(args.json).write_text(
            json.dumps(res.to_json(), ensure_ascii=False, indent=1), encoding="utf-8"
        )
    s = res.summary
    print(f"model: {Path(args.model).name}  units: {s['units']}  all_match: {s['all_match']}")
    for k, v in s["metrics"].items():
        print(f"  {k:16s} {_pct(v)}")
    if s["diff_kinds"]:
        print("  diff kinds: " + ", ".join(f"{k}={v}" for k, v in s["diff_kinds"].items()))
    if res.ok or args.allow_diff:
        return 0
    return 1


if __name__ == "__main__":
    sys.exit(main())
