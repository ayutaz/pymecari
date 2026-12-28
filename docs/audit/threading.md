# Threading and fork safety audit

The [native lifecycle probe](concurrency.md) covers WSL fork, spawn and forkserver plus Windows free-threaded spawn. Subinterpreters remain unsupported.

This audit separates three cases that have different safety contracts:

1. Concurrent calls from threads in one process.
2. The `preprocess --workers` implementation, which deliberately uses
   `multiprocessing` with the `spawn` start method.
3. An application that uses POSIX `fork` after importing pymecari or creating
   an Analyzer.

## Findings

| Area | Current behavior | Risk | Status |
| --- | --- | --- | --- |
| `NativeEngine` / `NativePronAligner` | A per-object Python lock protects the in-flight counter and native destruction. Each wrapper records its creation PID and rejects inherited handles before touching the copied lock or native destructor. | The upstream native handle itself has no general fork-safety guarantee. | Python guard implemented. See the lifecycle probe for tested cases. |
| `NativeTenjiAdapter` | Uses the same creation-PID guard and does not destroy a handle inherited by a child. | Tenji's thread-compatible converter still needs a built-library fork test. | Python guard implemented. See the lifecycle probe for tested cases. |
| `_native._lib_lock` | A process-global `threading.Lock` protects lazy `ctypes.CDLL` loading. The loader replaces it when the process PID changes. | Fork during library loading can still inherit partially initialized native global state. | ✅ Python lock reset implemented; 🚧 native integration test pending. |
| `analyzer._shared` | One lazily-created Analyzer per model, protected by `_shared_lock`. | A child can otherwise see the parent Analyzer and its native handle. A fork while `_shared_lock` is held can block forever. | ✅ The child fork hook now replaces the registry and lock; the child creates an Analyzer lazily. |
| `preprocess --workers` | Worker processes use `spawn`; no parent Analyzer is inherited. | None from POSIX fork inheritance in this path. | ✅ Existing design. |
| Free-threaded Python | `Analyzer` uses native batch calls or Python worker threads depending on GIL state. | This audit does not establish native data-race freedom for a new upstream model or Tenji handle. | 🚧 Covered by the existing thread tests; sanitizer/TSan evidence remains separate. |

## Policy

The supported process model is to create an Analyzer or `PronAligner` inside
each worker process. A child must not use a native object created by its
parent. `spawn` is the portable and default choice for pymecari's own worker
implementation. POSIX `fork` is only safe when the child discards all inherited
pymecari native objects and lazily constructs fresh ones.

The shared Analyzer registry now follows that rule. `os.register_at_fork` in
`analyzer.py` replaces `_shared` and `_shared_lock` in the child without
acquiring the inherited lock. A PID check is also used as a fallback for
runtimes without `register_at_fork`.

The Python layer now performs the creation-PID check on `NativeEngine`,
`NativePronAligner`, and `NativeTenjiAdapter`. Every entry point that can touch
a native handle, including `close()` and the destructor path, rejects a
different PID without calling the inherited native destructor. This remains
necessary even when the Python lock happened to be unlocked at fork. Resetting
`_lib_lock` does not guarantee that ICU, Abseil, allocator, or upstream Mecari
initialization was fork-safe if another thread was inside it.

## Verification

`tests/unit/test_fork_safety.py` holds the shared registry lock, a native
wrapper lock, and the library-loader lock while a POSIX fork occurs. The child
must return within the timeout, create an Analyzer whose creation PID is the
child PID, reject the inherited native wrapper, and report no inherited-lock
deadlock. The test is skipped on Windows, where the `fork` start method is
unavailable.

The existing threading and preprocessing tests cover concurrent in-process
calls and the `spawn` worker path. In addition, the standalone
`scripts/verify_native_fork.py` probe was run on WSL Ubuntu with the built
`libmecari_capi.so`, CPython 3.12, and the verified
`models-20261223/mecari_prons_pitch.bin` model:

```
parent={'pron': 'とーきょー', 'text': '東京'}
parent_batch=[{'pron': 'とーきょー', 'text': '東京'}, {'pron': 'おーさか', 'text': '大阪'}, {'pron': 'きょーと', 'text': '京都'}, {'pron': 'なら', 'text': '奈良'}]
fork_inherited=('error', 'PymecariError', 'the engine was inherited across a process boundary; create a new engine in the child')
fork_fresh=('ok', {'pron': 'とーきょー', 'text': '東京'})
spawn_fresh=('ok', {'pron': 'とーきょー', 'text': '東京'})
```

The probe proves that an inherited Analyzer is rejected without a deadlock,
while a child-created Analyzer works under both `fork` and `spawn`. It does
not exercise a fork concurrent with an in-flight native call, the
`NativePronAligner`, Tenji, or sanitizer/TSan builds; those remain separate
coverage items.

No claim of arbitrary fork support, subinterpreter support, or native
fork-safety is made by this document.
