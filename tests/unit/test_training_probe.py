"""Check the input format seen by the optional build-host training trial."""

from __future__ import annotations

import hashlib
from pathlib import Path

from scripts.ci.probe_training_platform import DATA, training_inputs

from pymecari import _training


def test_probe_uses_mcorpus_for_both_frozen_splits(tmp_path):
    train = _training._load(DATA / "adaptation_train.jsonl", set(), set())
    dev = _training._load(DATA / "adaptation_dev.jsonl", set(), set())
    args = dict(arg.split("=", 1) for arg in training_inputs(tmp_path, train, dev))
    dictionary = Path(args["--dictionary"])
    assert dictionary.suffix == ".ltsv"
    assert all(b"\tpron:" in line for line in dictionary.read_bytes().splitlines())
    expected = {
        "--training_data": "839d0e4f4bb85ae9d8b3c8df324a306d25bc35ac3cbb36920a11bcd8054da85c",
        "--test_data": "5421b4d4b9f43e7a56b36b02ec5a97bfa85ed7975996aac81891e245b56e3657",
    }
    for flag, digest in expected.items():
        path = Path(args[flag])
        assert path.suffix == ".mcorpus"
        assert hashlib.sha256(path.read_bytes()).hexdigest() == digest
