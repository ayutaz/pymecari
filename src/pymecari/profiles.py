"""Explicit, editable reading profiles. No changes to default inference."""

from __future__ import annotations

# ruff: noqa: PLR2004  # Japanese counters and calendar ranges
import calendar
import csv
import re
from collections.abc import Iterable, Iterator
from dataclasses import asdict, replace
from pathlib import Path
from typing import Any

from ._context import ContextDictionary, ContextRule, _fold

_DIGITS = ["ぜろ", "いち", "に", "さん", "よん", "ご", "ろく", "なな", "はち", "きゅう"]
_UNITS = {
    "円": "えん",
    "ドル": "どる",
    "ユーロ": "ゆーろ",
    "人": "にん",
    "分": "ふん",
    "本": "ほん",
    "匹": "ひき",
    "杯": "はい",
    "個": "こ",
    "冊": "さつ",
    "枚": "まい",
    "回": "かい",
    "台": "だい",
    "歳": "さい",
    "件": "けん",
    "年": "ねん",
    "日": "にち",
    "月": "がつ",
    "時": "じ",
    "秒": "びょう",
    "度": "ど",
    "%": "ぱーせんと",
    "kg": "きろぐらむ",
    "g": "ぐらむ",
    "km": "きろめーとる",
    "cm": "せんちめーとる",
    "mm": "みりめーとる",
    "m": "めーとる",
    "ml": "みりりっとる",
    "L": "りっとる",
    "GB": "ぎがばいと",
    "MB": "めがばいと",
    "GHz": "ぎがへるつ",
    "MHz": "めがへるつ",
    "Hz": "へるつ",
    "kHz": "きろへるつ",
    "TB": "てらばいと",
    "KB": "きろばいと",
    "Mbps": "めがびーぴーえす",
    "Gbps": "ぎがびーぴーえす",
    "kbps": "きろびーぴーえす",
    "銭": "せん",
    "ポンド": "ぽんど",
    "元": "げん",
    "ウォン": "うぉん",
    "週間": "しゅうかん",
    "時間": "じかん",
    "日間": "にちかん",
    "か月": "かげつ",
    "ヶ月": "かげつ",
    "階": "かい",
    "足": "そく",
    "着": "ちゃく",
    "頭": "とう",
    "箱": "はこ",
}
_DAYS = [
    "零",
    "ついたち",
    "ふつか",
    "みっか",
    "よっか",
    "いつか",
    "むいか",
    "なのか",
    "ようか",
    "ここのか",
    "とおか",
]
_DATE = re.compile(r"(?:(\d{1,4})年)?(\d{1,2})月(\d{1,2})日")
_TIME = re.compile(r"(\d{1,2})(?:時|:)(\d{1,2})(?:分)?")
_AMOUNT = re.compile(
    r"([0-9]{1,3}(?:,[0-9]{3}){1,4}|[0-9]{1,16})(\.[0-9]{1,12})?("
    + "|".join(sorted(_UNITS, key=len, reverse=True))
    + ")"
)
_ERA = re.compile(r"(令和|平成|昭和)(元|[0-9]{1,2})年(?:([0-9]{1,2})月([0-9]{1,2})日)?")
_ERAS = {
    "昭和": ("しょうわ", (1926, 12, 25), (1989, 1, 7)),
    "平成": ("へいせい", (1989, 1, 8), (2019, 4, 30)),
    "令和": ("れいわ", (2019, 5, 1), None),
}
_DURATION = re.compile(r"1日中")
_SIGNED = re.compile(r"([+−-])([0-9]+(?:\.[0-9]+)?)(度|%|円)")
_RANGE = re.compile(r"([0-9]+)[~〜]([0-9]+)(度|%|円|人|本|個|時|歳|日)")
_SPANS = re.compile(
    r"(?<![a-zA-Z0-9.,:+−-])(?:"
    + "|".join(p.pattern for p in (_ERA, _DURATION, _SIGNED, _RANGE, _DATE, _TIME, _AMOUNT))
    + r")(?![a-zA-Z0-9.:])"
)
# Mecari models can occasionally read the particle ``は`` as ``ハ`` when a
# following number is spelled out in kana.  This is intentionally an opt-in,
# source-derived rule.  The whole following kana span is retained as literal
# context, so it cannot rewrite unrelated occurrences of ``は`` in another
# sentence.
_KANA_NUMBER_HEAD = (
    "ぜろ|れい|いち|さん|よん|ご|ろく|なな|しち|はち|きゅう|じゅう|ひゃく|せん|まん|おく|"
    "ちょう|ろっぴゃく"
)
_KANA_NUMBER_AFTER_PARTICLE = re.compile(
    r"は(?P<separator>[、,、\u3000 ]*)(?P<right>(?:" + _KANA_NUMBER_HEAD + r")[ぁ-んー]*)"
)


