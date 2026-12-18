"""``pymecari`` command line (fake engine; no native library needed)."""

from __future__ import annotations

import csv
import io
import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from pymecari import cli
from pymecari.errors import AnalysisError


@pytest.fixture
def use_fake(
    monkeypatch: pytest.MonkeyPatch, make_analyzer: Callable[..., Any]
) -> Callable[..., None]:
    """Make cli.Analyzer return a fake analyzer; `fail` / `interrupt` texts raise."""

    def install(
        *, interrupt_at: str | None = None, interrupt: type[BaseException] = KeyboardInterrupt
    ) -> None:
        def delay(text: str) -> None:
            if text == "BAD":
                raise AnalysisError("bad text", status=3)
            if interrupt_at is not None and text == interrupt_at:
                raise interrupt

        def factory(model: str = "prons_pitch", **_: Any) -> Any:
            return make_analyzer(model, delay=delay)

        monkeypatch.setattr(cli, "Analyzer", factory)

    return install


def _lines(path: Path) -> list[dict[str, Any]]:
    return [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines()]


def test_txt_to_jsonl_keeps_order_and_empty_lines(
    tmp_path: Path, use_fake: Callable[..., None]
) -> None:
    use_fake()
    src = tmp_path / "in.txt"
    src.write_bytes("あい\r\n\nうえお\nか".encode())
    out = tmp_path / "out.jsonl"
    assert cli.main(["preprocess", str(src), "-o", str(out), "--batch-size", "2"]) == 0
    assert _lines(out) == [
        {"text": "あい", "pron": "あい"},
        {"text": "", "pron": ""},
        {"text": "うえお", "pron": "うえお"},
        {"text": "か", "pron": "か"},
    ]
    assert not (tmp_path / "out.jsonl.ckpt.json").exists()


def test_jsonl_keeps_other_fields(tmp_path: Path, use_fake: Callable[..., None]) -> None:
    use_fake()
    src = tmp_path / "in.jsonl"
    src.write_text(
        '{"id": 1, "sentence": "あ"}\n\n{"id": 2, "sentence": "いう", "x": [1]}\n', encoding="utf-8"
    )
    out = tmp_path / "out.jsonl"
    rc = cli.main(
        [
            "preprocess",
            str(src),
            "-o",
            str(out),
            "--text-field",
            "sentence",
            "--fields",
            "pron,moras",
        ]
    )
    assert rc == 0
    assert _lines(out) == [
        {"id": 1, "sentence": "あ", "pron": "あ", "moras": ["あ"]},
        {"id": 2, "sentence": "いう", "x": [1], "pron": "いう", "moras": ["い", "う"]},
    ]


def test_csv_to_csv(tmp_path: Path, use_fake: Callable[..., None]) -> None:
    use_fake()
    src = tmp_path / "in.csv"
    src.write_text('id,text\n1,"あ,い"\n2,う\n', encoding="utf-8")
    out = tmp_path / "out.csv"
    assert cli.main(["preprocess", str(src), "-o", str(out), "--fields", "pron,moras"]) == 0
    rows = list(csv.reader(io.StringIO(out.read_text(encoding="utf-8"))))
    assert rows == [
        ["id", "text", "pron", "moras"],
        ["1", "あ,い", "あ,い", "あ , い"],
        ["2", "う", "う", "う"],
    ]


def test_tsv_output_from_txt(tmp_path: Path, use_fake: Callable[..., None]) -> None:
    use_fake()
    src = tmp_path / "in.txt"
    src.write_text("あ\nい\n", encoding="utf-8")
    out = tmp_path / "out.tsv"
    rc = cli.main(["preprocess", str(src), "-o", str(out), "--output-format", "tsv"])
    assert rc == 0
    assert out.read_text(encoding="utf-8") == "text\tpron\nあ\tあ\nい\tい\n"


def test_existing_output_needs_overwrite(tmp_path: Path, use_fake: Callable[..., None]) -> None:
    use_fake()
    src = tmp_path / "in.txt"
    src.write_text("あ\n", encoding="utf-8")
    out = tmp_path / "out.jsonl"
    out.write_text("old\n", encoding="utf-8")
    assert cli.main(["preprocess", str(src), "-o", str(out)]) == 2
    assert out.read_text(encoding="utf-8") == "old\n"
    assert cli.main(["preprocess", str(src), "-o", str(out), "--overwrite"]) == 0
    assert _lines(out) == [{"text": "あ", "pron": "あ"}]


