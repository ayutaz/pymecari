# Native concurrency and lifecycle probe

Run `python scripts/check_native_concurrency.py` with `PYMECARI_TEST_MODEL_DIR`
set to the directory containing the raw files below. For a separate Tenji
directory set `PYMECARI_TENJI_MODEL_DIR` too. Run the probe under an outer
process timeout to detect hangs in the host runtime.

## Environment

- WSL Ubuntu, CPython 3.12.16
- built `src/pymecari/_lib/libmecari_capi.so`
- Mecari `models-20261223`, including `mecari_prons_pitch.bin`,
  `mecari_pron_aligner.bin`, `mecari_tenji.bin`, and
  `ja_tenji_whitespace.bin`
- `PYMECARI_OFFLINE=1`
- probe: `scripts/check_native_concurrency.py`

## Results

The parent first warmed one Analyzer, then ran 32 concurrent calls through the
same Analyzer. It then exercised inherited and fresh process lifecycles:

```text
fork_inherited ('error', 'PymecariError', 'the engine was inherited across a process boundary; create a new engine in the child')
forkserver_fresh ('ok', 'とーきょー')
spawn_fresh ('ok', 'とーきょー')
analyzer_concurrent 32
analyzer_close_race {'completed': 0, 'rejected_after_close': 24}
aligner_concurrent 32
aligner_close_race {'completed': 2, 'rejected_after_close': 22}
tenji_concurrent 32
tenji_close_race {'completed': 0, 'rejected_after_close': 24}
subinterpreter error:RunFailedError:<class 'ImportError'>: module _ctypes does not support loading in subinterpreters
```

All child processes returned before the 20-second timeout. The timeout
handler only terminates the child created by the probe. Concurrent calls for
Analyzer, PronAligner, and Tenji all completed 32/32. Close races either
completed in-flight work or raised the expected `PymecariError` after close;
there was no deadlock or crash.

The subinterpreter result is a current limitation: CPython's `_ctypes` refuses
to load the native library in a subinterpreter. This must remain documented as
unsupported unless pymecari gains a subinterpreter-safe native loading path.
The probe does not claim safety for a fork concurrent with an in-flight native
call, sanitizer/TSan builds, or free-threaded native execution.

## Windows free-threaded follow-up

The same probe ran against the versioned Windows DLL with CPython
3.14.7+freethreaded (`sys._is_gil_enabled() == False`), using the verified
Windows model directory:

```text
fork_inherited unavailable
forkserver_fresh unavailable
spawn_fresh ('ok', 'e381a8e383bce3818de38287e383bc')
analyzer_concurrent 32
analyzer_close_race {'completed': 0, 'rejected_after_close': 24}
aligner_concurrent 32
aligner_close_race {'completed': 20, 'rejected_after_close': 4}
tenji_concurrent 32
tenji_close_race {'completed': 0, 'rejected_after_close': 24}
subinterpreter unavailable
```

The pronunciation is printed as UTF-8 hex (`e381a8e383bce3818de38287e383bc`)
to avoid Windows console code-page ambiguity. A normal CPython 3.14.7 run
also completed 32 concurrent calls for each resource; its subinterpreter
probe returned the same `_ctypes` limitation shown above. Windows does not
provide `fork` or `forkserver`.
