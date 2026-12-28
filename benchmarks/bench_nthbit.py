"""Compare Gloop's Nthbit dispatch with its portable NthbitSlow fallback.

This is an evidence benchmark.  It builds a tiny program from the materialized
Gloop and Abseil trees, verifies both functions on the same deterministic input,
and reports alternating wall-time samples for each loop.  It never changes the
pymecari native target or its build configuration.

Example (Linux x86_64)::

    python benchmarks/bench_nthbit.py \
      --gloop-root /path/to/external/gloop+ \
      --abseil-root /path/to/external/abseil-cpp+ \
      --architecture x86_64 --enable-bmi2 --iterations 1000000

On AArch64 omit ``--enable-bmi2``.  The JSON result records whether the
compiled program selected the runtime hardware path.  A portable fallback is a
valid result when the host lacks the relevant instruction set. A separate
BMI2-only experiment measures explicit PDEP even when the compiler cannot
enable the upstream dispatch. It never changes the packaged implementation.
"""

from __future__ import annotations

import argparse
import json
import os
import platform
import statistics
import subprocess
import tempfile
from collections.abc import Sequence
from pathlib import Path

CPP_SOURCE = r"""
#include <chrono>
#include <cstdint>
#include <iostream>
#include <string>
#if defined(__BMI2__) && defined(__x86_64__)
#include <immintrin.h>
#endif
#include <vector>

#include "gloop/util/coding/elias_fano/nthbit.h"

namespace {

uint64_t Next(uint64_t* state) {
  uint64_t z = (*state += 0x9e3779b97f4a7c15ULL);
  z = (z ^ (z >> 30)) * 0xbf58476d1ce4e5b9ULL;
  z = (z ^ (z >> 27)) * 0x94d049bb133111ebULL;
  return z ^ (z >> 31);
}

struct Input {
  uint64_t value;
  uint64_t rank;
};

template <bool Direct>
inline uint64_t Probe(Input input) {
#if defined(__BMI2__) && defined(__x86_64__)
  if constexpr (Direct) {
    // The generated rank is always below popcount(value).
    return __builtin_ctzll(_pdep_u64(uint64_t{1} << input.rank, input.value));
  }
#endif
  return elias_fano::Nthbit(input.value, input.rank);
}

template <bool Direct>
uint64_t RunNthbit(const std::vector<Input>& inputs, bool slow) {
  volatile uint64_t sink = 0;
  for (const Input& input : inputs) {
    sink ^= slow ? elias_fano::nthbit_internal::NthbitSlow(input.value,
                                                            input.rank)
                 : Probe<Direct>(input);
  }
  return sink;
}

bool CheckAgreement(const std::vector<Input>& inputs) {
  for (size_t i = 0; i < inputs.size(); ++i) {
    const uint64_t fast = elias_fano::Nthbit(inputs[i].value, inputs[i].rank);
    const uint64_t slow =
        elias_fano::nthbit_internal::NthbitSlow(inputs[i].value, inputs[i].rank);
    if (fast != slow) {
      std::cerr << "mismatch at index " << i << ": " << fast << " != " << slow
                << "\n";
      return false;
    }
  }
  return true;
}

}  // namespace

template <bool Direct>
int Measure(char** argv) {
  const uint64_t iterations = std::stoull(argv[1]);
  uint64_t state = std::stoull(argv[2]);
  std::vector<Input> inputs;
  inputs.reserve(iterations);
  for (uint64_t i = 0; i < iterations; ++i) {
    uint64_t value = Next(&state);
    if (value == 0) value = 1;
    const uint64_t count = __builtin_popcountll(value);
    inputs.push_back(Input{value, Next(&state) % count});
  }

  if (!CheckAgreement(inputs)) {
    return 2;
  }

  if constexpr (Direct) {
    for (const auto& input : inputs) {
      if (Probe<true>(input) != Probe<false>(input)) return 3;
    }
  }
  const uint64_t rounds = std::stoull(argv[3]);
  std::vector<double> fast_ns_rounds;
  std::vector<double> slow_ns_rounds;
  fast_ns_rounds.reserve(rounds);
  slow_ns_rounds.reserve(rounds);
  uint64_t checksum = 0;
  RunNthbit<Direct>(inputs, false);
  RunNthbit<Direct>(inputs, true);
  for (uint64_t round = 0; round < rounds; ++round) {
    const auto start_first = std::chrono::steady_clock::now();
    const uint64_t first = RunNthbit<Direct>(inputs, round % 2 != 0);
    const auto end_first = std::chrono::steady_clock::now();
    const auto start_second = std::chrono::steady_clock::now();
    const uint64_t second = RunNthbit<Direct>(inputs, round % 2 == 0);
    const auto end_second = std::chrono::steady_clock::now();
    const double first_ns = std::chrono::duration<double, std::nano>(
                                end_first - start_first).count();
    const double second_ns = std::chrono::duration<double, std::nano>(
                                 end_second - start_second).count();
    if (round % 2 == 0) {
      fast_ns_rounds.push_back(first_ns);
      slow_ns_rounds.push_back(second_ns);
    } else {
      slow_ns_rounds.push_back(first_ns);
      fast_ns_rounds.push_back(second_ns);
    }
    if (first != second) return 4;
    checksum = first;
  }

#if defined(ELIAS_FANO_INTERNAL_HAVE_X86_PDEP) || \
    defined(ELIAS_FANO_INTERNAL_HAVE_ARM_SVE2_BDEP)
  constexpr bool compiled_fast_path = true;
  const bool runtime_fast_path = elias_fano::nthbit_internal::kUseFastPath;
#else
  constexpr bool compiled_fast_path = false;
  constexpr bool runtime_fast_path = false;
#endif

  std::cout << "{\"iterations\":" << iterations << ",\"rounds\":" << rounds
            << ",\"compiled_fast_path\":"
            << (compiled_fast_path ? "true" : "false")
            << ",\"runtime_fast_path\":"
            << (runtime_fast_path ? "true" : "false") << ",\"checksum\":"
            << checksum << ",\"nthbit_ns_rounds\":[";
  for (size_t i = 0; i < fast_ns_rounds.size(); ++i) {
    if (i != 0) std::cout << ",";
    std::cout << fast_ns_rounds[i];
  }
  std::cout << "],\"nthbit_slow_ns_rounds\":[";
  for (size_t i = 0; i < slow_ns_rounds.size(); ++i) {
    if (i != 0) std::cout << ",";
    std::cout << slow_ns_rounds[i];
  }
  std::cout << "]}\n";
  return 0;
}

int main(int argc, char** argv) {
#if defined(__BMI2__) && defined(__x86_64__)
  if (argc == 5) return Measure<true>(argv);
#endif
  return Measure<false>(argv);
}
"""


