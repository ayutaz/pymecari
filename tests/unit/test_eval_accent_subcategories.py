from benchmarks.eval_accent_subcategories import categories


def test_categories_separate_flat_nucleus_mora_and_specials() -> None:
    flat = {
        "pron": "カタカナ",
        "phrases": [{"moras": ["カ", "タ", "カ", "ナ"], "accent": 0}],
    }
    assert categories(flat) == {"flat_reference", "mora_short"}

    nucleus = {
        "pron": "シンブン",
        "phrases": [{"moras": ["シ", "ン", "ブ", "ン"], "accent": 2}],
    }
    assert "nucleus_reference" in categories(nucleus)
    assert "flat_reference" not in categories(nucleus)
    assert "special_mora" in categories(nucleus)


def test_categories_mora_length_buckets() -> None:
    def item(n: int) -> dict:
        return {"pron": "ア" * n, "phrases": [{"moras": ["ア"] * n, "accent": 0}]}

    assert "mora_short" in categories(item(10))
    assert "mora_medium" in categories(item(11))
    assert "mora_long" in categories(item(21))


def test_missing_accent_is_not_flat() -> None:
    for phrases in ([], [{"accent": None}], [{"accent": 0}, {"accent": None}]):
        labels = categories({"pron": "カタカナ", "phrases": phrases})
        assert "flat_reference" not in labels
        assert "missing_reference" in labels
