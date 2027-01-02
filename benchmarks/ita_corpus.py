"""ITA corpus (mmorise/ita-corpus), downloaded at run time.

424 phoneme-balanced sentences (100 "emotion" + 324 "recitation") with katakana
pronunciations, released into the public domain (README of ita-corpus). Built from
public-domain texts and original sentences in 2021; it may or may not overlap with
Mecari's (unpublished) training data. The data is NOT redistributed in this repository.

Files used (pinned to a commit for reproducibility), one sentence per line:
  emotion_transcript_utf8.txt      ID:text,pronunciation
  recitation_transcript_utf8.txt   ID:text,pronunciation
No accent labels: only the pronunciation is evaluated.
"""

from __future__ import annotations

import hashlib
import urllib.request
from pathlib import Path
from typing import Any

if __package__:
    from . import _common as C
else:
    import _common as C

REPO = "mmorise/ita-corpus"
COMMIT = "994844bcac6925c900fd4ab45beab11b0b9ea7bd"  # main as of 2026-12-19
FILES = ("emotion_transcript_utf8.txt", "recitation_transcript_utf8.txt")
SOURCE_URL = f"https://github.com/{REPO}/tree/{COMMIT}"


def _download(dest_dir: Path) -> dict[str, str]:
    dest_dir.mkdir(parents=True, exist_ok=True)
    hashes = {}
    for name in FILES:
        dest = dest_dir / name
        if not dest.is_file():
            url = f"https://raw.githubusercontent.com/{REPO}/{COMMIT}/{name}"
            req = urllib.request.Request(url, headers={"User-Agent": "pymecari-benchmarks"})
            with urllib.request.urlopen(req, timeout=60) as r:
                data = r.read()
            tmp = dest.with_suffix(".part")
            tmp.write_bytes(data)
            tmp.replace(dest)
        hashes[name] = hashlib.sha256(dest.read_bytes()).hexdigest()
    return hashes


def parse(path: Path) -> list[dict[str, Any]]:
    items = []
    for line in path.read_text(encoding="utf-8-sig").splitlines():
        sid, sep, rest = line.partition(":")
        if not sep:
            continue
        text, sep, pron = rest.rpartition(",")
        if not sep or not text or not pron:
            continue
        items.append({"id": sid.strip(), "text": text.strip(), "pron": pron.strip(), "phrases": None})
    return items


def load(*, quick: bool = False) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    dest = C.DOWNLOAD_DIR / f"ita-corpus-{COMMIT[:12]}"
    hashes = _download(dest)
    items = [it for name in FILES for it in parse(dest / name)]
    if quick:
        items = items[:100]
    meta = {
        "title": "ITA コーパス（mmorise/ita-corpus、424 文）",
        "source": f"{SOURCE_URL}（emotion / recitation の transcript_utf8.txt の文と読み）。"
                  "実行時にダウンロード、リポジトリには含めない",
        "license": "パブリックドメイン（ita-corpus の README）",
        "commit": COMMIT,
        "sha256": hashes,
        "n": len(items),
        "n_accent": 0,
        "quick_subset": quick,
    }
    return items, meta
