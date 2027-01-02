from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

from benchmarks import bench_training_exercise


def _ids(path: Path) -> set[str]:
    return {
        json.loads(line)["id"] for line in path.read_text(encoding="utf-8").splitlines() if line
    }


def test_synthetic_exercise_is_deterministic_and_disjoint(tmp_path: Path) -> None:
    first = tmp_path / "first"
    second = tmp_path / "second"
    assert (
        bench_training_exercise.main(["--size", "100", "--seed", "17", "--output", str(first)]) == 0
    )
    assert (
        bench_training_exercise.main(["--size", "100", "--seed", "17", "--output", str(second)])
        == 0
    )

    metadata = json.loads((first / "exercise_inputs.json").read_text(encoding="utf-8"))
    assert metadata["format"] == "pymecari-synthetic-training-v2"
    assert metadata["challenge_labels_used"] is False
    assert metadata["counts"] == {"train": 80, "dev": 10, "holdout": 10}
    files = [first / "data" / f"{name}.jsonl" for name in ("train", "dev", "holdout")]
    training_surface = (
        (first / "data" / "training_dictionary.tsv").read_text(encoding="utf-8").split("\t")[0]
    )
    for split in (first / "data").glob("*.jsonl"):
        assert training_surface not in split.read_text(encoding="utf-8")
    all_ids = [_ids(path) for path in files]
    assert all_ids[0].isdisjoint(all_ids[1])
    assert all_ids[0].isdisjoint(all_ids[2])
    assert all_ids[1].isdisjoint(all_ids[2])
    assert "目下" not in (first / "data" / "train.jsonl").read_text(encoding="utf-8")
    assert "人気" not in (first / "data" / "train.jsonl").read_text(encoding="utf-8")
    assert metadata["files"]["independent_dictionary"].endswith("independent_dictionary.tsv")
    assert (first / "data" / "independent_dictionary.tsv").read_text(encoding="utf-8").count(
        "\n"
    ) == 1
    assert (first / "data" / "train.jsonl").read_bytes() == (
        second / "data" / "train.jsonl"
    ).read_bytes()


def test_split_counts_include_large_supported_size() -> None:
    assert bench_training_exercise._split_counts(1_000) == (800, 100, 100)
    assert bench_training_exercise._split_counts(10_000) == (8_000, 1_000, 1_000)


def test_continuation_uses_mutable_parent_and_holdout(tmp_path: Path) -> None:
    args = SimpleNamespace(kit=tmp_path / "kit", model="prons_pitch", epochs=1)
    base = bench_training_exercise._command(args, tmp_path, "base")
    assert base[base.index("--user-dictionary") + 1] == str(
        tmp_path / "data" / "training_dictionary.tsv"
    )
    command = bench_training_exercise._command(args, tmp_path, "continuation")
    assert Path(command[command.index("--holdout") + 1]) == tmp_path / "data" / "holdout.jsonl"
    assert Path(command[command.index("--initial-model") + 1]) == (
        tmp_path / "base" / "unquantized.bin"
    )