def _integer(value: int) -> str:
    if not value:
        return _DIGITS[0]
    chunks = []
    for scale in ("", "まん", "おく", "ちょう"):
        value, group = divmod(value, 10000)
        if not group:
            continue
        digits = ""
        for factor, unit in ((1000, "せん"), (100, "ひゃく"), (10, "じゅう"), (1, "")):
            n, group = divmod(group, factor)
            if n:
                digits += {
                    300: "さんびゃく",
                    600: "ろっぴゃく",
                    800: "はっぴゃく",
                    3000: "さんぜん",
                    8000: "はっせん",
                }.get(n * factor, ("" if n == 1 and factor != 1 else _DIGITS[n]) + unit)
        chunks.append(digits + scale)
    return "".join(reversed(chunks))


def _day(n: int, stem: str) -> str:

    if 0 < n < len(_DAYS):
        return _DAYS[n]
    return {
        17: "じゅうしちにち",
        19: "じゅうくにち",
        27: "にじゅうしちにち",
        29: "にじゅうくにち",
        14: "じゅうよっか",
        20: "はつか",
        24: "にじゅうよっか",
    }.get(n, stem + "にち")


def _counter(n: int, unit: str) -> str:  # noqa: PLR0911, PLR0912
    stem = _integer(n)
    last = n % 10
    if unit == "日間":
        return "いちにちかん" if n == 1 else _day(n, stem) + "かん"
    if unit == "時間":
        return (stem.removesuffix("ん") if last == 4 else stem) + "じかん"
    if unit == "階" and last == 3:
        return stem + "がい"
    if unit in ("か月", "ヶ月", "階", "週間", "足", "着", "頭"):
        if stem.endswith(("いち", "はち", "じゅう")) or (
            unit in ("か月", "ヶ月", "階") and stem.endswith(("ろく", "ひゃく", "ぴゃく", "びゃく"))
        ):
            stem = stem[:-1] + "っ"
        if unit == "足" and last == 3:
            return stem + "ぞく"
    if unit == "日":
        return _day(n, stem)
    if unit == "月":
        stem = {4: "し", 7: "しち", 9: "く"}.get(n, stem)
    if unit == "時":
        stem = {4: "よ", 7: "しち", 9: "く", 14: "じゅうよ", 17: "じゅうしち", 19: "じゅうく"}.get(
            n, stem
        )
    if unit == "人" and n in (1, 2):
        return "ひとり" if n == 1 else "ふたり"
    if unit == "人" and last == 7:
        stem = stem.removesuffix("なな") + "しち"
    if unit == "歳" and n == 20:
        return "はたち"
    if last == 4 and unit in "人円年":
        stem = stem.removesuffix("ん")
    sound = _UNITS[unit]
    if unit in "本匹杯分個件回冊歳":
        labial = unit in "本匹杯分"
        if (
            stem.endswith(("いち", "はち", "じゅう"))
            or (stem.endswith(("ひゃく", "びゃく", "ぴゃく")) and unit in "本匹杯分個件回")
            or (stem.endswith("ろく") and unit in "本匹杯分個件回")
        ):
            stem = stem[:-1] + "っ"
        if labial:
            if stem.endswith("っ") or (unit == "分" and stem.endswith("ん")):
                sound = {"本": "ぽん", "匹": "ぴき", "杯": "ぱい", "分": "ぷん"}[unit]
            elif stem.endswith("ん") and not stem.endswith("よん"):
                sound = {"本": "ぼん", "匹": "びき", "杯": "ばい"}[unit]
    return stem + sound


