"""JSUT basic5000 labels from sarulab-speech/jsut-label, downloaded at run time.

The data is NOT redistributed in this repository. License (LICENCE.txt of jsut-label):
text derived from Wikipedia (CC-BY-SA 3.0), the Tanaka corpus (CC-BY 2.0) and JSUT
(CC-BY-SA 4.0), with pronunciation information added. See docs/BENCHMARKS.md.

Files used (pinned to a commit for reproducibility):
  text_kana/basic5000.yaml   text_level2 (input text) and kana_level2 (hiragana pronunciation)
  e2e_symbol/katakana.yaml   katakana with prosodic symbols:
                             ^ $ sentence start/end, # accent phrase boundary, _ pause
                             (also a phrase boundary), [ rise, ] accent nucleus (high -> low), ? question
"""

from __future__ import annotations

import hashlib
import re
import urllib.request
from pathlib import Path
from typing import Any

if __package__:
    from . import _common as C
else:
    import _common as C

REPO = "sarulab-speech/jsut-label"
COMMIT = "1978271ca6212e1ea742da8f149160f5679e8971"  # master as of 2026-12-15 (last push 2021-09-02)
FILES = {
    "basic5000.yaml": "text_kana/basic5000.yaml",
    "katakana.yaml": "e2e_symbol/katakana.yaml",
}
SOURCE_URL = f"https://github.com/{REPO}/tree/{COMMIT}"
LICENSE_URL = f"https://github.com/{REPO}/blob/{COMMIT}/LICENCE.txt"


def _download(dest_dir: Path) -> dict[str, str]:
    dest_dir.mkdir(parents=True, exist_ok=True)
    hashes = {}
    for name, rel in FILES.items():
        dest = dest_dir / name
        if not dest.is_file():
            url = f"https://raw.githubusercontent.com/{REPO}/{COMMIT}/{rel}"
            req = urllib.request.Request(url, headers={"User-Agent": "pymecari-benchmarks"})
            with urllib.request.urlopen(req, timeout=60) as r:
                data = r.read()
            tmp = dest.with_suffix(".part")
            tmp.write_bytes(data)
            tmp.replace(dest)
        hashes[name] = hashlib.sha256(dest.read_bytes()).hexdigest()
    return hashes


def _parse_basic5000(path: Path) -> dict[str, dict[str, str]]:
    """Minimal parser for the two-level YAML (key: / '  field: value')."""
    out: dict[str, dict[str, str]] = {}
    cur: dict[str, str] | None = None
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        if not line.startswith(" ") and line.rstrip().endswith(":"):
            cur = out.setdefault(line.strip()[:-1], {})
        elif cur is not None and ":" in line:
            k, _, v = line.strip().partition(":")
            cur[k.strip()] = v.strip()
    return out


def _parse_e2e(path: Path) -> dict[str, str]:
    out = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        if ":" in line:
            k, _, v = line.partition(":")
            out[k.strip()] = v.strip()
    return out


_PHRASE_SPLIT = re.compile(r"[#_]")


def parse_prosody(sym: str) -> list[dict[str, Any]]:
    """'^モ[クヨ]ービ_テ[ーセンカ]イダンワ$' -> [{'moras': [...], 'accent': n}, ...]"""
    s = sym.strip().lstrip("^").rstrip("$").replace("?", "")
    phrases = []
    for chunk in _PHRASE_SPLIT.split(s):
        if not chunk:
            continue
        moras: list[str] = []
        accent = 0
        buf = ""
        for ch in chunk:
            if ch == "[":
                continue
            if ch == "]":
                accent = len(C.split_moras(C.kana_only(buf)))
                continue
            buf += ch
        moras = C.split_moras(C.kana_only(buf))
        if moras:
            phrases.append({"moras": moras, "accent": accent})
    return phrases


def load(*, quick: bool = False, local_dir: Path | None = None) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    if local_dir is not None:
        base = Path(local_dir)
        kana_path = base / FILES["basic5000.yaml"]
        e2e_path = base / FILES["katakana.yaml"]
        hashes = {n: hashlib.sha256(p.read_bytes()).hexdigest() for n, p in
                  (("basic5000.yaml", kana_path), ("katakana.yaml", e2e_path))}
    else:
        dest = C.DOWNLOAD_DIR / f"jsut-label-{COMMIT[:12]}"
        hashes = _download(dest)
        kana_path, e2e_path = dest / "basic5000.yaml", dest / "katakana.yaml"
    kana = _parse_basic5000(kana_path)
    e2e = _parse_e2e(e2e_path)
    items = []
    for sid in sorted(kana):
        rec = kana[sid]
        text = rec.get("text_level2") or rec.get("text_level1")
        pron = rec.get("kana_level2")
        if not text or not pron:
            continue
        phrases = parse_prosody(e2e[sid]) if sid in e2e else None
        items.append({"id": sid, "text": text, "pron": C.hira_to_kata(pron), "phrases": phrases})
    if quick:
        items = items[:500]
    meta = {
        "title": "JSUT basic5000（sarulab-speech/jsut-label）",
        "source": f"{SOURCE_URL}（text_kana/basic5000.yaml の text_level2 / kana_level2、"
                  "e2e_symbol/katakana.yaml の句境界・核）。実行時にダウンロード、リポジトリには含めない",
        "license": "CC-BY-SA 4.0 ほか（Wikipedia 由来 CC-BY-SA 3.0、田中コーパス由来 CC-BY 2.0）: " + LICENSE_URL,
        "commit": COMMIT,
        "sha256": hashes,
        "n": len(items),
        "n_accent": sum(1 for it in items if it["phrases"]),
        "quick_subset": quick,
    }
    return items, meta