@pytest.mark.parametrize(
    ("mode", "rc", "expected"),
    [
        ("record", 0, ["あ", None, "い"]),
        ("skip", 0, ["あ", "い"]),
        ("fail", 1, ["あ"]),
    ],
)
def test_on_error(
    tmp_path: Path, use_fake: Callable[..., None], mode: str, rc: int, expected: list[Any]
) -> None:
    use_fake()
    src = tmp_path / "in.txt"
    src.write_text("あ\nBAD\nい\n", encoding="utf-8")
    out = tmp_path / "out.jsonl"
    args = ["preprocess", str(src), "-o", str(out), "--on-error", mode, "--batch-size", "1"]
    assert cli.main(args) == rc
    got = _lines(out)
    assert [r.get("pron") for r in got] == expected
    if mode == "record":
        assert "bad text" in got[1]["error"]


def test_resume_continues_from_checkpoint(tmp_path: Path, use_fake: Callable[..., None]) -> None:
    texts = [f"文{i}" for i in range(50)]
    src = tmp_path / "in.txt"
    src.write_text("\n".join(texts) + "\n", encoding="utf-8")
    clean = tmp_path / "clean.jsonl"
    use_fake()
    assert cli.main(["preprocess", str(src), "-o", str(clean)]) == 0

    out = tmp_path / "out.jsonl"
    ckpt = tmp_path / "out.jsonl.ckpt.json"
    args = ["preprocess", str(src), "-o", str(out), "--batch-size", "4", "--checkpoint-every", "5"]
    use_fake(interrupt_at="文37")
    assert cli.main(args) == 130
    with open(out, "ab") as f:
        f.write(b'{"partial": tru')  # junk after the checkpoint is dropped
    # Without --resume the existing output is protected.
    use_fake()
    assert cli.main(args) == 2
    assert cli.main([*args, "--resume"]) == 0
    assert out.read_bytes() == clean.read_bytes()
    assert not ckpt.exists()


def test_resume_rejects_changed_options(tmp_path: Path, use_fake: Callable[..., None]) -> None:
    src = tmp_path / "in.txt"
    src.write_text("あ\nい\nう\n", encoding="utf-8")
    out = tmp_path / "out.jsonl"
    use_fake(interrupt_at="う")
    args = ["preprocess", str(src), "-o", str(out), "--batch-size", "1", "--checkpoint-every", "1"]
    assert cli.main(args) == 130
    use_fake()
    assert cli.main([*args, "--resume", "--fields", "pron,moras"]) == 2
    assert cli.main([*args, "--resume"]) == 0
    assert [r["pron"] for r in _lines(out)] == ["あ", "い", "う"]


def test_limit_and_bad_arguments(tmp_path: Path, use_fake: Callable[..., None]) -> None:
    use_fake()
    src = tmp_path / "in.txt"
    src.write_text("あ\nい\nう\n", encoding="utf-8")
    out = tmp_path / "out.jsonl"
    assert cli.main(["preprocess", str(src), "-o", str(out), "--limit", "2"]) == 0
    assert len(_lines(out)) == 2
    assert cli.main(["preprocess", str(src), "-o", str(out), "--overwrite", "--fields", "pos"]) == 2
    assert cli.main(["preprocess", str(src), "-o", str(out), "--batch-size", "0"]) == 2
    bad = tmp_path / "bad.jsonl"
    bad.write_text("{not json}\n", encoding="utf-8")
    assert cli.main(["preprocess", str(bad), "-o", str(tmp_path / "o.jsonl")]) == 2


def test_analyze_command(use_fake: Callable[..., None], capsys: pytest.CaptureFixture[str]) -> None:
    use_fake()
    assert cli.main(["analyze", "あい", "--fields", "pron"]) == 0
    assert json.loads(capsys.readouterr().out) == {"text": "あい", "pron": "あい"}
    assert cli.main(["analyze", "う"]) == 0
    full = json.loads(capsys.readouterr().out)
    assert full["text"] == "う"
    assert "tokens" in full


