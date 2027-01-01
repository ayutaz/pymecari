# Native fuzz and sanitizer testing

`native/fuzz/mecari_capi_fuzz.cc` is a bounded libFuzzer harness for the
public C ABI. It feeds arbitrary bytes to model loading, then exercises text
and option validation only when a model is accepted. Every returned buffer is
released through `mecari_free()`.

The model-mutation mode limits each input and the model to 64 MiB and requests
a 64 MiB decompression budget. Those limits bound the test process; they are
not a claim that the C
ABI accepts untrusted models safely. The model verifier and the encoded model
tables still need coverage with real and mutated model seeds.

For deeper valid-model coverage, use fixed-model text fuzzing. The model is
loaded once and each fuzz input is passed through the JSON and selectable
output APIs:

```bash
python scripts/run_native_fuzz.py \
  --model /path/to/verified/mecari_prons_pitch.bin \
  --model-sha256 <published-sha256> \
  --corpus /tmp/pymecari-text-corpus
```

The launcher selects the mode from its arguments. It clears an inherited
`PYMECARI_FUZZ_MODEL` when `--model` is absent. A digest requires an explicit
model. If a selected file cannot be loaded by the C API, the harness exits
with an error during initialization, even before the first input.

The fixed model is never mutated in this mode; the separate default mode is
for model-byte mutations. The launcher rejects a missing or oversized file specified with `--model` before starting Bazel.

Run it in a dedicated Linux/clang checkout:

```bash
python scripts/run_native_fuzz.py --bazel bazelisk --max-total-time 60
```

To exercise a real model and its mutations, place a private seed corpus in the
directory passed with `--corpus`. Do not commit model files or generated
crashers. Use an independent Bazel output/cache for sanitizer builds, for
example:

```bash
export CC=clang CXX=clang++
export BAZELISK_HOME=/tmp/pymecari-bazelisk-fuzz
python scripts/run_native_fuzz.py --corpus /tmp/pymecari-fuzz-corpus
```

The runner adds `-fsanitize=address,undefined,fuzzer-no-link` to every C++
compile action and links the libFuzzer runtime into the final binary.

The target is built with AddressSanitizer, UndefinedBehaviorSanitizer, and
libFuzzer. A build or runtime failure is a failed security check; a missing
compiler, native target, model, or corpus is reported as unverified and is not
silently converted into a passing result. See the [development sanitizer and fuzz results](security-audit.md)
for the pinned `4b4f362` checkout and its local sdist. The release
candidate requires a new run on its own sources.
