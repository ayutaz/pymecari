# SIMD and feature-lookup audit

## Linux measurements at `4b4f362` (2026-12-26)

The [installed-wheel workflow](https://github.com/ayutaz/pymecari/actions/runs/51902065282)
ran `benchmarks/bench_nthbit.py` in the Linux build containers
(manylinux 2.28, CPython 3.12 driver, Clang 22.1.8). The C++ probe used
the configured Gloop and Abseil sources. It ran separately from the
packaged library. The workflow run and the lookup artifact digests in
the [distribution record](distribution-4b4f362.json) identify the inputs
to this summary. Each configuration checked one
million deterministic inputs against `NthbitSlow`, then timed six rounds
with alternating order. The [raw measurements](comparisons-4b4f362.json)
give the times and dispatch flags. The ratio divides the median reference
time by the median `Nthbit` time on the same host.

| Hosted CPU | Build | Fast path compiled / active | Ratio |
|---|---|---|---:|
| AArch64 with SVE2 bit permutation (model unreported) | default | yes / yes | 2.652 |
| Intel Xeon 6975P-C | default | no / no | 0.997 |
| Intel Xeon 6975P-C | `-mbmi2` | no / no | 1.002 |

All comparisons agreed. An additional benchmark-only `_pdep_u64` probe
on that Xeon matched the reference with a reference-to-probe ratio of
3.505. Gloop did not select this instruction in either x86-64 build.
These ratios apply to the lookup primitive alone. We kept the production
compiler flags and portable fallback unchanged.

## Windows source review (2026-12-25)

## Scope

The reviewed implementation is the pinned Gloop/Subako tree used by the
Windows candidate build:

```
.cache/v050/bazel-output-windows-vs/nap2tck6/external/gloop+
.cache/v050/bazel-output-windows-vs/nap2tck6/external/subako_nlp+
```

The relevant files are:

- `gloop/util/coding/elias_fano/nthbit.h` and `nthbit.cc`
- `gloop/util/coding/elias_fano/coding.h`
- `subako_nlp/structured_perceptron/feature_indexer.cc`

The source tree is external to pymecari and is not edited by this check.

## Observed lookup path

`FeatureIndexer::idFromFingerprint` first checks the optional static
two-entry-per-bucket cache. A nonzero fingerprint is multiplied by the cache
hash multiplier and selects one of two entries. A miss, and every lookup when
the cache is absent, calls Elias--Fano `Decoder::Find`. The cache path itself
does not use SIMD. The `Find` path uses branchless binary search and eventually
the `Nthbit` primitive.

The cache is therefore a semantic fast path, not an approximation: the
uncached decoder remains the fallback for fingerprint misses and fingerprint
zero.

## Instruction-set guards

### x86-64

`nthbit.h` enables the PDEP path only when all of the following are true at
compile time:

```text
__x86_64__ && __BMI2__ && ABSL_HAVE_BUILTIN(__builtin_elementwise_pdep)
```

When compiled, `nthbit.cc` performs runtime BMI2 detection and disables the
fast path for AMD Naples and Rome (Zen 1/Zen 2), where PDEP is known to be
microcoded and slower than the portable implementation. Other CPUs are not
declared fast merely from their vendor name; they are selected only after the
BMI2 runtime check.

The Windows clang-cl configuration reviewed in `.cache/v050/ws-v050-windows/.bazelrc`
does not pass `-mbmi2` or `/arch:...` enabling BMI2. Consequently, the generic
Windows x64 wheel is expected to compile the portable `NthbitSlow` path. The
v0.5 candidate DLL below was disassembled and contains no PDEP/BDEP; this
observation applies only to that exact artifact.

### AArch64

The BDEP path is guarded by `__aarch64__`, Linux, non-Android, and NEON. On
baseline builds without `__ARM_FEATURE_SVE2_BITPERM`, runtime HWCAP/HWCAP2
checks require both SVE2 and SVE bit-permute support. The inline assembly is
isolated to the guarded path; baseline ARMv8-A builds retain the portable
implementation.

This deliberately does not enable BDEP on Windows ARM64 or macOS Apple
Silicon. Those platforms use the portable path under the current guards. No
claim is made that their portable path is slower or faster without a native
measurement.

### Other architectures

No additional SIMD dispatch was found in the reviewed feature-index lookup
path. The portable implementation uses scalar operations and remains the
required fallback.

## Binary evidence boundary

The primary v0.5 Windows candidate artifact is:

| artifact | package version | PE target | SHA-256 | observed `pdep` |
|---|---:|---|---|---:|
| `.cache/v050/windows-native-versioned3/mecari_capi.dll` | v0.5 candidate | x86-64 | `a1ad64ef80e878224119ddc7245d6b171b501580d4ca8e2e9c1c2d4667c18b55` | 0 |

The DLL is PE x86-64 (`objdump -f`), and `objdump -d` found no `pdep` or
`bdep` instructions. This is consistent with the Windows clang-cl
configuration not enabling BMI2 and with the source guard requiring
`__BMI2__`; the result is evidence for this exact artifact, not a claim about
all future Windows builds.

For comparison, two installed historical artifacts are also available:

| artifact | package version | PE target | SHA-256 | observed `pdep` |
|---|---:|---|---|---:|
| `.cache/baseline-win/.../mecari_capi.dll` | 0.3.0 | x86-64 | `543056071c0edcb42a528e581c673d6963d2b99e117d38e0dab336111d22780e` | 11 |
| `.cache/release-v040-smoke/.../mecari_capi.dll` | 0.4.0 | x86-64 | `8e523f11494c10009a7fb9e7b53d95843447ab0bda2f2dfdb74bc3b8b2f39183` | 11 |

All three were disassembled with the repository's MinGW `objdump` (`objdump -f`
reported `pei-x86-64`; `objdump -d` reported the instruction lines). In the
v0.3.0 artifact, the Elias--Fano-looking sequence at `0x1800a4771` tests a
runtime byte and branches before the `pdep` at `0x1800a4788`; the same code
layout is present in the v0.4.0 artifact. This is evidence for those old
artifacts only, not for the v0.5 candidate. It does not establish that the
runtime CPU check rejects every slow microcoded CPU, nor does it establish a
speedup.