def test_sigterm_checkpoints_and_resumes(tmp_path: Path, use_fake: Callable[..., None]) -> None:
    texts = [f"文{i}" for i in range(40)]
    src = tmp_path / "in.txt"
    src.write_text("\n".join(texts) + "\n", encoding="utf-8")
    clean = tmp_path / "clean.jsonl"
    use_fake()
    assert cli.main(["preprocess", str(src), "-o", str(clean)]) == 0
    out = tmp_path / "out.jsonl"
    args = ["preprocess", str(src), "-o", str(out), "--batch-size", "4", "--checkpoint-every", "5"]
    use_fake(interrupt_at="文23", interrupt=cli._Terminated)
    assert cli.main(args) == 143
    assert (tmp_path / "out.jsonl.ckpt.json").exists()
    use_fake()
    assert cli.main([*args, "--resume"]) == 0
    assert out.read_bytes() == clean.read_bytes()


def test_sigterm_handler_is_installed_and_restored() -> None:
    import signal

    before = signal.getsignal(signal.SIGTERM)
    with cli._sigterm_as_interrupt():
        assert signal.getsignal(signal.SIGTERM) is cli._raise_terminated
        with pytest.raises(cli._Terminated):
            signal.raise_signal(signal.SIGTERM)
    assert signal.getsignal(signal.SIGTERM) == before


def test_bad_user_dict_is_a_usage_error(
    tmp_path: Path, use_fake: Callable[..., None], capsys: pytest.CaptureFixture[str]
) -> None:
    use_fake()
    src = tmp_path / "in.txt"
    src.write_text("あい\n", encoding="utf-8")
    out = tmp_path / "out.jsonl"
    missing = str(tmp_path / "missing.tsv")
    assert cli.main(["preprocess", str(src), "-o", str(out), "--user-dict", missing]) == 2
    bad = tmp_path / "bad.tsv"
    bad.write_text("a\tb\tc\td\n", encoding="utf-8")
    assert cli.main(["preprocess", str(src), "-o", str(out), "--user-dict", str(bad)]) == 2
    assert cli.main(["analyze", "あい", "--user-dict", str(bad)]) == 2
    assert "--user-dict" in capsys.readouterr().err
    assert not out.exists()


# --------------------------------------------------------------------------- --cache


@pytest.fixture
def counting_fake(monkeypatch: pytest.MonkeyPatch, make_analyzer: Callable[..., Any]) -> list[str]:
    """Fake analyzer that records every text it analyzes."""
    seen: list[str] = []

    def delay(text: str) -> None:
        seen.append(text)
        if text == "BAD":
            raise AnalysisError("bad text", status=3)

    def factory(model: str = "prons_pitch", **_: Any) -> Any:
        return make_analyzer(model, delay=delay)

    monkeypatch.setattr(cli, "Analyzer", factory)
    return seen


def _run(src: Path, out: Path, *extra: str) -> int:
    return cli.main(["preprocess", str(src), "-o", str(out), "--overwrite", *extra])


def test_cache_reuses_results(
    tmp_path: Path, counting_fake: list[str], capsys: pytest.CaptureFixture[str]
) -> None:
    texts = [f"あ{i % 7}" for i in range(50)] + ["", "いう"]
    src = tmp_path / "in.txt"
    src.write_text("\n".join(texts) + "\n", encoding="utf-8")
    cache = tmp_path / "c" / "cache.sqlite"
    args = ("--cache", str(cache), "--batch-size", "2", "--fields", "pron,moras")

    assert _run(src, tmp_path / "plain.jsonl", "--fields", "pron,moras") == 0
    counting_fake.clear()
    assert _run(src, tmp_path / "cold.jsonl", *args) == 0
    assert len(counting_fake) == len(texts)  # duplicates in one chunk are analyzed twice
    assert "cache: 0 hits" in capsys.readouterr().err
    counting_fake.clear()
    assert _run(src, tmp_path / "warm.jsonl", *args) == 0
    assert counting_fake == []
    assert f"cache: {len(texts)} hits, 0 misses" in capsys.readouterr().err

    plain = (tmp_path / "plain.jsonl").read_bytes()
    assert (tmp_path / "cold.jsonl").read_bytes() == plain
    assert (tmp_path / "warm.jsonl").read_bytes() == plain


def test_cache_namespaces_and_errors(tmp_path: Path, counting_fake: list[str]) -> None:
    src = tmp_path / "in.txt"
    src.write_text("あ\nBAD\nい\n", encoding="utf-8")
    cache = tmp_path / "cache.sqlite"
    out = tmp_path / "out.jsonl"
    assert _run(src, out, "--cache", str(cache), "--on-error", "record") == 0
    counting_fake.clear()
    # Errors are not cached; other fields are another namespace.
    assert _run(src, out, "--cache", str(cache), "--on-error", "record") == 0
    assert counting_fake == ["BAD"]
    counting_fake.clear()
    assert _run(src, out, "--cache", str(cache), "--fields", "moras") == 1  # BAD fails
    assert "あ" in counting_fake
    counting_fake.clear()
    assert _run(src, out, "--cache", str(cache), "--model", "readings", "--on-error", "skip") == 0
    assert "あ" in counting_fake