def _era_reading(match: re.Match[str]) -> str | None:
    era, year, month, day = match.groups()
    prefix, first, last = _ERAS[era]
    if year.startswith("0"):
        return None
    n = 1 if year == "元" else int(year)
    y = first[0] + n - 1
    if last is not None and y > last[0]:
        return None
    reading = prefix + ("がんねん" if year == "元" else _counter(n, "年"))
    if month is None:
        return reading
    mo, d = int(month), int(day)
    if not (
        first <= (y, mo, d)
        and (last is None or (y, mo, d) <= last)
        and 1 <= mo <= 12
        and 1 <= d <= calendar.monthrange(y, mo)[1]
    ):
        return None
    return reading + _counter(mo, "月") + _counter(d, "日")


def numeric_reading(surface: str) -> str | None:  # noqa: PLR0911, PLR0912
    """Read one complete Japanese expression, returning None for unsupported forms."""
    value = _fold(surface)
    if value == "1日中":
        return "いちにちじゅう"
    if m := _ERA.fullmatch(value):
        return _era_reading(m)
    if m := _SIGNED.fullmatch(value):
        body = numeric_reading(m[2] + m[3])
        return (("ぷらす" if m[1] == "+" else "まいなす") + body) if body else None
    if m := _RANGE.fullmatch(value):
        left = numeric_reading(m[1] + m[3])
        right = numeric_reading(m[2] + m[3])
        return left + "から" + right if left and right else None
    if m := _DATE.fullmatch(value):
        y, mo, d = map(int, m.groups(default="2000"))
        if not 1 <= mo <= 12 or y == 0 or not 1 <= d <= calendar.monthrange(y, mo)[1]:
            return None
        return (_counter(y, "年") if m[1] else "") + _counter(mo, "月") + _counter(d, "日")
    if m := _TIME.fullmatch(value):
        h, minute = map(int, m.groups())
        if h > 23 or minute > 59 or ("時" in value) != value.endswith("分"):
            return None
        return _counter(h, "時") + (_counter(minute, "分") if minute else "")
    if m := _AMOUNT.fullmatch(value):
        digits, fraction, unit = m.groups()
        digits = digits.replace(",", "")
        n = int(digits)
        if (
            len(digits) > 1
            and digits.startswith("0")
            and not (len(digits) == 2 and unit in ("時", "分", "秒", "月", "日"))
        ):
            return None
        if fraction:
            if unit in "月日時年人本匹杯個冊枚回台歳件階足着頭箱" or unit in (
                "週間",
                "か月",
                "ヶ月",
                "日間",
            ):
                return None
            return (
                _integer(n) + "てん" + "".join(_DIGITS[int(x)] for x in fraction[1:]) + _UNITS[unit]
            )
        if (
            (unit == "日間" and not 1 <= n <= 31)
            or (unit == "月" and not 1 <= n <= 12)
            or (unit == "時" and n > 23)
            or (unit == "日" and not 1 < n <= 31)
        ):
            return None
        return _counter(n, unit)
    return None


