"""Golden outputs: the expected analysis of tests/data/test_sentences.tsv per model.

Shared by ``tests/integration/test_golden_outputs.py`` (compares) and
``scripts/update_golden.py`` (regenerates). It only uses the standard library and the
installed ``pymecari`` package, because the install test runs it from a checkout that
has ``tests/`` but no ``src/`` or ``scripts/`` (see tests/data/README.md).

Files (``tests/data/golden/``):

``meta.json``
    Format version, model release and SHA256 per model, and where the files were
    generated (platform, ``mecari_build_info()``).
``<model>.jsonl``
    One JSON object per sentence, in TSV order::

        {"id": ..., "text": ...,
         "mcorpus": <analyze_corpus(text, "mcorpus"), the official CLI format>,
         "normalized_text": ...,   # only when it differs from "text"
         "tokens": ["<surface>\t<part>\t<part>...", ...]}

    One string per token of ``analyze()``: the surface, then each pron part as
    ``[^]<pron>[:<accent_type>]``. ``^`` marks ``phrase_start``; ``:<accent_type>`` is
    present when ``has_accent`` is true (``:0`` = no fall inside the part). A part with
    ``has_accent`` false but an ``accent_type`` (never expected) is written
    ``<pron>:no-accent:<accent_type>`` so that it still shows up as a difference.
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterable
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from pymecari import Analyzer
    from pymecari.types import AnalysisResult, PronPart

FORMAT_VERSION = 1
DATA_DIR = Path(__file__).resolve().parents[1] / "data"
SENTENCES_TSV = DATA_DIR / "test_sentences.tsv"
GOLDEN_DIR = DATA_DIR / "golden"
META_PATH = GOLDEN_DIR / "meta.json"
REGENERATE_HINT = (
    "If the change is intended (e.g. a new upstream SHA or model release) and the new "
    "output was checked against the official CLI on Linux x86_64, regenerate with "
    "`python scripts/update_golden.py` (see tests/data/README.md)."
)

# --------------------------------------------------------------------------- TSV


_ESCAPE_RE = re.compile(r"\\(u\{([0-9A-Fa-f]{1,6})\}|.)", re.DOTALL)
_SIMPLE_ESCAPES = {"\\": "\\", "n": "\n", "r": "\r", "t": "\t"}


def _unescape(s: str) -> str:
    """The text column escapes of tests/data/README.md.

    A copy of ``unescape_text()`` in scripts/compare_with_cli.py (not importable from
    the install test). The golden files hold the text decoded by that canonical
    loader, so the consistency test catches any divergence between the two.
    """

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

    n = len(s) - len(s.rstrip("\\"))
    if n % 2 == 1:
        raise ValueError("dangling backslash at end of text")
    return _ESCAPE_RE.sub(repl, s)


def load_sentences(path: Path = SENTENCES_TSV) -> list[tuple[str, str]]:
    """``[(id, text), ...]`` from the sentence TSV (header and comments skipped)."""
    out: list[tuple[str, str]] = []
    header_seen = False
    for i, line in enumerate(path.read_bytes().decode("utf-8").split("\n"), start=1):
        if line.endswith("\r"):
            raise ValueError(f"{path}:{i}: CRLF line ending")
        if not line or line.startswith("#"):
            continue
        cols = line.split("\t")
        if not header_seen:
            header_seen = True
            continue
        if len(cols) != 3:
            raise ValueError(f"{path}:{i}: expected 3 columns, got {len(cols)}")
        out.append((cols[0], _unescape(cols[2])))
    return out


# --------------------------------------------------------------------------- records


def encode_part(part: PronPart) -> str:
    s = ("^" if part.phrase_start else "") + part.pron
    if part.has_accent:
        return f"{s}:{part.accent_type}"
    if part.accent_type is not None:
        return f"{s}:no-accent:{part.accent_type}"
    return s


def summarize(result: AnalysisResult) -> dict[str, Any]:
    """The compared subset of ``analyze()``: normalized text, surfaces and pron parts."""
    out: dict[str, Any] = {}
    if result.normalized_text != result.text:
        out["normalized_text"] = result.normalized_text
    out["tokens"] = [
        "\t".join([t.surface, *(encode_part(p) for p in t.pron_parts)]) for t in result.tokens
    ]
    return out


def mcorpus(analyzer: Analyzer, text: str) -> str:
    """``analyze_corpus(text, "mcorpus")`` of the analyzer's native engine."""
    engine: Any = analyzer._engine
    assert engine is not None, "the analyzer is closed"
    return str(engine.analyze_corpus(text, "mcorpus"))


