"""Stage a private, local training kit from a trusted pymecari Bazel workspace."""

from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import shutil
import tarfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TOOLS = ("mecari_train_main", "tools/quantize_model_main")
ICU = Path("_main/mecari/bazel/icudt78l.dat")


def prepare(workspace: Path, output: Path) -> None:
    upstream = (ROOT / "native/UPSTREAM_COMMIT").read_text().strip()
    if (workspace / "pymecari_native/UPSTREAM_COMMIT").read_text().strip() != upstream:
        raise ValueError("Bazel workspace has a different Mecari pin")
    source = workspace / "bazel-bin/mecari"
    data = source / "mecari_train_main.runfiles" / ICU
    if not data.is_file() or not all((source / key).is_file() for key in TOOLS):
        raise ValueError("build the training and quantization targets first")
    output.mkdir(mode=0o700)
    inputs = {}
    for key in TOOLS:
        binary = output / "bin" / Path(key).name
        binary.parent.mkdir(exist_ok=True)
        shutil.copy2(source / key, binary)
        inputs[key] = {"sha256": hashlib.sha256(binary.read_bytes()).hexdigest()}
    icu = output / "runfiles" / ICU
    icu.parent.mkdir(parents=True)
    shutil.copy2(data, icu)
    shutil.copytree(ROOT / "licenses", output / "licenses")
    shutil.copy2(workspace / "LICENSE", output / "licenses/mecari-LICENSE")
    for f in ("LICENSE", "THIRD_PARTY_NOTICES.md"):
        shutil.copy2(ROOT / f, output / f)
    report = {
        "format": "pymecari-training-kit-v1",
        "upstream": upstream,
        "inputs": inputs,
        "icu_sha256": hashlib.sha256(icu.read_bytes()).hexdigest(),
    }
    (output / "tools.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")


def pack(root: Path, archive: Path) -> str:
    """Package only the staged executables, runfiles and notices, with stable metadata."""
    expected = {
        "LICENSE",
        "THIRD_PARTY_NOTICES.md",
        "tools.json",
        f"runfiles/{ICU.as_posix()}",
        *(f"bin/{Path(tool).name}" for tool in TOOLS),
        *(f"licenses/{f.name}" for f in (ROOT / "licenses").iterdir() if f.is_file()),
        "licenses/mecari-LICENSE",
    }
    files = set()
    for entry in root.rglob("*"):
        if entry.is_symlink() or not (entry.is_file() or entry.is_dir()):
            raise ValueError("refusing non-regular training kit member")
        if entry.is_file():
            files.add(entry.relative_to(root).as_posix())
    if files != expected:
        raise ValueError("unexpected or missing training kit files")
    if not archive.name.endswith(".tar.gz"):
        raise ValueError("expected a .tar.gz destination")
    checksum = archive.with_name(archive.name + ".sha256")
    if checksum.exists():
        raise FileExistsError(checksum)
    with (
        archive.open("xb") as raw,
        gzip.GzipFile(filename="", mode="wb", fileobj=raw, mtime=0) as gz,
    ):
        with tarfile.open(fileobj=gz, mode="w|", format=tarfile.USTAR_FORMAT) as tar:
            for name in sorted(files):
                source = root / name
                info = tarfile.TarInfo("pymecari-training/" + name)
                info.mode = 0o755 if name.startswith("bin/") else 0o644
                info.size = source.stat().st_size
                with source.open("rb") as stream:
                    tar.addfile(info, stream)
    with archive.open("rb") as stream:
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
    with checksum.open("x", encoding="utf-8", newline="\n") as stream:
        stream.write(f"{digest}  {archive.name}\n")
    return digest


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workspace", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--archive", type=Path, help="also create a new .tar.gz and SHA-256 file")
    args = parser.parse_args()
    prepare(args.workspace, args.output)
    if args.archive:
        print(pack(args.output, args.archive))


if __name__ == "__main__":
    main()