def test_cache_with_csv_and_partial_runs(tmp_path: Path, counting_fake: list[str]) -> None:
    src = tmp_path / "in.csv"
    src.write_text("id,text\n" + "".join(f"{i},か{i}\n" for i in range(30)), encoding="utf-8")
    cache = tmp_path / "cache.sqlite"
    assert _run(src, tmp_path / "plain.csv") == 0
    assert _run(src, tmp_path / "a.csv", "--cache", str(cache), "--limit", "10") == 0
    counting_fake.clear()
    out = tmp_path / "b.csv"
    assert _run(src, out, "--cache", str(cache), "--batch-size", "4") == 0
    assert counting_fake == [f"か{i}" for i in range(10, 30)]  # the first 10 came from the cache
    assert out.read_bytes() == (tmp_path / "plain.csv").read_bytes()


def test_bad_cache_path_is_a_usage_error(
    tmp_path: Path, counting_fake: list[str], capsys: pytest.CaptureFixture[str]
) -> None:
    src = tmp_path / "in.txt"
    src.write_text("あ\n", encoding="utf-8")
    bad = tmp_path / "not-a-db"
    bad.write_bytes(b"this is not sqlite" * 100)
    assert _run(src, tmp_path / "o.jsonl", "--cache", str(bad)) == 2
    assert "--cache" in capsys.readouterr().err


# --------------------------------------------------------------------------- checkpoint provenance


def _interrupted_run(
    tmp_path: Path, use_fake: Callable[..., None], *extra: str, n: int = 30, at: int = 17
) -> tuple[Path, Path, list[str]]:
    """Start a run that is interrupted at record ``at``; return (input, output, args)."""
    src = tmp_path / "in.txt"
    src.write_text("".join(f"文{i}\n" for i in range(n)), encoding="utf-8")
    out = tmp_path / "out.jsonl"
    args = [
        "preprocess",
        str(src),
        "-o",
        str(out),
        "--batch-size",
        "2",
        "--checkpoint-every",
        "3",
        *extra,
    ]
    use_fake(interrupt_at=f"文{at}")
    assert cli.main(args) == 130
    use_fake()
    return src, out, args


def _clean_output(tmp_path: Path, src: Path, *extra: str) -> bytes:
    clean = tmp_path / "clean.jsonl"
    assert cli.main(["preprocess", str(src), "-o", str(clean), "--overwrite", *extra]) == 0
    return clean.read_bytes()


def test_checkpoint_records_model_and_versions(
    tmp_path: Path, use_fake: Callable[..., None]
) -> None:
    from pymecari import __version__, models

    _interrupted_run(tmp_path, use_fake, "--fields", "pron,moras")
    ckpt = json.loads((tmp_path / "out.jsonl.ckpt.json").read_text(encoding="utf-8"))
    assert ckpt["checkpoint_version"] == cli.CHECKPOINT_VERSION
    s = ckpt["settings"]
    assert s["model"] == {
        "name": "prons_pitch",
        "file": None,
        "release": models.MODEL_RELEASE,
        "sha256": models.MODELS["prons_pitch"].sha256,
    }
    assert s["pymecari"] == __version__
    assert set(s["native"]) == {"build", "abi_minor_version"}
    assert s["output"]["fields"] == ["pron", "moras"]
    assert s["input"]["format"] == "txt"
    assert s["input"]["size"] > 0
    assert ckpt["records"] > 0
    assert ckpt["complete"] is False


_CHANGES = {
    "model": "model.sha256",
    "pymecari": "pymecari:",
    "native": "native.build",
    "options": "output.prosody_style",
}


