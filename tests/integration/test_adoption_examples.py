from collections import namedtuple
from pathlib import Path
from types import SimpleNamespace

import pytest


@pytest.fixture
def examples(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[2] / "examples"))


@pytest.mark.model("readings")
@pytest.mark.usefixtures("examples")
def test_arena(get_analyzer):
    import yomi_arena_reader

    get_analyzer("readings")
    args = SimpleNamespace(assets={}, omitted=[])
    read = yomi_arena_reader.reader(args)
    assert read("東京") == "トウキョウ"
    assert args.assets["mecari_readings.bin"].is_file()
    assert not args.omitted


@pytest.mark.model("prons_pitch")
@pytest.mark.usefixtures("examples")
def test_vv(get_analyzer):
    import mecari_vv_backend

    get_analyzer("prons_pitch")
    token = namedtuple("MecariToken", "surface pron")
    (tokens,) = mecari_vv_backend.run_pymecari_batch(["東京。"], token)
    assert tokens[0].pron.startswith("^")
    assert tokens[-1].pron.startswith("sil")
    with pytest.raises(ValueError, match="empty input"):
        mecari_vv_backend.run_pymecari_batch([" "], token)
