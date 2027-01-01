import pytest

from pymecari.tts import check_inventory


def test_both_marker_and_phone_coverage():
    symbols = ["^", "a", "fy", "$", "fy"]
    assert check_inventory(symbols, {"^": 0, "a": 1}) == ("fy", "$")
    assert not check_inventory(symbols, set(symbols))
    with pytest.raises(TypeError):
        check_inventory("abc", {"a"})
