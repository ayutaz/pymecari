"""G2P fast batch and bounded stream must retain native ordering and output."""

import pytest


@pytest.mark.model("prons_pitch")
@pytest.mark.parametrize("kana", [True, False])
def test_g2p_stream(get_analyzer, kana):
    a = get_analyzer("prons_pitch")
    texts = ["東京", "今日は、雨？", "A\u200d B", "3.5ドル", "きゃっと", "ば", "𠮷野家", ""] * 6
    want = [a.g2p(t, kana=kana) for t in texts]
    assert a.g2p_batch(texts, kana=kana, num_threads=4) == want
    assert list(a.g2p_iter(iter(texts), kana=kana, num_threads=2, batch_size=3)) == want
    consumed = []

    def rows():
        for item in texts:
            consumed.append(item)
            yield item

    stream = a.g2p_iter(rows(), batch_size=4, num_threads=2, kana=kana)
    assert not consumed
    assert next(stream) == want[0]
    assert len(consumed) < len(texts)
    stream.close()
    assert a.g2p(texts[0], kana=kana) == want[0]
