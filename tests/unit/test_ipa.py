from __future__ import annotations

import pytest

from pymecari.ipa import phone_to_ipa, to_ipa


def test_phone_to_ipa_inventory() -> None:
    assert phone_to_ipa("ky") == "kʲ"
    assert phone_to_ipa("N_ng") == "ŋ"
    assert phone_to_ipa("U") == "ɯ̥"


def test_phone_sequence_returns_list() -> None:
    assert to_ipa(["k", "a", "N", "pau"]) == ["k", "a", "ɴ", "‖"]
    assert to_ipa(["k", "a"], separator=" ") == "k a"


def test_unknown_phone_is_not_silently_dropped() -> None:
    with pytest.raises(ValueError, match="unknown phone"):
        to_ipa(["not-a-phone"])


def test_string_is_not_treated_as_phone_sequence() -> None:
    with pytest.raises(TypeError, match="iterable of phone strings"):
        to_ipa("ka")


def test_geminate_obstruents_and_final_closure() -> None:
    assert to_ipa(["g", "a", "cl", "k", "o", "o"], separator="") == "ɡakːoo"
    assert to_ipa(["cl", "sh", "i"]) == ["ɕː", "i"]
    assert to_ipa(["cl", "ch", "a"]) == ["tːɕ", "a"]
    assert to_ipa(["e", "cl", "pau"]) == ["e", "ʔ", "‖"]
