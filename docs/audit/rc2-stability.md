# 0.5 development follow-up, 2026-12-25 JST

The changes through `539b161` are a development candidate. This record
does not establish release readiness.

## Converter initialization and XZ

- On WSL2 Linux x86-64 with Clang 18, ThreadSanitizer reported a read during
  concurrent initialization in `PerModelTest.ForeignToKana/0`. The original
  partial instrumentation does not prove a defect in Abseil. A per-engine
  mutex now guards construction and retrieval of the immutable cached value
  or error. Conversion runs after releasing it.
- The first-use regression compares each of eight calls with a separate
  reference engine on models with embedded conversion. Five repetitions
  of the five model cases, then 57 C API and six Tenji cases, passed with
  TSan on the wrapper and native tests and `halt_on_error=1`. This initial
  rerun preceded the lookup memo. A second run with the memo enabled and
  TSan instrumentation extended to Subako's feature indexer also passed
  all 63 native cases. Neither run covers uninstrumented dependencies.
- UBSan found a mismatched callback signature in the XZ decoder. Patch
  0012 adds a typed adapter. The Linux Clang 18 raw-model harness then
  completed 378,159 executions with ASan and UBSan set to halt on error.
  This bounded check also preceded the lookup memo.

## Windows Arrow worker

The Windows crash dump implicated module loading, with `_zoneinfo` on the
stack. The first PyArrow sequence conversion also loads pandas and timezone
extensions when installed. This is a possible connection, not proof of cause.
Windows columnar output workers now perform that conversion before inference.
An abnormal exit still fails the shard and requires explicit recovery.

On Windows 11 x64, Ryzen 9 5900X, CPython 3.12.13 and PyArrow 27.0.0, the
original Arrow IPC worker case passed ten times with pandas 3.1.2 and ten
times without pandas. Each test checks sequential and parallel byte equality.
Both setups also passed all 12 columnar, staged input and worker tests.
These were source tests against the local RC2 DLL. The Windows x64 Python
3.12 wheel job checks the same case with both dependency sets after its
core-only tests. The original failure remains open for further diagnosis.
The [hosted Windows x64 wheel job](https://github.com/ayutaz/pymecari/actions/runs/51692021196/job/159797772220)
and [develop matrix](https://github.com/ayutaz/pymecari/actions/runs/51709441395)
passed with those checks enabled.
<!-- TODO(verify): investigate the original failure and any recurrence. -->

## Throughput and limits

Windows 11 x64, Ryzen 9 5900X, CPython 3.12.7, clang-cl 22.1.3, one logical
CPU, one thread, `prons_pitch` from `models-20261223`. All builds used the
same model file and the same 256 rows (eight distinct sentences) from
[bench_windows_dispatch.py](../../benchmarks/bench_windows_dispatch.py).
The control used the same RC2 sources with the original pinned Subako
repository substituted for the memoized one. No global ISA flags changed.

Median wall seconds per warm batch, five fresh processes per configuration,
four samples per process, reversing build order on alternate repeats.
The second measurement kept the three processes alive and rotated the order
over 15 rounds. Semantic hashes agreed for each output in both experiments.

| Output | 0.4.0 | RC2 control | RC2 with memo |
|---|---:|---:|---:|
| Pronunciation | 0.26705 | 0.35187 | 0.25857 |
| Full result | 0.34321 | 0.42424 | 0.34845 |
| Pronunciation, persistent processes | 0.23344 | 0.33031 | 0.23311 |
| Full result, persistent processes | 0.31388 | 0.39210 | 0.29530 |

The memo improved both outputs versus the control. Relative to 0.4.0,
full-result throughput changed direction between runs. Other work shared
the host. This does not establish a universal speedup, a PDEP effect,
or performance on diverse text, ARM64 or multiple threads. The table
allocates 65,536 words per eligible indexer and trades memory for reuse.
[Timing samples and hashes](rc2-windows.json).
<!-- TODO(verify): repeat on release artifacts and broader corpora. -->
