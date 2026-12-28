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
