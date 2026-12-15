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

Patches 0001-0003 are owned by the platform probe (branch `probe/platforms`)
and are taken from there unchanged (currently `6d5ecda`); send changes to them there.

| Patch | What | Why |
|---|---|---|
| `0001-portable-module-overrides.patch` | `MODULE.bazel`: (a) expose `@local_config_cc` (`cc_configure_extension`) so `.bazelrc` can pick the clang-cl toolchain; (b) gloop `git_override`: drop the `sed -i` `patch_cmds` and use the patch files `ci/gloop_emscripten.patch` (upstream), `ci/gloop_sysinfo_wasm.patch`, `ci/gloop_portable.patch`, `ci/gloop_windows.patch`, `ci/gloop_linux_old_headers.patch`; (c) tcmalloc `git_override`: same, with `ci/tcmalloc_emscripten.patch` and `ci/tcmalloc_portable.patch` (`patch_strip = 1`). Adds those files to `ci/` and `ci/BUILD` `exports_files`. | GNU `sed -i` fails with BSD sed (macOS) and needs a shell on Windows; `*_sysinfo_wasm` / `tcmalloc_emscripten` are the same edits as patch files. `gloop_portable`: `enforce_gloop_support.h` rejects anything but Clang >= 22 / Linux >= 6.6 / glibc >= 2.39 / libc++ >= 22; with `-DGLOOP_PORTABLE_BUILD=1` the version/OS checks are skipped (C++20, 64-bit, unsigned char and no-exceptions checks remain; libstdc++ is acknowledged). `tcmalloc_portable`: `config.h` rejects non-Linux, and Gloop needs tcmalloc's `malloc_extension`; with the define it compiles (no weak stubs on `_WIN32`), the allocator itself is never linked. `gloop_windows`: what the Windows exec tools need (`__gnu_cxx::hash` fallback for MSVC STL in `hash.h` / `strong_int.h`, `_aligned_malloc` in `port.h`, includes in `sysinfo.cc` / `user_name.cc`, no nsscache dependency, `uint` -> `unsigned int` in `status_builder.cc`, `filewrapper.cc` (cc_embed_data) ported with `std::filesystem`, `_stricmp`). `gloop_linux_old_headers`: ioprio fallback for old kernel headers (manylinux, needed by the CLI). |
| `0002-platform-specific-bazelrc.patch` | `.bazelrc`: move GCC-driver flags under `build:gcc_like` (Linux/macOS via `--enable_platform_specific_config`), add `build:windows` / `build:windows_arm64` for clang-cl, define `GLOOP_PORTABLE_BUILD=1` globally, `-Wno-error` for tcmalloc. | Windows (clang-cl) needs MSVC-style flags; every platform needs the portable define. |
| `0003-build-tool-without-init-google.patch` | `build_short_string_prefix_map_data` (a build-time data generator): `InitGoogle` -> `absl::ParseCommandLine`. | `InitGoogle` pulls in gloop's Linux-only process/signal/RCU code, so the analyzer libraries could not be built on macOS/Windows. |

Verified with these patches (`6d5ecda`):

- native owner, 2026-12-15: macOS 26 arm64, Xcode clang 17 (Bazel's default
  toolchain): `python3 scripts/build_native.py --macos-min 11.0 --test` builds
  `libmecari_capi.dylib` and the native gtest suite passes; the same from an
  unpacked sdist (`python -m build --sdist`) and without git
  (`PYMECARI_NO_GIT=1`, built-in applier: workspace identical to `git apply`).
- platform probe: Windows x64 / arm64 with clang-cl 22.1.3 (inference smoke in
  CI), manylinux CLI.

Not needed any more: the native owner's earlier `rules_cc` patch (plain unix
toolchain with Homebrew LLVM 22 on macOS) became unnecessary once
`GLOOP_PORTABLE_BUILD` removed the Clang 22 / libc++ 22 requirement.
