"""Deterministic synthetic corpus for large-scale throughput / memory benchmarks.

The corpus is built only from text written for this repository
(``tests/data/test_sentences.tsv``, ``benchmarks/data/hard_readings.tsv``) and
from templates below (numbers, dates, money, model numbers, English words,
symbols). No external data, so it can be regenerated anywhere and the same
``--seed`` / ``--n`` always gives the same bytes (the SHA-256 is printed and
recorded by the benchmarks as the corpus version).

Length mix (per output line): ~70 % one sentence, ~24 % 2-4 sentences joined,
~5 % 5-16 sentences joined, ~1 % a "long document" of 30-60 sentences.
Lines never contain LF/CR (one text per line), so the file can be streamed.

  python benchmarks/gen_corpus.py --n 1000000 --out benchmarks/data/generated/synth-1m.txt

CORPUS_VERSION changes whenever the generator's output for a given seed
changes.
"""

from __future__ import annotations

import argparse
import hashlib
import random
import sys
from collections.abc import Iterator
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

from compare_with_cli import load_sentences  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _common as C  # noqa: E402

CORPUS_VERSION = "synth-v1"

_SURNAMES = ["佐藤", "鈴木", "高橋", "田中", "伊藤", "渡辺", "山本", "中村", "小林", "加藤", "東海林", "四月一日"]
_GIVEN = ["太郎", "花子", "翔太", "陽菜", "健一", "美咲", "大輔", "結衣", "和泉", "一二三"]
_PLACES = ["東京", "大阪", "京都", "札幌", "那覇", "博多", "仙台", "名古屋", "神戸", "横浜", "八王子", "御徒町", "日暮里"]
_ITEMS = ["パソコン", "スマートフォン", "コーヒー", "新幹線の切符", "本", "傘", "自転車", "冷蔵庫", "腕時計", "ノート"]
_UNITS = ["個", "本", "枚", "匹", "台", "冊", "回", "人", "階", "杯"]
_ENGLISH = ["Google", "Python", "GitHub", "Wi-Fi", "USB-C", "AI", "CPU", "OpenAI", "iPhone", "PDF", "HTTP/2", "C++"]
_SYMBOLS = ["！", "？", "…", "※", "→", "（注）", "「", "」", "・", "★", "〜", "：", "%", "＆"]


def _num(rng: random.Random) -> str:
    kind = rng.random()
    if kind < 0.4:
        return str(rng.randint(0, 99))
    if kind < 0.7:
        return f"{rng.randint(100, 99_999):,}"
    if kind < 0.85:
        return f"{rng.randint(0, 999)}.{rng.randint(0, 99)}"
    return str(rng.randint(100_000, 9_999_999_999))


def _template(rng: random.Random) -> str:
    t = rng.randrange(12)
    sur, given, place = rng.choice(_SURNAMES), rng.choice(_GIVEN), rng.choice(_PLACES)
    item, unit, eng = rng.choice(_ITEMS), rng.choice(_UNITS), rng.choice(_ENGLISH)
    if t == 0:
        return f"{sur}{given}さんは{rng.randint(1990, 2030)}年{rng.randint(1, 12)}月{rng.randint(1, 28)}日に{place}へ行った。"
    if t == 1:
        return f"{item}を{_num(rng)}円で{rng.randint(1, 30)}{unit}買いました。"
    if t == 2:
        return f"午前{rng.randint(0, 11)}時{rng.randint(0, 59)}分に{place}駅で待ち合わせ。"
    if t == 3:
        return f"型番{rng.choice('ABCDXYZ')}{rng.choice('ABCDXYZ')}-{rng.randint(100, 9999)}の{eng}対応モデル。"
    if t == 4:
        return f"気温は{rng.randint(-10, 40)}度、湿度は{rng.randint(0, 100)}%です{rng.choice(_SYMBOLS)}"
    if t == 5:
        return f"{eng}の{eng}を使って{_num(rng)}件のデータを処理した。"
    if t == 6:
        return f"電話番号は0{rng.randint(10, 99)}-{rng.randint(100, 9999)}-{rng.randint(1000, 9999)}です。"
    if t == 7:
        return f"第{rng.randint(1, 120)}回{place}大会で{sur}選手が{rng.randint(1, 10)}位に入った。"
    if t == 8:
        return f"{place}から{rng.choice(_PLACES)}まで{_num(rng)}km、約{rng.randint(1, 12)}時間かかる。"
    if t == 9:
        return f"価格は¥{rng.randint(100, 999_999):,}（税込）、送料{rng.randint(0, 2000)}円。"
    if t == 10:
        return f"{sur}：「{rng.choice(_SYMBOLS)}{item}が{rng.randint(1, 99)}{unit}ある」"
    return f"{rng.randint(1, 12)}/{rng.randint(1, 28)}（{rng.choice('月火水木金土日')}）{rng.randint(9, 20)}:{rng.randint(0, 59):02d}〜 {eng}勉強会@{place}"


def _base_pool() -> list[str]:
    pool: list[str] = []
    for s in load_sentences(ROOT / "tests" / "data" / "test_sentences.tsv"):
        if s.text and "\n" not in s.text and "\r" not in s.text:
            pool.append(s.text)
    pool.extend(r["text"] for r in C.load_hard_readings())
    return pool


def generate(n: int, seed: int = 0) -> Iterator[str]:
    rng = random.Random(seed)
    pool = _base_pool()

    def one() -> str:
        return rng.choice(pool) if rng.random() < 0.6 else _template(rng)

    for _ in range(n):
        r = rng.random()
        if r < 0.70:
            k = 1
        elif r < 0.94:
            k = rng.randint(2, 4)
        elif r < 0.99:
            k = rng.randint(5, 16)
        else:
            k = rng.randint(30, 60)
        yield "".join(one() for _ in range(k))


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--n", type=int, required=True, help="number of lines")
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--out", type=Path, required=True)
    args = ap.parse_args()
    args.out.parent.mkdir(parents=True, exist_ok=True)
    h = hashlib.sha256()
    chars = 0
    with open(args.out, "w", encoding="utf-8", newline="\n") as f:
        for line in generate(args.n, args.seed):
            data = line + "\n"
            f.write(data)
            h.update(data.encode("utf-8"))
            chars += len(line)
    print(f"{CORPUS_VERSION} seed={args.seed} n={args.n} chars={chars} sha256={h.hexdigest()} -> {args.out}")


if __name__ == "__main__":
    main()
