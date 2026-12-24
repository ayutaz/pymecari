#!/usr/bin/env python3
"""Smoke test for an importable pymecari (installed wheel or source tree + built library).

Phases:
  online   models may be downloaded into PYMECARI_CACHE_DIR; full feature check
  offline  PYMECARI_OFFLINE=1 is expected; models must already be cached; same checks
  missing  PYMECARI_OFFLINE=1 with an empty cache: every entry point must raise ModelNotFoundError

With --require-site-packages the package and its native library must be loaded from
site-packages (not from a source checkout). Written against docs/design/python_api_contract.md.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import sysconfig
from collections.abc import Callable
from importlib.metadata import version
from pathlib import Path
from typing import NoReturn

import pymecari
from pymecari import ForeignToKanaConverter, PronAligner, TenjiConverter, _native, models
from pymecari.errors import ModelNotFoundError

# Keep this list in sync with ``pymecari.models`` through the public model
# registry, rather than repeating filenames here.  The installed-wheel smoke
# must exercise every released analyzer and every auxiliary artifact, including
# the separately namespaced Google Tenji whitespace model.
ANALYZER_MODELS = ("readings", "readings_pitch", "prons", "prons_pitch", "tenji")
AUXILIARY_MODELS = ("pron_aligner", "foreign_to_kana", "tenji_whitespace")

SENTENCES = [
    "今日は良い天気です。",
    "東京都に行きます",
    "箸と橋と端",
    "吾輩は猫である。名前はまだ無い。",
    "Mecariは2026年に公開されました。",
]


def fail(msg: str) -> NoReturn:
    print(f"::error title=smoke_installed::{msg}")
    raise SystemExit(1)


def check(cond: object, msg: str) -> None:
    if not cond:
        fail(msg)


def under(path: str | os.PathLike[str], roots: list[str]) -> bool:
    p = os.path.normcase(os.path.realpath(path))
    return any(p.startswith(os.path.normcase(os.path.realpath(r)) + os.sep) for r in roots)


def is_kana(s: str) -> bool:
    return all(("぀" <= ch <= "ヿ") or ch in "ー・ 　" for ch in s)


def location_checks(require_site_packages: bool) -> None:
    lib = _native.load_library()
    lib_path = getattr(lib, "_name", None)
    print(f"pymecari {getattr(pymecari, '__version__', '?')} from {pymecari.__file__}")
    print(f"native library: {lib_path}")
    print(f"abi_version: {_native.abi_version()}")
    info = _native.build_info()
    print(f"build_info: {json.dumps(info, ensure_ascii=False)}")
    if not (isinstance(lib_path, str) and Path(lib_path).is_file()):
        fail(f"native library path {lib_path!r} is not a file")
    assert isinstance(lib_path, str)
    if require_site_packages:
        installed = version("pymecari")
        check(pymecari.__version__ == installed, "Python version differs from wheel metadata")
        # Development wheels can omit the local Git suffix or reuse the
        # previous patch release's native build. RCs and releases must match.
        if ".dev" not in installed:
            check(
                info.get("pymecari_native_version") == installed,
                f"Native version differs from installed release {installed}",
            )
        roots = sorted({sysconfig.get_paths()["purelib"], sysconfig.get_paths()["platlib"]})
        check(
            under(pymecari.__file__, roots),
            f"pymecari.__file__ {pymecari.__file__} is not under {roots}",
        )
        check(under(lib_path, roots), f"native library {lib_path} is not under {roots}")
        check(
            not os.environ.get("PYMECARI_NATIVE_LIB"),
            "PYMECARI_NATIVE_LIB must not be set for this check",
        )


def ensure_release_models(*, offline: bool | None) -> None:
    """Resolve and integrity-check every model used by the installed smoke.

    Calling ``ensure_model`` directly is intentional: it verifies the cache
    layout, SHA-256 marker, and the raw ``.bin`` release format even for the
    auxiliary foreign-to-kana artifact, which is embedded in normal Mecari
    analysis models and has no standalone Analyzer constructor.
    """

    for name in (*ANALYZER_MODELS, *AUXILIARY_MODELS):
        path = models.ensure_model(name, offline=offline)
        check(path.is_file(), f"{name}: resolved model is not a file: {path}")
        check(models.is_cached(name), f"{name}: cached model has an unexpected size: {path}")
        print(f"model {name}: {path} ({path.stat().st_size} bytes)")


def _check_result(text: str, result: object, label: str) -> None:
    """Check the stable result/offset contract without assuming pitch fields."""

    check(getattr(result, "text", None) == text, f"{label}: result text differs from input")
    encoded = text.encode("utf-8")
    for token in getattr(result, "tokens", ()):
        check(
            text[token.start : token.end] == token.surface,
            f"{label}: token offsets {token.start}:{token.end} do not match {token.surface!r}",
        )
        check(
            encoded[token.byte_start : token.byte_end].decode("utf-8") == token.surface,
            f"{label}: byte offsets {token.byte_start}:{token.byte_end} "
            f"do not match {token.surface!r}",
        )


def feature_checks(*, offline: bool | None) -> None:
    ensure_release_models(offline=offline)

    r = pymecari.reading("今日は良い天気です。")
    print(f"reading: {r}")
    check(isinstance(r, str) and r and is_kana(r.replace("。", "")), f"unexpected reading {r!r}")

    p = pymecari.pronunciation("東京都に行きます")
    print(f"pronunciation: {p}")
    check(isinstance(p, str) and p, f"unexpected pronunciation {p!r}")

    phrases = pymecari.accent("箸と橋と端")
    print(f"accent: {[(a.pron, a.accent_type) for a in phrases]}")
    check(len(phrases) > 0, "accent() returned no phrases")
    for a in phrases:
        check(
            a.accent_type is None or isinstance(a.accent_type, int),
            f"bad accent_type {a.accent_type!r}",
        )

    ph = pymecari.g2p("こんにちは")
    print(f"g2p: {ph}")
    check(len(ph) > 0, "g2p() returned nothing")

    text = "東京駅で 吾輩は猫である"
    res = pymecari.analyze(text)
    _check_result(text, res, "analyze")
    json.loads(res.to_json())

    # Construct every official analysis model.  This catches stale model
    # names, ABI capability mismatches, and raw-model loading regressions that
    # a convenience reading() call alone would miss.
    for model_name in ANALYZER_MODELS:
        with pymecari.Analyzer(model_name, offline=offline) as an:
            model_result = an.analyze(SENTENCES[0])
            _check_result(SENTENCES[0], model_result, f"Analyzer({model_name})")
            print(f"Analyzer({model_name}): {an.model_info}")

    with pymecari.Analyzer("prons_pitch", offline=offline) as an:
        single = [an.analyze(s).to_dict() for s in SENTENCES]
        batch = [r.to_dict() for r in an.analyze_batch(SENTENCES * 4, num_threads=4)]
    check(len(batch) == len(SENTENCES) * 4, "analyze_batch returned the wrong number of results")
    check(batch[: len(SENTENCES)] == single, "analyze_batch results differ from analyze()")
    check(
        batch[len(SENTENCES) :] == single * 3, "analyze_batch is not deterministic across repeats"
    )
    print(f"batch: {len(batch)} results, consistent with analyze()")

    auxiliary_checks(offline=offline)


def auxiliary_checks(*, offline: bool | None) -> None:
    # Test standalone and embedded conversion separately.
    with ForeignToKanaConverter(offline=offline) as converter:
        check(converter.convert("hello") == [("hello", "はろー")], "standalone conversion failed")
    with pymecari.Analyzer("prons", offline=offline) as an:
        words = "emperor world"
        foreign = an.foreign_to_kana(words)
        check(len(foreign) == len(words.split()), f"foreign_to_kana returned {foreign!r}")
        check(all(isinstance(surface, str) for surface, _ in foreign), "bad foreign surfaces")
        print(f"foreign_to_kana: {foreign}")
    with PronAligner(offline=offline) as aligner:
        aligned = aligner.align("東京", "とうきょう")
        check(aligned.pairs, "PronAligner.align returned no pairs")
        check(aligner.to_pron("女王", "じょおう", for_tenji=True), "PronAligner.to_pron empty")
        print(f"pron_aligner: {aligned.pairs}")

    # Exercise the full Japanese -> Tenji path and the model-free reverse path.
    # The exact output is covered by the compatibility vectors; the installed
    # smoke checks the native capability and edit/Unicode contract.
    with TenjiConverter(offline=offline, use_pron_aligner=True) as converter:
        kana = converter.japanese_to_kana_for_tenji("東京の23区")
        braille = converter.japanese_to_tenji("東京の23区")
        back = converter.tenji_to_hiragana(braille.output)
        check(kana.output, "Tenji Japanese-to-kana returned empty output")
        check(
            braille.output and any("\u2800" <= c <= "\u28ff" for c in braille.output),
            "Tenji output has no braille cells",
        )
        check(back.output, "Tenji reverse conversion returned empty output")
        check(
            kana.edits and braille.edits and back.edits,
            "Tenji conversion did not return edit spans",
        )
        print(f"tenji: kana={kana.output!r}, braille={braille.output!r}, reverse={back.output!r}")


def missing_checks() -> None:
    check(os.environ.get("PYMECARI_OFFLINE") == "1", "phase 'missing' requires PYMECARI_OFFLINE=1")
    cache = Path(os.environ.get("PYMECARI_CACHE_DIR", ""))
    check(
        cache and not any(cache.rglob("*.bin*")),
        f"PYMECARI_CACHE_DIR {cache} must be set and contain no model",
    )
    calls: list[tuple[str, Callable[[], object]]] = [
        *(
            (f"ensure_model({name})", lambda name=name: models.ensure_model(name, offline=True))
            for name in (*ANALYZER_MODELS, *AUXILIARY_MODELS)
        ),
        ("reading", lambda: pymecari.reading("テスト")),
        ("analyze", lambda: pymecari.analyze("テスト")),
        ("Analyzer", lambda: pymecari.Analyzer("readings", offline=True)),
    ]
    for label, call in calls:
        try:
            call()
        except ModelNotFoundError as e:
            print(f"{label}: ModelNotFoundError as expected ({e})")
        else:
            fail(f"{label} did not raise ModelNotFoundError (PYMECARI_OFFLINE=1, empty cache)")
    check(
        not any(cache.rglob("*.bin*")),
        "a model file appeared in the cache although PYMECARI_OFFLINE=1",
    )


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--phase", choices=["online", "offline", "missing"], required=True)
    ap.add_argument("--require-site-packages", action="store_true")
    args = ap.parse_args()
    print(f"python {sys.version} on {sys.platform}; phase={args.phase}")
    if args.phase == "offline":
        check(
            os.environ.get("PYMECARI_OFFLINE") == "1", "phase 'offline' requires PYMECARI_OFFLINE=1"
        )
    location_checks(args.require_site_packages)
    if args.phase == "missing":
        missing_checks()
    else:
        feature_checks(offline=args.phase == "offline")
    print(f"smoke_installed ({args.phase}): OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
