"""Conversion of the native analysis JSON into :mod:`pymecari.types` objects.

Kept free of ctypes so it can be unit-tested without the native library: the
mora splitter is injected by the caller.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from typing import Any

from .errors import AnalysisError
from .types import AccentPhrase, AnalysisResult, ModelInfo, PronPart, Token

__all__ = ["ByteToCharMapper", "build_accent_phrases", "build_result", "build_result_compact"]

MoraSplitter = Callable[[str], Sequence[str]]


class ByteToCharMapper:
    """Maps UTF-8 byte offsets of ``text`` to ``str`` (code point) offsets.

    Queries with non-decreasing offsets cost O(total length) overall: the mapper
    keeps a cursor and only decodes the bytes between the cursor and the target.
    A query behind the cursor restarts from the beginning (still correct).
    """

    __slots__ = ("_ascii", "_byte", "_char", "_data")

    def __init__(self, text: str) -> None:
        self._data = text.encode("utf-8")
        self._ascii = len(self._data) == len(text)
        self._byte = 0
        self._char = 0

    @property
    def byte_length(self) -> int:
        return len(self._data)

    def __call__(self, offset: int) -> int:
        if not isinstance(offset, int) or offset < 0 or offset > len(self._data):
            raise AnalysisError(
                f"native library returned byte offset {offset!r} outside the text "
                f"(0..{len(self._data)})"
            )
        if self._ascii:
            return offset
        if offset < self._byte:
            self._byte = 0
            self._char = 0
        try:
            step = len(self._data[self._byte : offset].decode("utf-8"))
        except UnicodeDecodeError as exc:
            raise AnalysisError(
                f"native library returned byte offset {offset} that is not on a character boundary"
            ) from exc
        self._char += step
        self._byte = offset
        return self._char


def _bool(value: Any) -> bool:
    return bool(value)


def _build_part(raw: Mapping[str, Any], split_moras: MoraSplitter) -> PronPart:
    pron = str(raw.get("pron", ""))
    is_special = _bool(raw.get("is_special", False))
    has_accent = _bool(raw.get("has_accent", False))
    moras: tuple[str, ...] = () if is_special or not pron else tuple(split_moras(pron))
    accent_type: int | None = int(raw.get("accent_type", 0)) if has_accent else None
    return PronPart(
        pron=pron,
        moras=moras,
        is_special=is_special,
        is_foreign_script=_bool(raw.get("is_foreign_script", False)),
        has_accent=has_accent,
        phrase_start=_bool(raw.get("phrase_start", False)),
        accent_type=accent_type,
    )


def _is_kana_mora(mora: str) -> bool:
    # Same test as upstream IsKana (japanese_moras.cc): first code point is kana or "ー".
    c = mora[:1]
    return bool(c) and ("ぁ" <= c <= "ゖ" or "ァ" <= c <= "ヺ" or c == "ー")


def _is_pause_pron(pron: str) -> bool:
    # Upstream IsSilPron (japanese_allowed_accent_labels.cc): "sil*" and "*".
    return pron.startswith("sil") or pron == "*"


class _PhraseBuilder:
    __slots__ = (
        "any_accent",
        "first",
        "last",
        "moras",
        "nucleus",
        "prons",
        "unknown_before_nucleus",
    )

    def __init__(self) -> None:
        self.first = -1
        self.last = -1
        self.prons: list[str] = []
        self.moras: list[str] = []
        self.nucleus: int | None = None
        self.any_accent = False
        # A part with kana but without accent information came before the
        # nucleus: the fall may be in it, so the phrase accent is unknown.
        self.unknown_before_nucleus = False

    def add(self, index: int, part: PronPart) -> None:
        part_moras = [m for m in part.moras if _is_kana_mora(m)]
        if part.has_accent:
            self.any_accent = True
            local = part.accent_type or 0
            if local > 0 and self.nucleus is None and not self.unknown_before_nucleus:
                self.nucleus = len(self.moras) + min(local, len(part_moras))
        elif part_moras and (self.nucleus is None or self.nucleus <= 0):
            self.unknown_before_nucleus = True
        if self.first < 0:
            self.first = index
        self.last = index
        self.prons.append(part.pron)
        self.moras.extend(part_moras)

    def accent(self) -> int | None:
        if not self.any_accent or self.unknown_before_nucleus:
            return None
        return max(0, self.nucleus or 0)

    def build(self, text: str, tokens: Sequence[Token]) -> AccentPhrase:
        accent = self.accent()
        start = tokens[self.first].start
        end = tokens[self.last].end
        return AccentPhrase(
            text=text[start:end],
            pron="".join(self.prons),
            moras=tuple(self.moras),
            accent_type=accent,
            start=start,
            end=end,
            token_indices=tuple(range(self.first, self.last + 1)),
        )


def build_accent_phrases(text: str, tokens: Sequence[Token]) -> tuple[AccentPhrase, ...]:
    """Group pron parts into accent phrases (see docs/ARCHITECTURE.md section 10).

    * A part with accent information and ``phrase_start`` opens a new phrase; a
      regular part with no open phrase opens one implicitly.
    * Pause parts (``sil*``) and ``*`` close the current phrase and belong to no
      phrase. ``∅`` parts are ignored (they neither close nor join a phrase).
    * ``PronPart.accent_type`` is relative to the part, so the phrase nucleus is
      the number of moras of the phrase before the part + the part's
      ``accent_type`` (first non-zero one). No nucleus -> ``0`` (heiban) when some
      part has accent information, else ``None``. A part with kana moras but
      without accent information (e.g. over upstream's accent limit) before
      the nucleus makes the phrase ``None`` too: the fall may be in it, and a
      nucleus found only after it is not used.
    * ``moras`` keeps kana moras only (what ``accent_type`` counts).
    * ``token_indices`` is the contiguous token range from the first to the last
      token contributing a part. A token whose parts belong to two phrases is in
      both (their ``start``/``end`` overlap).
    """
    parts = ((i, p) for i, token in enumerate(tokens) for p in token.pron_parts)
    return tuple(group.build(text, tokens) for group in _group_parts(parts))


def _group_parts(parts: Iterable[tuple[int, PronPart]]) -> Iterator[_PhraseBuilder]:
    """Keep phrase boundaries and missing-accent rules identical for both native formats."""
    current: _PhraseBuilder | None = None
    for index, part in parts:
        if _is_pause_pron(part.pron):
            if current is not None:
                yield current
                current = None
            continue
        if part.is_special or not part.pron or part.pron == "∅":
            continue
        if current is None or (part.has_accent and part.phrase_start):
            if current is not None:
                yield current
            current = _PhraseBuilder()
        current.add(index, part)
    if current is not None:
        yield current


def _compact_part(p: Sequence[Any]) -> PronPart:
    flags = p[1]
    return PronPart(
        p[0],
        tuple(p[3]),
        bool(flags & 1),
        bool(flags & 2),
        bool(flags & 4),
        bool(flags & 8),
        p[2] if flags & 4 else None,
    )


def select_parts(raw: Sequence[Any], fields: Sequence[str]) -> dict[str, Any]:
    """Project minor 10 PARTS_JSON without constructing tokens or offsets."""
    result: dict[str, Any] = {}
    try:
        normalized, flags, parts = raw
        for field in fields:
            if field == "pron":
                result["pron"] = "".join(p[0] for p in parts if not p[1] & 1)
            elif field == "moras":
                result["moras"] = [m for p in parts if not p[1] & 1 for m in p[3]]
            elif field == "normalized":
                result["normalized_text"] = normalized
            elif field == "accent":
                result["accent_phrases"] = (
                    [
                        {
                            "pron": "".join(g.prons),
                            "accent_type": g.accent(),
                            "mora_count": len(g.moras),
                        }
                        for g in _group_parts(enumerate(map(_compact_part, parts)))
                    ]
                    if flags & 2
                    else []
                )
            else:
                raise ValueError(f"unsupported part field {field!r}")
    except (IndexError, TypeError, ValueError) as exc:
        raise AnalysisError(f"malformed parts result: {exc}") from exc
    return result


def build_result(
    raw: Mapping[str, Any],
    text: str,
    model: ModelInfo,
    split_moras: MoraSplitter,
) -> AnalysisResult:
    """Build an :class:`AnalysisResult` from the decoded native JSON."""
    try:
        normalized_text = str(raw["normalized_text"])
        raw_tokens = raw["tokens"]
    except (KeyError, TypeError) as exc:
        raise AnalysisError(f"malformed analysis result from the native library: {exc}") from exc
    has_pitch = _bool(raw.get("has_pitch_accent", model.has_pitch_accent))

    orig = ByteToCharMapper(text)
    norm = ByteToCharMapper(normalized_text)
    tokens: list[Token] = []
    for raw_token in raw_tokens:
        try:
            ob, oe = int(raw_token["orig_byte_begin"]), int(raw_token["orig_byte_end"])
            nb, ne = int(raw_token["norm_byte_begin"]), int(raw_token["norm_byte_end"])
            parts = tuple(_build_part(p, split_moras) for p in raw_token.get("pron_parts", ()))
            semiotic = raw_token.get("semiotic_type")
            tokens.append(
                Token(
                    surface=str(raw_token["surface"]),
                    normalized_surface=str(raw_token["normalized_surface"]),
                    leading_whitespace=str(raw_token.get("leading_whitespace", "")),
                    start=orig(ob),
                    end=orig(oe),
                    byte_start=ob,
                    byte_end=oe,
                    norm_start=norm(nb),
                    norm_end=norm(ne),
                    norm_byte_start=nb,
                    norm_byte_end=ne,
                    is_semiotic=_bool(raw_token.get("is_semiotic", False)),
                    semiotic_type=None if semiotic is None else str(semiotic),
                    pron_parts=parts,
                )
            )
        except (KeyError, TypeError, ValueError) as exc:
            raise AnalysisError(f"malformed token in the native analysis result: {exc}") from exc

    token_tuple = tuple(tokens)
    phrases = build_accent_phrases(text, token_tuple) if has_pitch else ()
    return AnalysisResult(
        text=text,
        normalized_text=normalized_text,
        tokens=token_tuple,
        trailing_whitespace=str(raw.get("trailing_whitespace", "")),
        has_pitch_accent=has_pitch,
        model=model,
        accent_phrases=phrases,
    )


def _compact_token(t: Sequence[Any]) -> Token:
    return Token(
        t[0],  # surface
        t[1],  # normalized_surface
        t[2],  # leading_whitespace
        t[7],  # start
        t[8],  # end
        t[3],  # byte_start
        t[4],  # byte_end
        t[9],  # norm_start
        t[10],  # norm_end
        t[5],  # norm_byte_start
        t[6],  # norm_byte_end
        bool(t[11]),  # is_semiotic
        t[12],  # semiotic_type
        tuple([_compact_part(p) for p in t[13]]),
    )


def select_tokens(raw: Sequence[Any]) -> dict[str, Any]:
    """Release each token after projection and skip unrelated accent phrase construction."""
    try:
        return {"tokens": [_compact_token(t).to_dict() for t in raw[3]]}
    except (IndexError, TypeError, ValueError) as exc:
        raise AnalysisError(f"malformed compact tokens: {exc}") from exc


def build_result_compact(raw: Sequence[Any], text: str, model: ModelInfo) -> AnalysisResult:
    """Build an :class:`AnalysisResult` from the decoded compact JSON.

    ``raw`` is ``MECARI_OUTPUT_COMPACT_JSON`` (mecari_capi.h): code point
    offsets and moras are precomputed by the library, so this only creates the
    objects. Gives the same result as :func:`build_result` on the full JSON.
    """
    try:
        normalized_text, flags, trailing, raw_tokens = raw
        has_pitch = bool(flags & 2)
        # Positional arguments and list comprehensions (inlined since Python 3.12) are
        # measurably cheaper than keyword arguments and generator expressions here;
        # the order is the field order of Token / PronPart.
        tokens = tuple([_compact_token(t) for t in raw_tokens])
    except (IndexError, TypeError, ValueError) as exc:
        raise AnalysisError(
            f"malformed compact analysis result from the native library: {exc}"
        ) from exc
    phrases = build_accent_phrases(text, tokens) if has_pitch else ()
    return AnalysisResult(
        text=text,
        normalized_text=normalized_text,
        tokens=tokens,
        trailing_whitespace=trailing,
        has_pitch_accent=has_pitch,
        model=model,
        accent_phrases=phrases,
    )