@pytest.mark.parametrize("change", sorted(_CHANGES))
def test_resume_refuses_other_model_library_or_options(
    tmp_path: Path,
    use_fake: Callable[..., None],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    change: str,
) -> None:
    import dataclasses

    from pymecari import models

    _, out, args = _interrupted_run(tmp_path, use_fake, "--fields", "pron,prosody")
    before = out.read_bytes()
    if change == "model":  # e.g. pymecari upgraded to a newer model release
        spec = dataclasses.replace(models.MODELS["prons_pitch"], sha256="0" * 64)
        monkeypatch.setitem(models.MODELS, "prons_pitch", spec)
    elif change == "pymecari":
        monkeypatch.setattr(cli, "_package_version", lambda: "99.0.0")
    elif change == "native":
        monkeypatch.setattr(cli, "_native_build_info", lambda: {"version": "99.0.0"})
    else:
        args += ["--prosody-style", "espnet"]
    capsys.readouterr()
    assert cli.main([*args, "--resume"]) == 2
    assert _CHANGES[change] in capsys.readouterr().err
    assert out.read_bytes() == before  # nothing written


def test_resume_refuses_replaced_model_file(
    tmp_path: Path, use_fake: Callable[..., None], capsys: pytest.CaptureFixture[str]
) -> None:
    model = tmp_path / "my_model.bin"
    model.write_bytes(b"model v1")
    _, _, args = _interrupted_run(tmp_path, use_fake, "--model-path", str(model))
    model.write_bytes(b"model v2")  # same path, other contents
    capsys.readouterr()
    assert cli.main([*args, "--resume"]) == 2
    assert "model.sha256" in capsys.readouterr().err
    model.write_bytes(b"model v1")
    assert cli.main([*args, "--resume"]) == 0


def test_resume_refuses_changed_user_dict(
    tmp_path: Path, use_fake: Callable[..., None], capsys: pytest.CaptureFixture[str]
) -> None:
    udict = tmp_path / "dict.tsv"
    udict.write_text("猫\tねこ\n", encoding="utf-8")  # not in the input
    _, _, args = _interrupted_run(tmp_path, use_fake, "--user-dict", str(udict))
    udict.write_text("猫\tにゃん\n", encoding="utf-8")
    capsys.readouterr()
    assert cli.main([*args, "--resume"]) == 2
    assert "user_dict_sha256" in capsys.readouterr().err


def test_resume_refuses_changed_input(
    tmp_path: Path, use_fake: Callable[..., None], capsys: pytest.CaptureFixture[str]
) -> None:
    src, _, args = _interrupted_run(tmp_path, use_fake)
    with open(src, "a", encoding="utf-8") as f:
        f.write("追加\n")
    capsys.readouterr()
    assert cli.main([*args, "--resume"]) == 2
    assert "input.size" in capsys.readouterr().err


@pytest.mark.parametrize("cache", [False, True])
def test_resumed_output_equals_uninterrupted_output(
    tmp_path: Path, use_fake: Callable[..., None], cache: bool
) -> None:
    extra = ["--fields", "pron,moras,accent"]
    if cache:
        extra += ["--cache", str(tmp_path / "cache.sqlite")]
    src, out, args = _interrupted_run(tmp_path, use_fake, *extra, n=40, at=29)
    assert cli.main([*args, "--resume"]) == 0
    assert out.read_bytes() == _clean_output(tmp_path, src, "--fields", "pron,moras,accent")


def test_old_and_damaged_checkpoints_are_refused(
    tmp_path: Path, use_fake: Callable[..., None], capsys: pytest.CaptureFixture[str]
) -> None:
    _, _, args = _interrupted_run(tmp_path, use_fake)
    ckpt = tmp_path / "out.jsonl.ckpt.json"
    v1 = {
        "fingerprint": {"input": "x", "settings_sha256": "y"},
        "settings": {"version": 1, "model": "prons_pitch", "fields": ["pron"]},
        "records": 3,
        "output_bytes": 10,
    }
    for content, message in [
        (json.dumps(v1), "checkpoint format 1"),
        ('{"records": 3, "out', "cannot read"),
        (b"\xff\xfe".decode("latin-1"), "cannot read"),
        (json.dumps({"checkpoint_version": 99}), "newer pymecari"),
        ("[]", "not a pymecari checkpoint"),
    ]:
        good = ckpt.read_bytes()
        ckpt.write_text(content, encoding="utf-8")
        capsys.readouterr()
        assert cli.main([*args, "--resume"]) == 2, content
        assert message in capsys.readouterr().err
        ckpt.write_bytes(good)
    data = json.loads(ckpt.read_text(encoding="utf-8"))
    data["records"] = -1
    ckpt.write_text(json.dumps(data), encoding="utf-8")
    assert cli.main([*args, "--resume"]) == 2
    assert "damaged" in capsys.readouterr().err