_TERMS = {
    "it": {
        "API": "えーぴーあい",
        "AI": "えーあい",
        "CPU": "しーぴーゆー",
        "GPU": "じーぴーゆー",
        "USB": "ゆーえすびー",
        "SSD": "えすえすでぃー",
        "RAM": "らむ",
        "HTML": "えいちてぃーえむえる",
        "JSON": "じぇいそん",
        "URL": "ゆーあーるえる",
        "CLI": "しーえるあい",
        "GUI": "じーゆーあい",
        "HTTP": "えいちてぃーてぃーぴー",
        "OS": "おーえす",
    },
    "products": {
        "Python": "ぱいそん",
        "GitHub": "ぎっとはぶ",
        "Linux": "りなっくす",
        "Windows": "うぃんどうず",
        "macOS": "まっくおーえす",
        "X100": "えっくすひゃく",
        "RTX 4090": "あーるてぃーえっくすよんぜろきゅうぜろ",
        "Wi-Fi": "わいふぁい",
        "Bluetooth": "ぶるーとぅーす",
    },
    "names": {
        "日本橋": "にほんばし",
        "御茶ノ水": "おちゃのみず",
        "代々木": "よよぎ",
        "高輪": "たかなわ",
        "渋谷": "しぶや",
        "池袋": "いけぶくろ",
        "上野": "うえの",
    },
}
GROUPS = (*_TERMS, "context", "numbers")
_TERMS.update(
    {
        "stations": {
            "新大阪駅": "しんおおさかえき",
            "東京駅": "とうきょうえき",
            "大手町駅": "おおてまちえき",
        },
        "people": {"佐藤": "さとう", "鈴木": "すずき", "高橋": "たかはし", "髙橋": "たかはし"},
        "companies": {
            "任天堂": "にんてんどう",
            "ソニー": "そにー",
            "日立製作所": "ひたちせいさくしょ",
        },
        "symbols": {
            "😊": "えがお",
            "∞": "むげんだい",
            "≠": "のっといこーる",
            "±": "ぷらすまいなす",
        },
        "versions": {
            "USB-C": "ゆーえすびーしー",
            "X100-2": "えっくすひゃくのに",
            "HTTP/2": "えいちてぃーてぃーぴーつー",
            "IPv6": "あいぴーぶいろく",
        },
    }
)
AVAILABLE_GROUPS = (*GROUPS, "kana_numbers", *(k for k in _TERMS if k not in GROUPS))
_CONTEXT = [
    ("人気", "ひとけ", ["を感じ", "が消", "の途絶"]),
    (
        "人気",
        "ひとけ",
        [
            prefix + place
            for prefix in ("のない", "の無い")
            for place in (
                "場所",
                "道を",
                "道で",
                "道に",
                "道は",
                "道が",
                "道。",
                "道、",
                "通り",
                "公園",
                "駅",
                "路地",
                "街",
                "建物",
                "廊下",
                "広場",
                "室内",
            )
        ],
    ),
    ("人気", "にんき", ["が高", "を集", "の店", "が出", "を博", "を呼", "商品"]),
    ("生物", "せいぶつ", ["学", "の進化", "多様性", "の分類"]),
    ("生物", "なまもの", ["ですのでお早め", "は冷蔵"]),
    ("上手", "かみて", ["から登場", "へ退場", "側の袖"]),
    ("上手", "じょうず", ["に話", "な人", "になっ", "に描"]),
    ("紅葉", "こうよう", ["前線", "の見頃", "シーズン"]),
    ("紅葉", "もみじ", ["饅頭", "おろし"]),
    ("目下", "もっか", ["の懸案", "準備", "進行"]),
    ("目下", "めした", ["の人", "の者", "の社員", "に対"]),
    ("目下", "もっか", ["の課題", "の目標", "の問題", "の悩", "検討", "調査"]),
    ("市場", "しじょう", ["規模", "価値", "調査", "経済", "価格", "占有率"]),
    ("市場", "いちば", ["で買", "に仕入", "で仕入"]),
    ("一日", "いちにち", ["中", "だけ", "かけ", "あたり", "ごと"]),
]
_LEFT = [
    ("市場", "いちば", ["魚", "青果", "中央卸売", "朝の"]),
    ("市場", "しじょう", ["海外", "国内", "株式", "金融", "証券", "世界", "新興"]),
    ("一日", "ついたち", ["月"]),
    (
        "人気",
        "ひとけ",
        [
            "通りには",
            "公園には",
            "路地には",
            "辺りには",
            "周囲には",
            "建物には",
            "港には",
            "駅には",
            "道には",
            "通りに",
            "公園に",
            "路地に",
            "辺りに",
            "周囲に",
            "建物に",
        ],
    ),
    ("人気", "にんき", ["商品は", "作品は", "店は", "店の", "の間で"]),
]


