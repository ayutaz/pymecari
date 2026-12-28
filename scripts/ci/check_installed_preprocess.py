"""Offline installed-wheel round trip. Requires PyArrow and the cached models."""

import hashlib
import json
import lzma
import os
import subprocess
import sys
import tempfile
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq

import pymecari

assert "site-packages" in pymecari.__file__, pymecari.__file__
if sys.flags.optimize or os.environ.get("PYMECARI_NATIVE_LIB"):
    raise SystemExit("Run without -O or a native override")
os.environ["PYMECARI_OFFLINE"] = "1"


def main():
    """Run each command in a new interpreter with an isolated import path."""

    def run(*args, env=None):
        p = subprocess.run(
            [sys.executable, "-I", "-X", "utf8", "-m", "pymecari", *map(str, args)],
            capture_output=True,
            check=False,
            timeout=125,
            env=env,
        )
        if p.returncode != 0:
            raise RuntimeError((args[0], p.returncode))
        return p.stdout

    with tempfile.TemporaryDirectory(prefix="点字 test ") as scratch:
        root = Path(scratch)
        first, second, out, rev, retry, rx = [
            root / s
            for s in (
                "a.jsonl.xz",
                "b.jsonl.xz",
                "点字.parquet",
                "reverse.arrow",
                "retry.jsonl",
                "retried.jsonl",
            )
        ]
        texts = ["東京の23区", "京都へ行く", "三百五十五円", "平成"] * 20
        for offset, file in [(0, first), (40, second)]:
            rows = [
                {"id": i, "text": texts[i], "nested": [1, None]} for i in range(offset, offset + 40)
            ]
            file.write_bytes(lzma.compress("\n".join(map(json.dumps, rows)).encode()))
        args = [
            "preprocess",
            first,
            "--input-file",
            second,
            "--fields",
            "tenji,tenji_edits,tenji_kana",
            "--model",
            "tenji",
            "--offline",
            "--keep-checkpoint",
            "--cache",
            root / "test.db",
            "-o",
            out,
        ]
        run(*args, "--workers", 2)
        table = pq.read_table(out)
        assert table.num_rows == len(texts)
        assert table["id"].to_pylist() == list(range(80))
        assert table["nested"].to_pylist() == [[1, None]] * 80
        run(*args, "--workers", 4, "--resume")
        assert table.equals(pq.read_table(out), check_metadata=True)
        empty = {**os.environ, "PYMECARI_CACHE_DIR": str(root / "empty")}
        run(
            "preprocess",
            out,
            "--fields",
            "tenji_hiragana,tenji_hiragana_edits",
            "--text-field",
            "tenji",
            "--offline",
            "--workers",
            2,
            "-o",
            rev,
            env=empty,
        )
        back = pa.ipc.open_file(str(rev)).read_all()
        assert back.select(table.schema.names).equals(table, check_metadata=True)
        assert back["tenji_hiragana"][0].as_py() == "とーきょーの　23く"
        assert not list((root / "empty").rglob("*.bin"))
        retry.write_text(
            "".join(
                json.dumps(
                    dict(
                        id=i, text=t, **({"error": "retry", "pron": "stale"} if i % 5 == 0 else {})
                    )
                )
                + "\n"
                for i, t in enumerate(texts)
            ),
            encoding="utf8",
        )
        run(
            "preprocess",
            retry,
            "--retry-errors",
            "--replace-fields",
            "--on-error",
            "record",
            "--workers",
            2,
            "-o",
            rx,
        )
        filtered = list(map(json.loads, rx.read_bytes().splitlines()))
        assert [r["id"] for r in filtered] == list(range(0, 80, 5))
        assert all("error" not in r and r["pron"] != "stale" for r in filtered)
        print(
            "installed offline 80 forward/80 model-free reverse/16 retries pass",
            hashlib.sha256(out.read_bytes()).hexdigest(),
        )


if __name__ == "__main__":
    main()
