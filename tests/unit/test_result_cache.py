"""pymecari._result_cache (SQLite cache of processed records)."""

from __future__ import annotations

from pathlib import Path

from pymecari._result_cache import ResultCache, namespace_of, text_key


def test_roundtrip_and_namespaces(tmp_path: Path) -> None:
    path = tmp_path / "c.sqlite"
    keys = [text_key(f"文{i}") for i in range(2000)]  # more than one IN (...) query
    with ResultCache(path, {"a": 1}) as c:
        c.put_many((k, {"pron": str(i), "moras": [i]}) for i, k in enumerate(keys))
        assert c.get_many(keys[:3]) == {}  # not flushed yet
        c.flush()
        got = c.get_many([*keys, keys[0]])
        assert len(got) == len(keys)
        assert got[keys[5]] == {"pron": "5", "moras": [5]}
        assert c.stored == len(keys)
    with ResultCache(path, {"a": 2}) as other:
        assert other.get_many(keys) == {}
    with ResultCache(path, {"a": 1}) as again:
        assert again.get_many([keys[1999]]) == {keys[1999]: {"pron": "1999", "moras": [1999]}}
        again.put(keys[0], {"pron": "changed"})  # first value wins
    with ResultCache(path, {"a": 1}) as c:
        assert c.get_many([keys[0]])[keys[0]]["pron"] == "0"


def test_keys() -> None:
    assert namespace_of({"x": 1, "y": 2}) == namespace_of({"y": 2, "x": 1})
    assert namespace_of({"x": 1}) != namespace_of({"x": 2})
    assert len(text_key("")) == 16
    assert text_key("a") != text_key("b")
    assert text_key("\ud800") == text_key("\ud800")  # lone surrogates do not raise
