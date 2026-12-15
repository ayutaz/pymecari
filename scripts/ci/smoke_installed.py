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
from pathlib import Path
from typing import NoReturn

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
    import pymecari
    from pymecari import _native

    lib = _native.load_library()
    lib_path = getattr(lib, "_name", None)
    print(f"pymecari {getattr(pymecari, '__version__', '?')} from {pymecari.__file__}")
    print(f"native library: {lib_path}")
    print(f"abi_version: {_native.abi_version()}")
    print(f"build_info: {json.dumps(_native.build_info(), ensure_ascii=False)}")
    if not (isinstance(lib_path, str) and Path(lib_path).is_file()):
        fail(f"native library path {lib_path!r} is not a file")
    assert isinstance(lib_path, str)
    if require_site_packages:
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


def feature_checks() -> None:
    import pymecari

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
    check(res.text == text, "AnalysisResult.text differs from the input")
    for t in res.tokens:
        check(
            text[t.start : t.end] == t.surface,
            f"token offsets {t.start}:{t.end} do not match {t.surface!r}",
        )
        b = text.encode("utf-8")
        check(
            b[t.byte_start : t.byte_end].decode("utf-8") == t.surface,
            f"byte offsets {t.byte_start}:{t.byte_end} do not match {t.surface!r}",
        )
    json.loads(res.to_json())

    with pymecari.Analyzer("prons_pitch") as an:
        single = [an.analyze(s).to_dict() for s in SENTENCES]
        batch = [r.to_dict() for r in an.analyze_batch(SENTENCES * 4, num_threads=4)]
    check(len(batch) == len(SENTENCES) * 4, "analyze_batch returned the wrong number of results")
    check(batch[: len(SENTENCES)] == single, "analyze_batch results differ from analyze()")
    check(
        batch[len(SENTENCES) :] == single * 3, "analyze_batch is not deterministic across repeats"
    )
    print(f"batch: {len(batch)} results, consistent with analyze()")


def missing_checks() -> None:
    import pymecari
    from pymecari.errors import ModelNotFoundError

    check(os.environ.get("PYMECARI_OFFLINE") == "1", "phase 'missing' requires PYMECARI_OFFLINE=1")
    cache = Path(os.environ.get("PYMECARI_CACHE_DIR", ""))
    check(
        cache and not any(cache.rglob("*.bin*")),
        f"PYMECARI_CACHE_DIR {cache} must be set and contain no model",
    )
    calls: list[tuple[str, Callable[[], object]]] = [
        ("reading", lambda: pymecari.reading("テスト")),
        ("analyze", lambda: pymecari.analyze("テスト")),
        ("Analyzer", lambda: pymecari.Analyzer("readings")),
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
        feature_checks()
    print(f"smoke_installed ({args.phase}): OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