def _context_rules() -> Iterator[ContextRule]:
    for word, pron, contexts in _CONTEXT:
        for right in contexts:
            yield ContextRule(word, pron, right=right)
    for word, pron, contexts in _LEFT:
        for left in contexts:
            if word == "人気" and pron == "ひとけ":
                for right in ("がな", "が無", "もな", "を感じ", "が少", "が消"):
                    yield ContextRule(word, pron, left=left, right=right)
            else:
                yield ContextRule(word, pron, left=left)


def _version_rules(text: str) -> Iterator[ContextRule]:
    for m in re.finditer(
        r"(?<![A-Za-z0-9_.])v([0-9]{1,3}(?:[.][0-9]{1,3}){1,3})(?![A-Za-z0-9_.])", _fold(text)
    ):
        yield ContextRule(
            m[0],
            "ぶい"
            + "てん".join("".join(_DIGITS[int(d)] for d in part) for part in m[1].split(".")),
        )


def _kana_number_rules(text: str) -> Iterator[ContextRule]:
    """Create literal fixes for ``は`` before kana-written numbers.

    The source text is part of the rule context.  This keeps the correction
    opt-in and avoids turning a general ``は -> わ`` rewrite into a new source
    of lexical errors.
    """
    folded = _fold(text)
    for match in _KANA_NUMBER_AFTER_PARTICLE.finditer(folded):
        right = match.group("separator") + match.group("right")
        yield ContextRule("は", "わ", right=right)


def _rules(group: str, texts: Iterable[str]) -> Iterator[ContextRule]:
    if group == "numbers":
        for text in texts:
            for m in _SPANS.finditer(_fold(text)):
                if pron := numeric_reading(m[0]):
                    yield ContextRule(m[0], pron)
    elif group == "context":
        yield from _context_rules()
    elif group == "kana_numbers":
        for text in texts:
            yield from _kana_number_rules(text)
    elif group in _TERMS:
        for word, pron in _TERMS[group].items():
            yield ContextRule(word, pron)
    else:
        raise ValueError(f"unknown group: {group}")


def profile(texts: Iterable[str] = (), *, groups: Iterable[str] = GROUPS) -> ContextDictionary:
    """Compile a finite NFKC profile. Numeric rules cover only observed expressions."""
    selected = dict.fromkeys(groups)
    compiled = dict.fromkeys(rule for group in selected for rule in _rules(group, ()))
    dynamic = [g for g in selected if g in ("numbers", "versions", "kana_numbers")]
    if dynamic:
        for text in texts:
            for group in dynamic:
                if group == "versions":
                    compiled.update(dict.fromkeys(_version_rules(text)))
                elif group == "kana_numbers":
                    compiled.update(dict.fromkeys(_kana_number_rules(text)))
                else:
                    compiled.update(dict.fromkeys(_rules(group, (text,))))
    return ContextDictionary(
        compiled,
        normalize=True,
    )


def inspect_rules(rules: Iterable[ContextRule], *, normalize: bool = False) -> dict[str, Any]:
    """Identify duplicates, tied readings and shadowed rules sharing a surface."""
    groups: dict[str, list[tuple[int, ContextRule]]] = {}
    issues = []

    def fold(value: str) -> str:
        return _fold(value) if normalize else value

    count = 0
    for count, rule in enumerate(rules, 1):
        group = groups.setdefault(fold(rule.surface), [])
        for index, prior in group:
            left, right = fold(rule.left), fold(rule.right)
            a, b = fold(prior.left), fold(prior.right)
            if not (left.endswith(a) or a.endswith(left)) or not (
                right.startswith(b) or b.startswith(right)
            ):
                continue
            rank = (rule.priority, len(left) + len(right))
            prev = (prior.priority, len(a) + len(b))
            issue = ""
            if prior == rule:
                issue = "duplicate"
            elif rank == prev and (rule.pron, rule.accent_type) != (prior.pron, prior.accent_type):
                issue = "conflict"
            elif (
                rank < prev
                and left.endswith(a)
                and right.startswith(b)
                and (rule.boundary or not prior.boundary)
            ) or (
                prev < rank
                and a.endswith(left)
                and b.startswith(right)
                and (prior.boundary or not rule.boundary)
            ):
                issue = "shadow"
            if issue:
                issues.append(dict(kind=issue, rules=[index, count], surface=rule.surface))
        group.append((count, rule))
    return dict(total=count, surfaces=len(groups), issues=issues)


