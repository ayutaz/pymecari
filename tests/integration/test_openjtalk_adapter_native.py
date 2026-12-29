import pytest

import pymecari
from pymecari.compat import pyopenjtalk


@pytest.mark.model("prons_pitch")
def test_opt_in_shapes(get_analyzer):
    get_analyzer("prons_pitch")
    text = "今日は、東京です。"
    assert pyopenjtalk.g2p(text, kana=True) == "キョーワ、トーキョーデス。"
    assert pyopenjtalk.g2p(text, kana=True, join=False)[-1] == "。"
    assert pyopenjtalk.g2p(text).split() == pyopenjtalk.g2p(text, join=False)
    assert "pau" in pyopenjtalk.g2p(text, join=False)
    assert pymecari.g2p("東京", kana=True) == ["ト", "ー", "キョ", "ー"]
