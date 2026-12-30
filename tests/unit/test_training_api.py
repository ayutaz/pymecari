"""Lightweight tests for the public training review helpers."""

import json

import pytest

from pymecari.training import (
    TrainingExample,
    adoption_decision,
    find_near_duplicates,
    load_examples,
    validate_training_data,
)


def row(identifier: str, text: str = "目下の課題", **extra):
    return {
        "id": identifier,
        "text": text,
        "start": 0,
        "end": 2,
        "surface": "目下",
        "pron": "もっか",
        "approved": True,
        "reason": "review",
        **extra,
    }


def write(path, rows):
    path.write_text(
        "".join(json.dumps(item, ensure_ascii=False) + "\n" for item in rows), encoding="utf-8"
    )


def test_load_and_near_duplicate(tmp_path):
    source = tmp_path / "train.jsonl"
    write(source, [row("a"), row("b", "目下の課題を解く")])
    examples = load_examples(source)
    assert examples[0].reason == "review"
    assert find_near_duplicates(examples, threshold=0.5)[0].left_id == "a"


def test_validation_rejects_exact_cross_split_duplicate(tmp_path):
    train = tmp_path / "train.jsonl"
    dev = tmp_path / "dev.jsonl"
    write(train, [row("a")])
    write(dev, [row("b")])
    with pytest.raises(ValueError, match="duplicate"):
        validate_training_data(train, dev)


def test_adoption_requires_complete_report_and_protects_phrases():
    assert not adoption_decision({}).accepted
    report = {
        "format": "pymecari-training-v1",
        "changed_ids": ["target"],
        "phrase_changed_ids": [],
        "quantization_changed_ids": [],
        "quantization_phrase_changed_ids": [],
        "validation_ids": ["target", "other"],
        "base_sha256": "a" * 64,
        "sha256": "b" * 64,
    }
    assert not adoption_decision(report).accepted
    assert not adoption_decision(report, protected_ids=["absent"]).accepted
    assert adoption_decision(report, required_ids=["target"]).accepted
    assert not adoption_decision(report, protected_ids=["target"]).accepted


def test_accent_annotation_is_opt_in():
    value = row("a", accent_type=1)
    with pytest.raises(ValueError, match="only pronunciation"):
        TrainingExample.from_mapping(value)
    example = TrainingExample.from_mapping(value, allow_accent=True)
    assert example.accent_type == 1


def test_validate_accent_before_running_tools():
    with pytest.raises(ValueError, match="larger"):
        TrainingExample.from_mapping(row("a", pron="きょう", accent_type=3), allow_accent=True)
