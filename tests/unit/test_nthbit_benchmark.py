from __future__ import annotations

import os
from pathlib import Path

import pytest
from benchmarks import bench_nthbit


def test_cpp_source_compares_both_gloop_paths() -> None:
    assert "elias_fano::Nthbit(input.value, input.rank)" in bench_nthbit.CPP_SOURCE
    assert "elias_fano::nthbit_internal::NthbitSlow" in bench_nthbit.CPP_SOURCE
    assert "mismatch at index" in bench_nthbit.CPP_SOURCE


def test_compile_command_uses_materialized_external_trees(tmp_path: Path) -> None:
    command = bench_nthbit.make_compile_command(
        "clang++",
        tmp_path / "bench.cc",
        tmp_path / "bench",
        Path("/external/gloop+"),
        Path("/external/abseil-cpp+"),
        enable_bmi2=True,
    )
    assert command[0] == "clang++"
    assert "-mbmi2" in command
    assert "-I" + os.fspath(Path("/external/gloop+")) in command
    assert "-I" + os.fspath(Path("/external/abseil-cpp+")) in command
    assert os.fspath(Path("/external/gloop+") / "gloop/util/coding/elias_fano/nthbit.cc") in command
    assert (
        os.fspath(Path("/external/abseil-cpp+") / "absl/base/internal/cpu_detect_x86.cc") in command
    )
    assert command[-2:] == ["-o", str(tmp_path / "bench")]


def test_run_benchmark_rejects_unknown_architecture(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="architecture"):
        bench_nthbit.run_benchmark(
            compiler="clang++",
            gloop_root=tmp_path,
            abseil_root=tmp_path,
            architecture="x86",
            iterations=1,
            rounds=1,
            seed=0,
            enable_bmi2=False,
        )


def test_cpu_info_has_machine() -> None:
    info = bench_nthbit.cpu_info()
    assert info["machine"]
