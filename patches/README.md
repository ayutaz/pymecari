# patches/

Minimal patches applied to the pinned upstream Mecari tree
(`third_party/mecari`, never edited in place). `scripts/build_native.py`
exports the submodule with `git archive` into `build/ws`, then applies every
`*.patch` here in lexical order with `git apply -p1` (with
`GIT_CEILING_DIRECTORIES` set, because `build/ws` lives inside the pymecari
repository and `git apply` would otherwise resolve paths against it and skip
the patch silently). In an sdist `third_party/mecari` is a plain directory: it
is copied instead of exported, the pinned commit comes from
`native/UPSTREAM_COMMIT`, and without git the patches are applied by a small
built-in unified-diff applier (`apply_unified_diff`; exact context, so keep
patches in plain `git diff` form without binary hunks or renames).

Patches 0001-0003 came from the platform probe (commit `6d5ecda`; the probe branch
has since been deleted, its CI runs remain). They are maintained here now.
Patch 0004 comes from [uMecari](https://github.com/ayutaz/uMecari)
(`native/mobile/patches/0200-android-gloop-bionic.patch`, staged there as
upstream proposal 1); it is kept as its own file, applied after 0001, so that
0001 stays as it came from the platform probe. 0004 carries the same
`MODULE.bazel` / `ci/BUILD` hunks and `ci/gloop_android.patch` as uMecari's
0200 (only the comments differ), so uMecari drops its 0200 when it moves to a
pymecari commit with 0004; applying both fails loudly (`ci/gloop_android.patch`
already exists) instead of patching gloop twice.

| Patch | What | Why |
|---|---|---|
| `0001-portable-module-overrides.patch` | `MODULE.bazel`: (a) expose `@local_config_cc` (`cc_configure_extension`) so `.bazelrc` can pick the clang-cl toolchain; (b) gloop `git_override`: drop the `sed -i` `patch_cmds` and use the patch files `ci/gloop_emscripten.patch` (upstream), `ci/gloop_sysinfo_wasm.patch`, `ci/gloop_portable.patch`, `ci/gloop_windows.patch`, `ci/gloop_linux_old_headers.patch`; (c) tcmalloc `git_override`: same, with `ci/tcmalloc_emscripten.patch` and `ci/tcmalloc_portable.patch` (`patch_strip = 1`). Adds those files to `ci/` and `ci/BUILD` `exports_files`. | GNU `sed -i` fails with BSD sed (macOS) and needs a shell on Windows; `*_sysinfo_wasm` / `tcmalloc_emscripten` are the same edits as patch files. `gloop_portable`: `enforce_gloop_support.h` rejects anything but Clang >= 22 / Linux >= 6.6 / glibc >= 2.39 / libc++ >= 22; with `-DGLOOP_PORTABLE_BUILD=1` the version/OS checks are skipped (C++20, 64-bit, unsigned char and no-exceptions checks remain; libstdc++ is acknowledged). `tcmalloc_portable`: `config.h` rejects non-Linux, and Gloop needs tcmalloc's `malloc_extension`; with the define it compiles (no weak stubs on `_WIN32`), the allocator itself is never linked. `gloop_windows`: what the Windows exec tools need (`__gnu_cxx::hash` fallback for MSVC STL in `hash.h` / `strong_int.h`, `_aligned_malloc` in `port.h`, includes in `sysinfo.cc` / `user_name.cc`, no nsscache dependency, `uint` -> `unsigned int` in `status_builder.cc`, `filewrapper.cc` (cc_embed_data) ported with `std::filesystem`, `_stricmp`). `gloop_linux_old_headers`: ioprio fallback for old kernel headers (manylinux, needed by the CLI). |
| `0002-platform-specific-bazelrc.patch` | `.bazelrc`: move GCC-driver flags under `build:gcc_like` (Linux/macOS via `--enable_platform_specific_config`), add `build:windows` / `build:windows_arm64` for clang-cl, define `GLOOP_PORTABLE_BUILD=1` globally, `-Wno-error` for tcmalloc. | Windows (clang-cl) needs MSVC-style flags; every platform needs the portable define. |
| `0004-gloop-android-bionic.patch` | On top of 0001: adds `ci/gloop_android.patch` as the last entry of the gloop `git_override` `patches` (after `gloop_windows.patch`, which also touches `gloop/base/port.h`, but only `aligned_malloc` near line 573) and to `ci/BUILD` `exports_files`. The gloop patch adds `defined(__BIONIC__)` to the `<byteswap.h>` branch of `gloop/base/port.h` (around line 269). | Android's Bionic libc provides `<byteswap.h>`; without `__BIONIC__` gloop also defines its own `bswap_16/32/64` fallback and the Android NDK build fails. pymecari does not build for Android: the patch is collected from uMecari, which verified it with an arm64-v8a build with NDK 28.2 / API 24 and an emulator smoke test (see uMecari `docs/design/UPSTREAM_PROPOSALS.md`). The condition is never true on the platforms pymecari builds. |
| `0007-tenji-dependency.patch` | Pin Google Tenji at `0c520af`. | Resolve the converter against the same Mecari graph as the binding. |
| `0009-windows-filesystem.patch` | Write the upstream protobuf test fixture in binary mode. | The Windows CRT rewrites serialized newline bytes in text mode. |
| `0010-windows-dependency-portability.patch` | Apply follow-up Gloop and TCMalloc patches after their existing portability patches. | Give macOS `init_google` its required `process_state` dependency; keep Linux CPU-set headers and the cpu_utils dependency out of macOS and Windows sysinfo. macOS and Windows use `std::thread::hardware_concurrency` with a minimum of one. Use Windows synchronization, allocation and CRT APIs for the dependency subset built by the binding. The Gloop callback worker uses a process-lifetime Win32 semaphore and closes its thread handle after startup. |
| `0011-ltsv-reader.patch` | Build the in-memory upstream LTSV reader as a separate target. | A target-local define excludes file, corpus writer and parallel loader code from this translation unit. The upstream CLI still builds the full reader. |
| `0012-xz-decoder-callback.patch` | Adapt XZ's decoder lookup to the exact common callback signature. | Avoid calling through an incompatible function pointer during XZ decoding. |
| `0013-subako-lookup-memo.patch` | Resolve groups of fingerprints, filter definite misses on eligible validated indexes, and memoize decoder lookups after embedded-cache misses. | Each slot publishes a complete fingerprint and ID with one relaxed atomic operation. A zero fingerprint or failed allocation uses the original decoder. |
| `0014-zlib-version.patch` | Require zlib 1.4 in the Bazel graph. | Supersedes the transitive 1.3.2 pin affected by [CVE-2026-85091](https://osv.dev/vulnerability/CVE-2026-85091). |
| `0015-connected-whitespace.patch` | Keep valid, reachable starts and valid ends when extending a fallback span across whitespace. | Moving the start back over the space after a zero-width joiner can disconnect a valid input. |
| `0016-dependency-safety.patch` | Adapt the XZ encoder lookup to the shared callback type and skip zero-length copies in marisa-trie. | Full instrumentation detected an indirect call through a different function type and null sources passed to memcpy. |
| `0017-windows-stat.patch` | Map missing POSIX file predicates to the Windows CRT mode bits. | The upstream filesystem reader uses `S_ISDIR` and `S_ISREG` when built with clang-cl. |
| `0018-reuse-feature-keys.patch` | Reuse the accent key prefix, the node key buffer and the most recent left and right character features within a sentence. | Competing nodes often share a boundary. Keep the original feature order and the full-window check at sentence start. Use the grouped resolver from 0013. Skip deferred lookup and boundary reuse during collection and debugging. |
| `0019-reuse-resolved-features.patch` | Reuse resolved boundary IDs and short context-independent features. Check dictionary boundaries once per spelling. | Requires 0013 and 0018. Preserve score order. A bounded table belongs to one extractor. Concurrent callers bypass it when busy. Compare all five models, including rankings and diagnostics, with an independent build. |

The v0.7 candidate overlay consists of 15 patches (0001, 0002, 0004, 0007 and 0009–0019) for Mecari
(`4c44452e73ad097f327999efd3e6e4d7a26811dd`). The tracked files are generated
from the clean upstream tree and are applied in lexical order.  Patches 0003,
0005, and 0006 were removed because their fixes are already present in the
selected upstream/Subako/Gloop revisions; carrying them would duplicate or
conflict with upstream changes. 0008 was also retired in 0.5.1.

## Historical 0.6.0 overlay (2026-12-29)

The v0.6.0 files 0001, 0002, 0004, 0007 and 0009 through 0015 applied in order
to Mecari `651b2de` on Linux x86_64. The Tenji pin includes the portable
iterator declaration, so 0008 is retired. Mecari now provides the filesystem
status checks previously carried in 0009.

## Historical clean-tree re-audit (2026-12-25)

The eight tracked overlays (`0001`, `0002`, `0004`, `0007`--`0011`) apply in
lexical order to a clean Mecari archive at the pinned commit. The nested
TCMalloc sequence (`tcmalloc_emscripten.patch`, `tcmalloc_portable.patch`, and
`tcmalloc_windows.patch`) also applies to the pinned TCMalloc archive.

The effective Gloop nested order is
`gloop_emscripten.patch`, `gloop_sysinfo_wasm.patch`, `gloop_portable.patch`,
`gloop_windows.patch`, `gloop_linux_old_headers.patch`,
`gloop_windows_extra.patch`, then `gloop_android.patch`; all seven apply to
the clean pinned Gloop archive. The TCMalloc nested order also applies. A
previous standalone test of `gloop_portable.patch` was invalid because it
omitted the two upstream Gloop patches that precede it in the Bzlmod override.
`0004` remains an isolated Android/Bionic overlay from uMecari; pymecari does
not formally support Android.

The audit applied the outer files with `git apply --no-index` to a `git
archive` of the pinned Mecari tree. Bazel applies the inner Bzlmod override
entries through the repository rule's `ctx.patch`; their order is the explicit
order in `MODULE.bazel`, which is why the two upstream Gloop patches precede
the local portable patch.

Verified with these patches (`6d5ecda` and the v0.5 rebase):

- native owner, 2026-12-15: macOS 26 arm64, Xcode clang 17 (Bazel's default
  toolchain): `python3 scripts/build_native.py --macos-min 11.0 --test` builds
  `libmecari_capi.dylib` and the native gtest suite passes; the same from an
  unpacked sdist (`python -m build --sdist`) and without git
  (`PYMECARI_NO_GIT=1`, built-in applier: workspace identical to `git apply`).
- 0004 added, 2026-12-15: macOS 26 arm64, Xcode clang 17: `python3 scripts/build_native.py
  --macos-min 11.0 --test` builds and the native gtest suite passes; the fetched
  gloop `port.h` carries both the `gloop_windows` and the `gloop_android` hunks;
  the built-in applier gives the same workspace as `git apply` for 0001-0004.
  0004 has not been built for Android by pymecari (Android NDK 28.2 / API 24
  verification is uMecari's).
- platform probe: Windows x64 / arm64 with clang-cl 22.1.3 (inference smoke in
  CI), manylinux CLI.
- 0001-0006, 2026-12-17 (PR #37): the wheel CI builds all six wheels and passes the install
  tests (golden outputs included) on Python 3.11-3.15 and 3.13t-3.15t, and the Linux
  x86_64 / aarch64 compatibility jobs match the official CLI. On WSL2 Ubuntu 24.04 with
  clang 18, the native gtest suite (37 tests) passes in a plain build, with TSan (0 warnings)
  and with ASan (0 errors).
- 0001-0006, 2026-12-19: on WSL2 Ubuntu 24.04 with clang 18, `bazel test //pymecari_native/tests:all` with
  `MECARI_TEST_MODEL_DIR` set (`models-20261217`, so the per-model tests run) passes under the upstream
  `--config=ubsan`, `--config=asan` and `--config=tsan` (30 test cases each, no sanitizer report).

Not needed any more: the native owner's earlier `rules_cc` patch (plain unix
toolchain with Homebrew LLVM 22 on macOS) became unnecessary once
`GLOOP_PORTABLE_BUILD` removed the Clang 22 / libc++ 22 requirement.