def test_limit_and_resume(tmp_path: Path, use_fake: Callable[..., None]) -> None:
    use_fake()
    src = tmp_path / "in.txt"
    src.write_text("".join(f"文{i}\n" for i in range(12)), encoding="utf-8")
    out = tmp_path / "out.jsonl"
    args = ["preprocess", str(src), "-o", str(out), "--keep-checkpoint"]
    assert cli.main([*args, "--limit", "5"]) == 0
    assert len(_lines(out)) == 5
    ckpt = json.loads((tmp_path / "out.jsonl.ckpt.json").read_text(encoding="utf-8"))
    assert (ckpt["complete"], ckpt["input_exhausted"], ckpt["records"]) == (True, False, 5)
    # The same or a smaller limit: nothing to do / refused.
    assert cli.main([*args, "--limit", "5", "--resume"]) == 0
    assert cli.main([*args, "--limit", "3", "--resume"]) == 2
    assert len(_lines(out)) == 5
    # A larger limit, then no limit, continue the same output.
    assert cli.main([*args, "--limit", "8", "--resume"]) == 0
    assert len(_lines(out)) == 8
    assert cli.main([*args, "--resume"]) == 0
    assert out.read_bytes() == _clean_output(tmp_path, src)
    ckpt = json.loads((tmp_path / "out.jsonl.ckpt.json").read_text(encoding="utf-8"))
    assert (ckpt["complete"], ckpt["input_exhausted"], ckpt["records"]) == (True, True, 12)
    assert cli.main([*args, "--resume"]) == 0  # already complete
    # A limit larger than the input reads it to the end.
    assert cli.main([*args, "--overwrite", "--limit", "100"]) == 0
    ckpt = json.loads((tmp_path / "out.jsonl.ckpt.json").read_text(encoding="utf-8"))
    assert (ckpt["input_exhausted"], ckpt["records"]) == (True, 12)


def test_metadata_file(tmp_path: Path, use_fake: Callable[..., None]) -> None:
    use_fake()
    src = tmp_path / "in.txt"
    src.write_text("あ\nBAD\nい\n", encoding="utf-8")
    out = tmp_path / "out.jsonl"
    args = ["preprocess", str(src), "-o", str(out), "--on-error", "record"]
    assert cli.main(args) == 0
    meta = json.loads((tmp_path / "out.jsonl.meta.json").read_text(encoding="utf-8"))
    assert meta["pymecari_preprocess_meta"] == cli.META_VERSION
    assert (meta["records"], meta["errors"], meta["input_exhausted"]) == (3, 1, True)
    assert meta["settings"]["output"]["on_error"] == "record"
    assert meta["settings"]["model"]["name"] == "prons_pitch"
    # --overwrite replaces it; --no-meta removes the stale one and writes none.
    assert cli.main([*args, "--overwrite", "--no-meta"]) == 0
    assert not (tmp_path / "out.jsonl.meta.json").exists()


def test_fresh_run_discards_a_stale_checkpoint(
    tmp_path: Path, use_fake: Callable[..., None]
) -> None:
    src, out, args = _interrupted_run(tmp_path, use_fake)
    ckpt = tmp_path / "out.jsonl.ckpt.json"
    assert ckpt.exists()
    use_fake(interrupt_at="文3")  # interrupted before the first periodic checkpoint
    assert cli.main([*args, "--overwrite"]) == 130
    data = json.loads(ckpt.read_text(encoding="utf-8"))
    assert data["records"] < 3  # the checkpoint of the new run, not the old one
    use_fake()
    assert cli.main([*args, "--resume"]) == 0
    assert out.read_bytes() == _clean_output(tmp_path, src)


def test_resume_restores_error_count(tmp_path: Path, use_fake: Callable[..., None]) -> None:
    src = tmp_path / "in.txt"
    src.write_text("BAD\nあ\nい\nう\nBAD\nえ\n", encoding="utf-8")
    out = tmp_path / "out.jsonl"
    args = ["preprocess", str(src), "-o", str(out), "--on-error", "record"]
    args += ["--batch-size", "1", "--checkpoint-every", "1"]
    use_fake(interrupt_at="う")
    assert cli.main(args) == 130
    use_fake()
    assert cli.main([*args, "--resume"]) == 0
    meta = json.loads((tmp_path / "out.jsonl.meta.json").read_text(encoding="utf-8"))
    assert meta["errors"] == 2