def difference(before: ContextDictionary, after: ContextDictionary) -> dict[str, Any]:
    old, new = set(before), set(after)
    return dict(
        normalization_changed=before.normalize != after.normalize,
        removed=[asdict(r) for r in before if r not in new],
        added=[asdict(r) for r in after if r not in old],
        retained=len(old & new),
    )


def merge(*sources: ContextDictionary) -> ContextDictionary:
    """Prefer later sources on equal-length surfaces. Preserve priority order within each."""
    if not sources or len({source.normalize for source in sources}) != 1:
        raise ValueError("supply dictionaries with the same normalization")
    rules: list[ContextRule] = []
    offset = 0
    for source in sources:
        ranks = {value: offset + i for i, value in enumerate(sorted({r.priority for r in source}))}
        rules.extend(replace(r, priority=ranks[r.priority]) for r in source)
        offset += len(ranks)
    return ContextDictionary(rules, normalize=sources[0].normalize)


def import_rules(
    path: str | Path, *, open_jtalk: bool = False, normalize: bool = False
) -> ContextDictionary:
    """Read context JSON or headered CSV/TSV, or explicit Open JTalk 15-column CSV."""
    source = Path(path)
    if source.suffix.lower() == ".json":
        return ContextDictionary.load(source)
    rules = []
    with source.open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.reader(
            stream, delimiter="\t" if source.suffix.lower() == ".tsv" else ",", strict=True
        )
        header = [] if open_jtalk else next(reader, [])
        if not open_jtalk and (
            len(set(header)) != len(header)
            or not {"surface", "pron"} <= set(header)
            or set(header) - set(ContextRule.__dataclass_fields__)
        ):
            raise ValueError("expected surface, pron and optional context rule columns")
        for fields in reader:
            try:
                if open_jtalk:
                    from .compat.pyopenjtalk import _entry  # noqa: PLC0415

                    surface, pron, accent = _entry(fields)
                    rule = ContextRule(surface, pron, accent_type=accent)
                else:
                    values: dict[str, Any] = dict(zip(header, fields, strict=True))
                    for key in ("priority", "accent_type"):
                        if key in values:
                            if values[key]:
                                values[key] = int(values[key])
                            else:
                                del values[key]
                    if "boundary" in values:
                        if values["boundary"] not in ("true", "false"):
                            raise ValueError("expected true or false")
                        values["boundary"] = values["boundary"] == "true"
                    rule = ContextRule(**values)
                rules.append(rule)
            except (TypeError, ValueError) as exc:
                raise ValueError(f"{source.name}:{reader.line_num}: {exc}") from exc
    return ContextDictionary(rules, normalize=normalize)


def usage(dictionary: ContextDictionary, texts: Iterable[str]) -> dict[str, Any]:
    """Report unused rules and unresolved matches on the supplied sample."""
    counts = dict.fromkeys(dictionary, 0)
    conflicts = 0
    for text in texts:
        for match in dictionary.explain(text):
            if match.override is None:
                conflicts += 1
            else:
                for rule in match.rules:
                    counts[rule] += 1
    return dict(
        hits=list(counts.values()),
        unused=[i for i, r in enumerate(dictionary, 1) if not counts[r]],
        conflicts=conflicts,
    )