def make_compile_command(
    compiler: str | os.PathLike[str],
    source: Path,
    binary: Path,
    gloop_root: Path,
    abseil_root: Path,
    *,
    enable_bmi2: bool = False,
) -> list[str]:
    """Return the standalone command used by the benchmark."""

    command = [
        os.fspath(compiler),
        "-std=c++20",
        "-O3",
        "-DNDEBUG",
        "-fno-exceptions",
        "-funsigned-char",
        "-DGLOOP_PORTABLE_BUILD=1",
        "-DGLOOP_I_ACKNOWLEDGE_THAT_GLOOP_DOES_NOT_SUPPORT_LIBSTDCXX=1",
        f"-I{gloop_root}",
        f"-I{abseil_root}",
        str(source),
        str(gloop_root / "gloop/util/coding/elias_fano/nthbit.cc"),
        str(abseil_root / "absl/base/internal/cpu_detect_arm.cc"),
        str(abseil_root / "absl/base/internal/cpu_detect_internal.cc"),
        str(abseil_root / "absl/base/internal/cpu_detect_other.cc"),
        str(abseil_root / "absl/base/internal/cpu_detect_ppc.cc"),
        str(abseil_root / "absl/base/internal/cpu_detect_x86.cc"),
        "-o",
        str(binary),
    ]
    if enable_bmi2:
        command.insert(4, "-mbmi2")
    return command


