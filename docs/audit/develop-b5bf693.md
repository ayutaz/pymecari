# 0.5 development checks after PRs #90–96

These checks cover the development tree. No 0.5 tag, release workflow
or package upload is included.

## Local integration

Before the inventory-only correction the integration tree was `a02daa94d0af19bde4995bd8d4c90ff5a3e4c838`.
It combines `e68e1ff`, `c992b13`, `a134d39`, `cef89b9`, `fe725e9` and `47c3dae`.
The Linux checks used WSL2 Ubuntu x86-64, Ryzen 9 5900X, Clang 18,
CPython 3.12.16 and PyArrow 27.0.0. The native code and the Python package were unchanged by subsequent test, audit and documentation edits.
The local shared library had SHA-256
`be02ec90d63bc181256679e1376be34d9ed09a9b59addd80cb0bc9f0033ff589`.

- `python -m pytest tests` passed 1,619 tests, then 1,621 after [PR #96](https://github.com/ayutaz/pymecari/pull/96). Three were skipped
  (setuptools-scm, optional Hugging Face datasets, Windows junction).
  Three fork warnings were emitted. The separate compatibility run passed
  all 30 tests with the official CLI.
- Optimized and ASan builds each passed 57 C API and 6 Tenji cases with
  all model fixtures, including malformed buffers. ASan leak detection was
  enabled. TSan passed the same cases with instrumentation limited to
  the adapter, Japanese analyzer sources and Subako feature indexer.
- Bounded ASan/UBSan fuzz runs completed 1,145,814 model-input iterations
  and 5,027 string-input iterations with a fixed prons_pitch model, each
  in 61 seconds. No finding was observed in these runs.
  <!-- TODO(verify): repeat with release sources and wider instrumentation. -->

## Preprocessing

The Linux check compared sequential output with 1, 2, 4 and 8 workers
for 81 generated records using `prons`, `--fields pron` and one thread
per worker. The inputs were TXT, JSONL, CSV, TSV, Parquet, Arrow IPC
file, IPC stream and JSONL compressed separately with gzip, XZ and zstd.
Each was written to JSONL, CSV, TSV, Parquet and Arrow IPC file.
All 200 worker outputs matched their respective sequential files byte for
byte. Text order and the expected ID columns were checked independently.
TXT has no ID. JSONL to CSV/TSV writes the text and generated fields only.
Parallel stdin, stdout and `--limit` were rejected without writing output.

The [PR #93 Windows x64 wheel](https://github.com/ayutaz/pymecari/actions/runs/51798738213)
(`0.4.1.dev54`, ABI 1.10) ran the same matrix under Windows 11 x64,
Ryzen 9 5900X, CPython 3.14.7 and PyArrow 27.0.0 with pandas 3.1.2.
All 200 comparisons passed and all 50 reference digests matched Linux.
The installed wheel passed 20 columnar, staging and selection tests
and ten repetitions of two IPC checks per dependency set, both without
pandas and with it (80 passes, no skips). The IPC checks include 801 rows
using up to eight workers. The PR wheel predates the merged recovery changes.
No repeat of the [earlier access violation](security-audit.md) was observed.
<!-- TODO(verify): root cause of the earlier Windows access violation remains unknown. -->

- `verify_real_preprocess.py` with 1,000,000 Japanese Wikipedia rows,
  `prons`, `pron`, 4 workers and 2 threads gave the same output SHA-256
  for sequential, parallel and killed-then-resumed processing
  (`a185b8c2b1882331f351741880b6e4f4c6422889bee27b0d5f2c26dc8b5ce190`).
  No checkpoints remained after resume.
- `bench_columnar.py` processed 10,000,000 repeated ITA rows with
  empty and concatenated variants in a single run with 4 workers, 2
  threads, batch size 256 and Parquet input/output groups of 1,000/10,000.
  The input columns and row order were preserved. There were zero input
  and processing errors. Peak sampled total PSS was 585,530,368 bytes
  (psutil 7.2.2, 0.5 s sampling). Other tests ran concurrently.
  This run does not compare all predicted values against a reference.

## Selected fields

For each of the five analyzer models, 396 inputs were compared with the
full projection. The selected outputs matched. ABI minor 10 adds a flat
parts representation for combinations without tokens. Tokens still use
compact input and skip assembly of unrelated aggregates. Earlier native
libraries fall back to existing formats.

The C++ profiler used the 64 synthetic inputs from
`benchmarks/bench_selected_fields.py` with `prons_pitch`, one thread,
one warmup and eight repetitions. The table gives medians of six runs in
alternating order. Stage times cover 512 calls. Payloads cover one pass.

| Format | Bytes per 64 inputs | Extraction (ms) | Serialization (ms) |
|---|---:|---:|---:|
| JSON | 403,408 | 1.696 | 2.820 |
| Compact | 101,872 | 1.736 | 4.126 |
| Parts | 38,720 | 1.659 | 1.641 |
| Pron | 6,144 | 1.919 | 0.262 |

In the Python benchmark, peak traced allocations were 41,666 bytes for
pron, 203,093 for accent, 106,722 for pron plus normalized, 1,551,215 for
tokens and 2,095,944 for full. The corresponding warm single-thread batch
medians over five runs were 47.86, 46.25, 44.40, 62.04 and 65.60 ms.
These measurements exclude native allocations from the traced totals.
The reduction in transfer size does not imply an equivalent speedup.

[PR #95](https://github.com/ayutaz/pymecari/pull/95) subsequently corrected
the reported sentence count in the comparison harness. It changed no
package code. Six benchmark tests passed in the combined tree.

## Local 0.4.0 comparison

After both large-data checks finished, the 0.4.0 manylinux wheel and a local
Linux development wheel (temporary build version `0.5.0rc3`) ran eight
alternating rounds on logical CPUs 0, 2, 4 and 6. Both loaded the same
`prons_pitch` file. The batch output digest matched across all runs.
The worker processed 343 nonempty sentences, repeated three times for
single analysis and four times for the two-thread reading batch. The
original report included two empty entries in the settings count.

| Measurement | Baseline median | Development median | Median paired time ratio (range) |
|---|---:|---:|---:|
| Single | 1.014 s | 0.971 s | 1.004 (0.855–1.603) |
| Batch | 0.497 s | 0.492 s | 0.986 (0.799–1.202) |

Median RSS after the batch was 73,194 / 70,672 KiB, PSS was
70,455 / 66,693.5 KiB. The host was shared with Windows checks.
The earlier three-round comparison during heavy jobs gave single and
batch ratios of 1.146 and 1.036. The variability limits speed claims.
<!-- TODO(verify): dedicated x86-64 and ARM64 repeats with dispatch controls. -->

## Concurrency diagnostics

On macOS ARM64 with Python 3.14t an early PR #94 run reached close before
the batch thread had completed any work. The test now waits up to a common
30-second deadline for a result from each API, then stresses concurrent
close and checks for leaks and hangs. Windows x64 CPython 3.14.7t with
the GIL disabled passed the eight thread tests and 20 repetitions of the
close test. The [updated wheel run](https://github.com/ayutaz/pymecari/actions/runs/51809003165)
passed on all six targets.

An earlier [PR #92 macOS ARM64 job](https://github.com/ayutaz/pymecari/actions/runs/51797010690/job/160201067910)
ran out of time during the CPython 3.13t integration suite. The last
completed module in the log was Tenji conversion. No traceback identified
the blocked call. The installed suite now prints case names and asks
pytest 9.2.0 to dump stacks and exit after 300 seconds in one test.
An isolated timeout probe exited with status 1 and a stack dump. A
subsequent pass cannot establish the original cause.
<!-- TODO(verify): triage any recurrence on macOS ARM64 with the stack dump. -->

## Source and archive checks at `b5bf693`

[Source revision](https://github.com/ayutaz/pymecari/commit/b5bf693a9148a4967729d6a755d00f935b8c6a6f)
is the development build `0.4.1.dev71`. [Inventory](surfaces-b5bf693.json)
compares it with v0.4.0. It covers 590 upstream files, 190 public headers,
37 C exports and the 45 names inventoried in the Python package initializer.
The upstream gitlink remains `e6e47b6`. The 10 patch digests are unchanged
from the previous inventory. The 468 mechanical changes include file
digests. Their count does not measure feature parity. The old inventory
parser assumed an XZ suffix even for raw binaries. The corrected inventory
tracks explicit filenames and the separate Tenji release. All eight raw
model files in the local cache matched their expected sizes and SHA-256.

A clean Windows checkout produced the sdist with `uv build --sdist` and
the no-local-version setting. The local archive SHA-256 was
`d60ccd0a49c3ba4d3d241654084ba4ceb869756af2ac7b3420b9e9e030b6fb2e`.
The archive had 995 regular files in 1,081 entries. Extraction rejected
links, absolute paths and parent traversal. All ten overlay patches matched
the source. The Linux rebuild used a fresh extraction without Git, Clang 18,
the Bazel disk cache and `--with-cli`. Local wheel SHA-256 was
`06bfd7e2a7cd91b370ee776f0a9a548b7292646d70cf4834851eefe32cbedd62`.

The installed local wheel passed offline smoke with native and runfiles
overrides unset and ICU_DATA pointing to an absent directory. With PyArrow
27.0.0, each README passed seven doctest examples, the analyzer block and
seven CLI commands on generated fixtures. Sequential and parallel files
were byte identical. The migration examples passed the Python converter,
corpus and Tenji commands and the reverse Parquet retry. Only the failed
row was returned, preserving the expected ID.

## Development distributions

The [CI run](https://github.com/ayutaz/pymecari/actions/runs/51862900561)
and [official CLI comparison](https://github.com/ayutaz/pymecari/actions/runs/51862903735)
passed on the same commit as the successful [wheel build](https://github.com/ayutaz/pymecari/actions/runs/51862891723).
The install matrix exercised CPython 3.11–3.15 and free-threaded 3.13t–3.15t. The [distribution record](distribution-b5bf693.json) lists each archive,
its SHA-256, the GitHub artifact digest for each wheel and link report,
the packaged library hash, exports, dynamic imports and license digests.
The sdist was built locally from the same source. All seven archives passed
the content and version checks. No tag was created.

All six downloaded wheels and their native input archives matched the
GitHub ZIP digests. Each recorded 19 matched license files. All 100
[configured repository mappings](components-b5bf693.json) across the six
wheels matched the reviewed catalog. The Python build hooks recorded
setuptools 84.2.1, setuptools-scm 10.3.4 and wheel 0.48.0 for each build.
The [partial SPDX inventory](configured-spdx-b5bf693.json) contains 24
packages, including the seven distributions. The [OSV responses](osv-b5bf693.json)
returned no IDs for the six native Git commit pins and those three Python
tools at the recorded query time. This excludes non-commit versions,
header-only code, build toolchains and the final linker retention analysis.
<!-- TODO(verify): complete the dependency closure and repeat the scan on release artifacts. -->

The local Linux wheel and CI manylinux x86-64 wheel contained the same
50 files. The version module, native library, WHEEL and RECORD differed.
The configured inputs, module and lock digests matched, but the link action
keys differed. These builds establish rebuildability only.

The installed manylinux x86-64 wheel passed 753 integration tests, offline
smoke, the examples in both READMEs and the migration checks. The 30 CLI comparisons
were run separately after supplying the comparison script. They all passed
with the official CLI's normal ICU lookup. Forcing ICU_DATA to a missing
directory also on the upstream CLI caused 10 preflight failures. The
missing-path isolation check applies to the installed library.

The installed Windows x64 wheel on CPython 3.12.13 and PyArrow 27.0.0
passed the same 80 checks as the earlier Windows trial, including the
pandas 3.1.2 and pandas-free repetitions. Its pandas-enabled
format matrix also passed all 200 worker comparisons. The 50 sequential
file digests matched the Linux matrix.

## Paired checks of the CI wheels

The local manylinux comparison used the same WSL2 host, prons_pitch file,
343 sentences, three single passes and 20 batch repetitions with two
threads. Both wheels loaded offline. The first eight rounds (logical
CPUs 0, 2, 4 and 6) gave median paired time ratios of 1.159 for single
analysis and 1.263 for batch. The batch result crossed the 1.25 threshold
in report-only mode. A repeat over 12 rounds on logical CPUs 12, 14, 16 and
18 gave 1.000 and 0.932. The batch time ratios ranged from 0.557 to 1.979
and 0.444 to 2.573 respectively. Model and batch output digests matched.
Both measurements are retained because the timing result is unstable.

The [hosted paired jobs](https://github.com/ayutaz/pymecari/actions/runs/51870468620)
used Linux CPython 3.12.16, six alternating rounds and the same batch settings.
Their [baseline build](https://github.com/ayutaz/pymecari/actions/runs/51529906951)
used the v0.4.0 source commit `96d81b5` before tagging. Its wheel version
was `0.3.1.dev39`. On each architecture the native library and generated
version module differed from the published 0.4.0 wheel. This comparison
is therefore specific to those builds. Each job checked both model and
batch output hashes before computing ratios.

| Shared runner | Median single time ratio | Median batch time ratio |
|---|---:|---:|
| x86-64, Intel Xeon 6975P-C | 1.004 | 1.030 |
| ARM64, processor reported as aarch64 | 1.007 | 1.037 |

[Paired measurements](paired-b5bf693.json) include the raw times, RSS,
PSS and baseline file digests. The hosted results stayed under the timing
threshold. Each runner was shared and timing enforcement was disabled.
A dedicated repeat and a separate CPU dispatch control are still needed.

## Review boundaries

Independent reviewers checked recovery and API behavior, the selected
field representation and ABI, distribution workflows, and the audit
records. This led to filtering unsuccessful benchmark runs and checking
explicit baseline provenance. The release checklist retains the unresolved
native dependency closure, release sanitizer checks, Windows access
violation, macOS stall and performance investigations.
See [the remaining work](remaining-scope.md) for the acceptance criteria.
