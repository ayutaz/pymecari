"""Verify CPU Spaces locally and/or execute every notebook cell in order.

Run in a dedicated venv: notebook pip cells install the released pymecari pin.
Optional tools: gradio/gradio-client for Spaces; nbclient/nbformat/ipykernel/pip
for the notebook. Use examples/spaces/requirements.txt and install datasets too.
No hosted Space, public Gradio share, or hosted Colab execution is performed.

    python scripts/verify_examples.py --spaces --notebook --out .cache/examples
    python scripts/verify_examples.py --notebook --notebook-local --out .cache/examples-rc
"""

from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import os
import platform
import socket
import sys
import tempfile
from pathlib import Path
from typing import Any


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def spaces(root: Path) -> dict[str, Any]:
    os.environ["GRADIO_ANALYTICS_ENABLED"] = "False"
    import gradio
    import httpx
    import pymecari
    from gradio_client import Client

    source = root / "examples/spaces/app.py"
    spec = importlib.util.spec_from_file_location("pymecari_spaces_verification", source)
    assert spec is not None and spec.loader is not None
    app = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(app)
    for model in app.MODELS:
        result = app.analyze("今日は良い天気です。\n東京へ。", model)
        assert len(result) == 6 and len(result[4]["results"]) == 2
        assert result[0] and result[1] and result[3]
        assert all("path" not in row["model"] for row in result[4]["results"])
        json.dumps(result[4], ensure_ascii=False)
    assert app.analyze(" \n", "prons")[4]["results"] == []
    for text, model in [
        ("x" * (app.MAX_CHARS + 1), "prons"),
        ("x\n" * 17, "prons"),
        ("x", "other"),
    ]:
        try:
            app.analyze(text, model)
        except gradio.Error:
            pass
        else:
            raise AssertionError("invalid input was accepted")
    assert app.demo._queue.max_size == 16 and not app.demo.api_open
    assert all(
        fn.concurrency_id == "analysis" and fn.concurrency_limit == 1
        for fn in app.demo.fns.values()
        if fn.fn == app.analyze
    )
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    try:
        app.demo.launch(
            server_name="127.0.0.1",
            server_port=port,
            share=False,
            prevent_thread_lock=True,
            quiet=True,
        )
        assert httpx.get(f"http://127.0.0.1:{port}/").status_code == 200
        client = Client(f"http://127.0.0.1:{port}", verbose=False)
        jobs = [
            client.submit("東京へ。", m, api_name="/analyze") for m in ["prons_pitch", "readings"]
        ]
        for job in jobs:
            response = job.result(timeout=120)
            assert len(response) == 6 and len(response[4]["results"]) == 1
    finally:
        app.demo.close()
        pymecari.close_shared_analyzers()
    return {
        "pymecari": pymecari.__version__,
        "gradio": gradio.__version__,
        "models_tested": app.MODELS,
        "request_validation": True,
        "local_http_queue_smoke": True,
        "hosted_space": False,
        "source_sha256": digest(source),
    }


def notebook(
    root: Path, output: Path, *, local_source: Path | None = None, installed: bool = False
) -> dict[str, Any]:
    import nbformat
    from jupyter_client import KernelManager
    from jupyter_client.kernelspec import KernelSpecManager
    from nbclient import NotebookClient

    source = root / "examples/colab/pymecari_quickstart.ipynb"
    document = nbformat.read(source, as_version=4)
    if installed or local_source is not None:
        # Replace only the install cell of the execution copy, leaving the
        # user-facing notebook pinned to the latest release.
        if installed:
            import pymecari

            if "site-packages" not in Path(pymecari.__file__).parts:
                raise RuntimeError("verification requires a wheel installed in site-packages")
            install = f"import pymecari\nassert pymecari.__version__ == {pymecari.__version__!r}\n"
        else:
            assert local_source is not None
            package = local_source.resolve().as_posix()
            install = f'%pip install -q -e "{package}[parquet]"\n'
        install_cell = False
        for cell in document.cells:
            if cell.cell_type != "code":
                continue
            lines = cell.source.splitlines(keepends=True)
            if any("%pip install" in line and "pymecari" in line for line in lines):
                cell.source = install
                install_cell = True
                break
        if not install_cell:
            raise RuntimeError("notebook has no pymecari install cell")
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        spec_root = work / "kernels"
        kernel = spec_root / "pymecari-verification"
        kernel.mkdir(parents=True)
        (kernel / "kernel.json").write_text(
            json.dumps(
                {
                    "argv": [
                        sys.executable,
                        "-X",
                        "utf8",
                        "-m",
                        "ipykernel_launcher",
                        "-f",
                        "{connection_file}",
                    ],
                    "display_name": "Temporary pymecari verification",
                    "language": "python",
                }
            ),
            encoding="utf-8",
        )
        manager = KernelManager(
            kernel_name="pymecari-verification",
            kernel_spec_manager=KernelSpecManager(kernel_dirs=[str(spec_root)]),
        )
        client = NotebookClient(
            document, km=manager, timeout=300, resources={"metadata": {"path": str(work)}}
        )
        try:
            client.execute()
        finally:
            if manager.has_kernel:
                manager.shutdown_kernel(now=True)
    cells = [c for c in document.cells if c.cell_type == "code"]
    assert all(c.execution_count is not None for c in cells)
    assert not any(o.output_type == "error" for c in cells for o in c.outputs)
    nbformat.write(document, output / "executed.ipynb")  # local artifact, may contain local paths
    return {
        "executed_code_cells": len(cells),
        "all_cells_passed": True,
        "hosted_colab": False,
        "package_source": "installed"
        if installed
        else "local"
        if local_source is not None
        else "released",
        "source_sha256": digest(source),
    }


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--spaces", action="store_true")
    ap.add_argument("--notebook", action="store_true")
    source = ap.add_mutually_exclusive_group()
    source.add_argument("--notebook-installed", action="store_true", help="use the installed wheel")
    source.add_argument(
        "--notebook-local",
        action="store_true",
        help="replace the notebook's released install with an editable local checkout",
    )
    ap.add_argument("--out", type=Path, default=Path(".cache/examples"))
    args = ap.parse_args()
    if not (args.spaces or args.notebook):
        ap.error("choose --spaces and/or --notebook")
    if (args.notebook_local or args.notebook_installed) and not args.notebook:
        ap.error("notebook source options require --notebook")
    args.out.mkdir(parents=True, exist_ok=True)
    root = Path(__file__).resolve().parents[1]
    result = {"platform": platform.platform(), "python": platform.python_version()}
    if args.spaces:
        result["spaces"] = spaces(root)
    if args.notebook:
        result["notebook"] = notebook(
            root,
            args.out,
            local_source=root if args.notebook_local else None,
            installed=args.notebook_installed,
        )
    (args.out / "summary.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
    print("Example checks passed locally; hosted Spaces / Colab remain unverified.")


if __name__ == "__main__":
    main()