def run_benchmark(
    *,
    compiler: str,
    gloop_root: Path,
    abseil_root: Path,
    architecture: str,
    iterations: int,
    rounds: int,
    seed: int,
    enable_bmi2: bool,
) -> dict[str, object]:
    if architecture not in {"x86_64", "aarch64"}:
        raise ValueError("architecture must be x86_64 or aarch64")
    cpu = cpu_info()
    if cpu["machine"] != architecture:
        raise ValueError("architecture must match the host")
    if enable_bmi2 and (architecture != "x86_64" or cpu.get("bmi2_advertised") is not True):
        raise RuntimeError("--enable-bmi2 requires bmi2 in /proc/cpuinfo")
    nthbit_cc = gloop_root / "gloop/util/coding/elias_fano/nthbit.cc"
    if not nthbit_cc.is_file():
        raise FileNotFoundError(f"Gloop source not found: {nthbit_cc}")
    if not (abseil_root / "absl").is_dir():
        raise FileNotFoundError(f"Abseil include tree not found: {abseil_root}")
    with tempfile.TemporaryDirectory(prefix="pymecari-nthbit-") as temp:
        temp_path = Path(temp)
        source = temp_path / "bench_nthbit.cc"
        binary = temp_path / "bench_nthbit"
        source.write_text(CPP_SOURCE, encoding="utf-8")
        command = make_compile_command(
            compiler,
            source,
            binary,
            gloop_root,
            abseil_root,
            enable_bmi2=enable_bmi2,
        )
        try:
            subprocess.run(command, check=True, capture_output=True, text=True)
        except subprocess.CalledProcessError as error:
            detail = error.stderr.strip() or error.stdout.strip()
            raise RuntimeError(
                f"failed to compile Nthbit benchmark ({error.returncode}): {detail}"
            ) from error
        result = subprocess.run(
            [str(binary), str(iterations), str(seed), str(rounds)],
            check=True,
            capture_output=True,
            text=True,
        )
        direct = None
        if enable_bmi2:
            direct = json.loads(
                subprocess.check_output(
                    [str(binary), str(iterations), str(seed), str(rounds), "pdep"], text=True
                )
            )
    output = json.loads(result.stdout)
    if direct:
        output["explicit_pdep"] = {
            "pdep_ns_rounds": direct["nthbit_ns_rounds"],
            "slow_ns_rounds": direct["nthbit_slow_ns_rounds"],
            "slow_over_pdep": statistics.median(direct["nthbit_slow_ns_rounds"])
            / statistics.median(direct["nthbit_ns_rounds"]),
        }
    output["seed"] = seed
    fast_rounds = output["nthbit_ns_rounds"]
    slow_rounds = output["nthbit_slow_ns_rounds"]
    output["nthbit_ns"] = statistics.median(fast_rounds)
    output["nthbit_slow_ns"] = statistics.median(slow_rounds)
    output["slow_over_nthbit"] = output["nthbit_slow_ns"] / output["nthbit_ns"]
    output["cpu"] = cpu
    output.update(
        {
            "architecture": architecture,
            "compiler": Path(compiler).name,
            "enable_bmi2_flag": enable_bmi2,
        }
    )
    return output


def cpu_info() -> dict[str, object]:
    """Return stable CPU facts available on Linux and a useful fallback elsewhere."""

    result: dict[str, object] = {
        "machine": platform.machine() or "unknown",
        "processor": platform.processor() or "unknown",
    }
    cpuinfo = Path("/proc/cpuinfo")
    if not cpuinfo.is_file():
        return result
    model = ""
    flags: set[str] = set()
    for line in cpuinfo.read_text(encoding="utf-8", errors="replace").splitlines():
        key, separator, value = line.partition(":")
        if not separator:
            continue
        key = key.strip()
        if key in {"model name", "Hardware", "Processor"} and not model:
            model = value.strip()
        if key in {"flags", "Features"} and not flags:
            flags.update(value.split())
    result.update(
        {
            "model": model,
            "flags": sorted(flags),
            "bmi2_advertised": "bmi2" in flags,
        }
    )
    return result


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--gloop-root", type=Path, required=True)
    parser.add_argument("--abseil-root", type=Path, required=True)
    parser.add_argument("--architecture", choices=("x86_64", "aarch64"), required=True)
    parser.add_argument("--compiler", default=os.environ.get("CXX", "clang++"))
    parser.add_argument("--iterations", type=int, default=1_000_000)
    parser.add_argument("--rounds", type=int, default=6)
    parser.add_argument("--seed", type=int, default=0x504552463032)
    parser.add_argument("--enable-bmi2", action="store_true")
    parser.add_argument("--output", type=Path)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.iterations <= 0 or args.rounds <= 0:
        parser.error("--iterations and --rounds must be positive")
    if args.enable_bmi2 and args.architecture != "x86_64":
        parser.error("--enable-bmi2 is only valid for x86_64")
    result = run_benchmark(
        compiler=args.compiler,
        gloop_root=args.gloop_root,
        abseil_root=args.abseil_root,
        architecture=args.architecture,
        iterations=args.iterations,
        rounds=args.rounds,
        seed=args.seed,
        enable_bmi2=args.enable_bmi2,
    )
    rendered = json.dumps(result, ensure_ascii=False, indent=2) + "\n"
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(rendered, encoding="utf-8")
    print(rendered, end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