The dedicated check script records the exact file hash and instruction count
when a binary is supplied. The v0.5 candidate check reported zero deposit
instructions. This is an assembly observation only; it is not a runtime
performance measurement.

## Reproducible check

From the repository root, run the source/configuration check against the
materialized external tree:

```powershell
python scripts/check_simd_paths.py `
  --gloop-root .cache/v050/bazel-output-windows-vs/nap2tck6/external/gloop+ `
  --subako-root .cache/v050/bazel-output-windows-vs/nap2tck6/external/subako_nlp+ `
  --binary .cache/v050/windows-native-versioned3/mecari_capi.dll
```

For a future binary, add `--binary path\to\mecari_capi.dll`. The check only
reports instruction bytes when a supported disassembler is available; it does
not infer runtime CPU behavior from a filename or architecture label.

## Conclusion

No SIMD change is justified by the available evidence. The current guards
preserve a portable Windows x64/ARM64 fallback, and the PDEP/BDEP paths are
already runtime-gated where they can be compiled. The candidate disassembly is
recorded above; the [Windows end-to-end comparison](../benchmarks/v0.5.0/perf_windows_v040_rc1.md)
does not isolate the contribution of these instructions.

## v0.7.0 compile, ISA and portability review

This section records the review performed on 2027-01-01 against the
`develop` tree at `fc10acf` and the pinned Mecari source at `651b2de`.
The review is an audit and experiment. It does not change the wheel flags.

### A16, B01 and B02

The production Linux/macOS build uses Bazel's `opt` compilation mode. The
resolved upstream `.bazelrc` supplies the C++20, no-exceptions and portable
Gloop flags, and the build output reports `-O2` for the normal optimized
actions. `native/pymecari.bazelrc` adds the static C++ runtime setting used by
the Linux wheel. There is no `-flto`, `-fprofile-generate`, or
`-fprofile-use` in the production wheel configuration. The Windows clang-cl
configuration also does not enable `/arch:AVX2` or BMI2.

The existing Nthbit implementation is the only production ISA dispatch found
in the reviewed Gloop/Subako lookup path. Its x86 path requires both
`__BMI2__` at compile time and a runtime BMI2 check. Its runtime check excludes
AMD Naples and Rome. The AArch64 path requires the appropriate SVE2 bit
permutation feature and keeps a scalar fallback. No production code uses
`-march=native`, and no CPU-specific instruction is emitted for the generic
wheel.

As a small isolated experiment, a 20-million-input scalar/PDEP probe was
compiled with Clang on Linux x86_64. The probe was run while the shared
workspace was under load, so these numbers are not an end-to-end library
speed claim. Median ratios over three runs were:

| Probe build | Median scalar-equivalent time | Median direct-PDEP speed ratio |
|---|---:|---:|
| `-O3`, no BMI2 | 1.086 (ratio of the two loops) | no PDEP path |
| `-O3 -mbmi2` | — | 3.876× |

The direct-PDEP loop is a benchmark-only function and bypasses the production
runtime guard. The result supports retaining the existing guarded path, but it
does not justify enabling BMI2 in a generic wheel. The previous Gloop-specific
probe on a hosted Xeon reported 3.505× for the same isolated operation, which
is consistent with the order of magnitude and has the same limitation.

#### Isolated compiler runs

[Four successful comparison jobs](https://github.com/ayutaz/pymecari/actions/runs/53113535731)
at `a6e6bd1` ran `scripts/ci/a16_compile_compare.sh`. These are individual
jobs in a run whose separate adaptation check failed. Each used a separate
Ubuntu 24.04 x86_64 hosted VM, Clang 18.1.3 and a Python 3.12 driver.
The VM CPU model was not recorded. The single-threaded C++ `mecari_profile`
used `prons_pitch`, compact output, 64 profile texts and 16 disjoint test
texts, one warm-up and three measured passes.

| Build | Profiler bytes | Held-out calls/s | Errors |
|---|---:|---:|---:|
| O2 | 5,886,224 | 2,040.93 | 0 |
| O3 | 6,034,184 | 2,259.88 | 0 |
| ThinLTO | 5,949,032 | 2,385.22 | 0 |
| PGO | 6,194,320 | 2,175.82 | 0 |

All four jobs had identical SHA-256 digests of their training and test
output files, respectively `d046ac45…` and `ff9f5d7b…`. With only 48 measured
calls per variant on different VMs, the ordering is insufficient evidence
for a change to release flags. These sizes describe the profiler executable.
We retain the portable `opt` build and existing runtime ISA dispatch.

### C09, Pyodide and WebAssembly

Google Mecari has a WebAssembly web-demo target, but pymecari's supported
runtime is a CPython `ctypes` binding to a platform shared library. The
Python package currently has no Pyodide build, no wasm32 wheel, and no
browser-safe model cache or download layer. The model files are large
FlatBuffer/XZ assets and the Python API assumes filesystem-backed model
integrity checks. Porting the binding would require a separate Emscripten
artifact, a Pyodide package recipe, a bounded browser cache, and a browser
threading model. No compatibility or demand evidence was available.

Status: **REJECTED for v0.7.0**, with the upstream web-demo source retained as
reference. The existing Python and native APIs are unchanged.

### C10, musllinux and Alpine

The release wheels target glibc Linux (manylinux_2_27/manylinux_2_28).
The training kit also requires glibc and is explicitly documented as outside
musl environments. The native build depends on the Clang/Bazel graph and on
the patched Gloop/Subako toolchain. No musllinux build image, Alpine
toolchain, or complete native dependency scan was available in this audit.
The current platform table correctly leaves Alpine and musllinux unsupported.

Status: **NOT_APPLICABLE for v0.7.0**. A future musllinux effort needs a
dedicated build image, all six wheel install tests, model smoke tests,
dependency/ABI inspection and a separate support decision. No musl-specific
flags were added.

### Decision

No compile-flag, PGO, SIMD, Pyodide, or musllinux change is adopted by this
audit. The evidence supports the current portable baseline and its guarded
specialized lookup path. The isolated probe and source/configuration review
are retained to avoid repeating the same experiment in a later release.
