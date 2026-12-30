"""Real native analysis of constrained batches."""

import pytest

from pymecari import Analyzer, ContextDictionary, ContextRule

pytestmark = [pytest.mark.native, pytest.mark.model]


def test_batch_distinct_order_and_controls() -> None:
    d = ContextDictionary(
        [ContextRule("3.5ドル", "さんてんごどる"), ContextRule("X100", "えっくすひゃく")],
        normalize=True,
    )
    texts = [
        "13.5ドル払った。",
        "3.5ドル払った。",
        "Ｘ１００です。",
        "X1000です。",
        "3.5ドル払った。",
    ]
    with Analyzer("prons_pitch") as a:
        out = a.analyze_batch_with(iter(texts), dictionary=d, num_threads=2)
        assert out == [a.analyze_with(t, dictionary=d) for t in texts]
        assert out[0] == a.analyze(texts[0])
        assert out[1].pron.startswith("さんてんごどる")
        assert out[2].pron.startswith("えっくすひゃく")
        assert out[3] == a.analyze(texts[3])
        assert out[1] is out[-1]
        assert a.analyze_batch_with([], dictionary=d) == []
