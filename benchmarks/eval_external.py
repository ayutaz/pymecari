"""Score local, pinned Japanese reading and pronunciation references.

See docs/audit/v060.md for acquisition and metric definitions. No downloads.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import importlib.metadata
import json
import platform
from pathlib import Path

import _common as C
from rapidfuzz.distance import Levenshtein

SOURCES = {
    "hard": ("80fce7ec7f6641a23adb2d600742720e7ac8273afe38e7c557b6677551a07b59", 165, "prons"),
    "joyo": ("32a843f662c55f1876baf64f8dc3475cc7b777c576a8fea6b43a2343ff46e897", 13095, "prons"),
    "parakeet": (
        "95129d8850432d29b102badd0e72b55d538228b35a1d4c28ef2333374c1bc863",
        13536,
        "readings",
    ),
    "jvs": ("b637aa3cebf702f221321dd4b1c2b3a259e7f02fc42d1a7c3ce0a3228236d399", 3000, "prons"),
}


def load(name, path, *, categories=None):
    digest, expected, _ = SOURCES[name]
    payload = path.read_bytes()
    if name == "hard":
        payload = payload.replace(b"\r\n", b"\n")
    if hashlib.sha256(payload).hexdigest() != digest:
        raise ValueError("unexpected dataset hash")
    with path.open(encoding="utf-8-sig", newline="") as stream:
        if name == "hard":
            lines = (line for line in stream if not line.startswith("#"))
            entries = list(csv.DictReader(lines, delimiter="\t"))
            data = [(entry["text"], entry["pron"]) for entry in entries]
            if categories is not None:
                categories.extend(entry["category"] for entry in entries)
        elif name == "jvs":
            data = [(r["text"], r["kana"]) for r in csv.DictReader(stream)]
        else:
            keys = (
                ("text", "tagged_yomi")
                if name == "parakeet"
                else ("normalized_text", "normalized_pron")
            )
            data = [(r[keys[0]], r[keys[1]]) for r in map(json.loads, stream)]
    if len(data) != expected or any(not t or not C.kana_only(y) for t, y in data):
        raise ValueError("missing references")
    return data


def target_match(tagged, hypothesis):
    """Compare a marked kana span along one minimum edit alignment.

    Include insertions inside the span. Boundary insertions are assigned outside.
    This proxy measures local alignment, not the official challenge metric.
    """
    if tagged.count("<") != 1 or tagged.count(">") != 1:
        return None
    prefix, rest = tagged.split("<")
    if ">" not in rest:
        return None
    target, suffix = rest.split(">")
    begin = len(C.kana_only(prefix))
    end = begin + len(C.kana_only(target))
    if begin == end:
        return None
    ref = C.kana_only(prefix + target + suffix)
    for tag, i, _ in Levenshtein.editops(ref, hypothesis):
        if (begin < i < end) or (i == begin and tag != "insert"):
            return False
    return True


def mismatch_reasons(data, predictions):
    """Count edit patterns without changing the original scoring or labels."""
    counts = dict(
        strict_miss=0,
        target_ok_strict_miss=0,
        target_miss=0,
        only_particle_like_substitutions=0,
        only_long_vowel_substitutions=0,
    )
    particle_pairs = {"ワハ", "ハワ", "エヘ", "ヘエ", "ヲオ", "オヲ"}
    vowel_pairs = {s for c in "ウオイエ" for s in ("ー" + c, c + "ー")}
    for (_, tagged), raw in zip(data, predictions, strict=True):
        ref, hyp = C.kana_only(tagged), C.kana_only(raw)
        if ref == hyp:
            continue
        counts["strict_miss"] += 1
        matched = target_match(tagged, hyp)
        if matched is not None:
            counts["target_ok_strict_miss" if matched else "target_miss"] += 1
        ops = Levenshtein.editops(ref, hyp)
        if not all(tag == "replace" for tag, _, _ in ops):
            continue
        pairs = {ref[i] + hyp[j] for _, i, j in ops}
        counts["only_particle_like_substitutions"] += int(pairs <= particle_pairs)
        counts["only_long_vowel_substitutions"] += int(pairs <= vowel_pairs)
    return counts


def score(data, predictions):
    hits = loose = chars = errors = moras = mora_errors = empty = 0
    marked = correct = 0
    for (_, tagged), raw in zip(data, predictions, strict=True):
        ref, hyp = C.kana_only(tagged), C.kana_only(raw)
        empty += not hyp
        hits += ref == hyp
        loose += C.normalize_pron(ref, "loose") == C.normalize_pron(hyp, "loose")
        errors += Levenshtein.distance(ref, hyp)
        chars += len(ref)
        units = C.split_moras(ref)
        moras += len(units)
        mora_errors += Levenshtein.distance(units, C.split_moras(hyp))
        matched = target_match(tagged, hyp)
        if matched is not None:
            marked += 1
            correct += matched
    return dict(
        rows=len(data),
        nonempty=len(data) - empty,
        empty=empty,
        strict_hits=hits,
        loose_hits=loose,
        chars=chars,
        edits=errors,
        cer=errors / chars,
        moras=moras,
        mora_edits=mora_errors,
        mer=mora_errors / moras,
        marked=marked,
        target_hits=correct if marked else None,
    )


def main():  # noqa: PLR0912, PLR0915 - isolate optional benchmark engines
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--explain-edits", action="store_true")
    parser.add_argument("dataset", choices=SOURCES)
    parser.add_argument("file", type=Path)
    parser.add_argument("out", type=Path)
    parser.add_argument(
        "--engine",
        choices=[
            "pymecari",
            "pyopenjtalk",
            "pyopenjtalk-plus",
            "haqumei",
            "yomogi",
            "unidic-lite",
            "sudachi",
        ],
        default="pymecari",
    )
    args = parser.parse_args()
    digest, _, model = SOURCES[args.dataset]
    categories = []
    data = load(args.dataset, args.file, categories=categories)
    texts = [t for t, _ in data]
    settings = {}
    if args.engine == "pymecari":
        import pymecari  # noqa: PLC0415 - isolated backend or timed import

        version = pymecari.__version__
        with pymecari.Analyzer(model) as analyzer:
            predictions = analyzer.reading_batch(texts, num_threads=2)
    elif args.engine == "haqumei":
        if model == "readings":
            parser.error("g2k supplies pronunciation")
        from haqumei import Haqumei  # noqa: PLC0415 - isolated backend

        version = importlib.metadata.version(args.engine)
        h = Haqumei()
        predictions = [h.g2k(t) for t in texts]
    elif args.engine == "unidic-lite":
        import fugashi  # noqa: PLC0415 - optional engine
        import unidic_lite  # noqa: PLC0415 - optional engine

        version = importlib.metadata.version("unidic-lite")
        tagger = fugashi.Tagger(f'-d "{unidic_lite.DICDIR}"')
        field = "kana" if model == "readings" else "pron"
        predictions = [
            "".join(getattr(word.feature, field) or word.surface for word in tagger(t))
            for t in texts
        ]
        settings = {
            "dictionary": unidic_lite.VERSION,
            "fugashi": importlib.metadata.version("fugashi"),
            "field": field,
            "fallback": "surface",
        }
    elif args.engine == "sudachi":
        if model != "readings":
            parser.error("Sudachi supplies dictionary readings")
        from sudachipy import dictionary, tokenizer  # noqa: PLC0415 - optional engine

        version = importlib.metadata.version("sudachipy")
        reader = dictionary.Dictionary(dict="core").tokenizer()
        mode = tokenizer.Tokenizer.SplitMode.C
        predictions = ["".join(w.reading_form() for w in reader.tokenize(t, mode)) for t in texts]
        settings = {"mode": "C", "core": importlib.metadata.version("sudachidict-core")}
    elif args.engine == "yomogi":
        if model != "readings":
            parser.error("Yomogi provides readings")
        from yomogi import Yomogi  # noqa: PLC0415 - isolated backend

        version = importlib.metadata.version(args.engine)
        y = Yomogi()
        predictions = [y.read(t) for t in texts]
    else:
        if model == "readings":
            parser.error("pronunciation-only backend cannot supply orthographic readings")

        import pyopenjtalk  # noqa: PLC0415 - isolated backend or timed import

        version = importlib.metadata.version(args.engine)
        predictions = [pyopenjtalk.g2p(t, kana=True) for t in texts]
    result = dict(
        dataset=args.dataset,
        sha256=digest,
        engine=args.engine,
        version=version,
        python=platform.python_version(),
        os=platform.platform(),
        model=model,
        **({"settings": settings} if settings else {}),
        **score(data, predictions),
    )
    if args.explain_edits:
        result["edit_patterns"] = mismatch_reasons(data, predictions)
    if categories:
        groups = {}
        for category in sorted(set(categories)):
            indices = [i for i, c in enumerate(categories) if c == category]
            groups[category] = score([data[i] for i in indices], [predictions[i] for i in indices])
        result["categories"] = groups
    with args.out.open("x", encoding="utf-8") as stream:
        json.dump(result, stream, indent=2)
        stream.write("\n")
    print(result)


if __name__ == "__main__":
    main()
