"""Build two reusable, explicit reading profiles for the same source text."""

from pathlib import Path

from pymecari import ContextDictionary, ContextRule


def profile(*, currency: bool) -> ContextDictionary:
    """Use edited phrases with known readings. No implicit conversion of other numbers."""
    return ContextDictionary(
        [
            ContextRule("3.5ドル", "さんどるごじゅっせんと" if currency else "さんてんごどる"),
            ContextRule("4月1日", "しがつついたち"),
            ContextRule("20日", "はつか"),
            ContextRule("3本", "さんぼん"),
            ContextRule("6枚", "ろくまい"),
            ContextRule("X100", "えっくすひゃく"),
            ContextRule("API", "えーぴーあい"),
            ContextRule("GitHub", "ぎっとはぶ"),
        ],
        normalize=True,
    )


if __name__ == "__main__":
    for name in ("currency", "decimal"):
        profile(currency=name == "currency").save(Path(f"{name}.context.json"))