def make_record(analyzer: Analyzer, sid: str, text: str) -> dict[str, Any]:
    return {
        "id": sid,
        "text": text,
        "mcorpus": mcorpus(analyzer, text),
        **summarize(analyzer.analyze(text)),
    }


def golden_path(model: str) -> Path:
    return GOLDEN_DIR / f"{model}.jsonl"


def dump_records(records: Iterable[dict[str, Any]]) -> str:
    return "".join(json.dumps(r, ensure_ascii=False, separators=(",", ":")) + "\n" for r in records)


def load_records(model: str) -> list[dict[str, Any]]:
    text = golden_path(model).read_bytes().decode("utf-8")
    return [json.loads(line) for line in text.split("\n") if line]


def load_meta() -> dict[str, Any]:
    meta: dict[str, Any] = json.loads(META_PATH.read_bytes().decode("utf-8"))
    return meta


# --------------------------------------------------------------------------- diffs


def _first_diff(a: str, b: str) -> int:
    n = min(len(a), len(b))
    return next((i for i in range(n) if a[i] != b[i]), n)


def describe_str_diff(expected: str, actual: str, context: int = 40) -> str:
    """Where two strings first differ, with some context on both sides."""
    i = _first_diff(expected, actual)
    lo = max(0, i - context)
    prefix = "..." if lo else ""
    return (
        f"first difference at char {i}:\n"
        f"      expected: {prefix}{expected[lo : i + context]!r}\n"
        f"      actual:   {prefix}{actual[lo : i + context]!r}"
    )


def _describe_mcorpus(expected: str, actual: str) -> str:
    exp_lines, act_lines = expected.split("\n"), actual.split("\n")
    for n, (e, a) in enumerate(zip(exp_lines, act_lines, strict=False), start=1):
        if e != a:
            where = f" (line {n})" if len(exp_lines) > 2 or len(act_lines) > 2 else ""
            return f"mcorpus differs{where}, " + describe_str_diff(e, a)
    return f"mcorpus line count differs: expected {len(exp_lines)}, got {len(act_lines)}"


def _describe_tokens(expected: list[Any], actual: list[Any]) -> str:
    bad = [i for i, (e, a) in enumerate(zip(expected, actual, strict=False)) if e != a]
    lines = []
    if len(expected) != len(actual):
        lines.append(f"token count differs: expected {len(expected)}, got {len(actual)}")
    if bad:
        i = bad[0]
        lines.append(
            f"{len(bad)} token(s) differ, first token[{i}]:\n"
            f"      expected: {json.dumps(expected[i], ensure_ascii=False)}\n"
            f"      actual:   {json.dumps(actual[i], ensure_ascii=False)}"
        )
    elif len(expected) != len(actual):
        n = min(len(expected), len(actual))
        extra = expected[n:] or actual[n:]
        lines.append(f"      extra tokens: {json.dumps(extra[:5], ensure_ascii=False)}")
    return "\n    ".join(lines)


def describe_record_diff(expected: dict[str, Any], actual: dict[str, Any]) -> list[str]:
    """Human-readable differences between two records (empty when they are equal)."""
    out = []
    if expected["mcorpus"] != actual["mcorpus"]:
        out.append(_describe_mcorpus(expected["mcorpus"], actual["mcorpus"]))
    exp_norm = expected.get("normalized_text", expected["text"])
    act_norm = actual.get("normalized_text", actual["text"])
    if exp_norm != act_norm:
        out.append("normalized_text differs, " + describe_str_diff(exp_norm, act_norm))
    if expected["tokens"] != actual["tokens"]:
        out.append(_describe_tokens(expected["tokens"], actual["tokens"]))
    return out
