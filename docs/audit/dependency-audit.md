# v0.5.0 dependency and upstream audit

Status: audit snapshot, 2026-12-24 UTC/JST. This document records the
dependency state observed in the working tree; it does not move the repository
submodule or change a Bazel pin.

## Fixed points inspected

| Component | pymecari 0.4 fixed point | v0.5 investigation point | Evidence |
|---|---|---|---|
| pymecari | `96d81b5d3769f8b4b081f01579017b19441270f9` | same working tree | `git rev-parse HEAD` |
| Mecari source submodule | `00416d6d72baf77b68d848cb88bb68dd93cab6fe` (`models-20261217`) | `e6e47b6bf48fe26dff37d8eb224374674626a676` (`main`, 2026-12-23) | `git -C third_party/mecari show-ref`, `git log` |
| Mecari model release | `models-20261217` | `models-20261223` points to `ff0b7ea4807b7977d67d478d5ace3a0b55405b19` | upstream tag ref |
| Tenji source candidate | n/a | `18dbfae69ce89557cf8c4c9a14490e8ce2849590` (`main`, 2026-12-23) | `.cache/v050/tenji` |
| Subako NLP | `c02a6f39035a1172ad12bc27c2e1301d6f01fe2b` | `56c1f956ba336cbff24255c93a65836b8e9fe93d` | Mecari/Tenji `MODULE.bazel` |
| Gloop | `a6633c520b1324de046a5b55cd3662aaa20e379f` | `ecf1492b40015f1958f4cf2f66a25ed0c64ddc4b` | Mecari/Tenji `MODULE.bazel` |
| Abseil C++ | `eff33cfb3b55efb344cd6f82cbebde6335c0175c` | `c74b5eef58a62c50fff819c69773e93ef9afd356` | Mecari/Tenji `MODULE.bazel` |
| TCMalloc | `0c30c0f90303784ddcee8f7e9311bf5574f888f7` | `5cdc16a61ceb97d4e06a4fa6f8957f8aca353684` | Mecari/Tenji `MODULE.bazel` |

The Mecari source diff from `00416d6` to `e6e47b6` is 108 files, 6,567
insertions and 965 deletions. The 15 commits in the range are listed by
`git -C third_party/mecari log --reverse 00416d6..e6e47b6`; the inference
relevant changes include mcorpus/empty-pron handling, yoon and numeric
verbalization fixes, deterministic FlatBuffer construction, Tenji sub-myriad
number handling, reduced ICU/XZ memory use, and removal of the deprecated ICU
WASM compatibility shim. Web-demo-only changes are present in the same range
but are not treated as Python API evidence.

## Resolved dependency changes

The resolved direct pins in the new Mecari `MODULE.bazel` are:

| Dependency | Version / commit change | Range count | Review result |
|---|---|---:|---|
| `rules_cc` | 0.2.30 -> 0.2.31 | n/a | Required by current upstream toolchain files. |
| `protobuf` | 37.0 -> 37.1 | n/a | Required by current upstream BUILD graph. |
| `abseil-cpp` | old -> `c74b5eef58a62c50fff819c69773e93ef9afd356` | 58 | Pin retained by current Gloop compatibility. |
| `gloop` | old -> `ecf1492b40015f1958f4cf2f66a25ed0c64ddc4b` | 98 | Includes upstream filewrapper, hash, sysinfo and Elias--Fano changes; local portability patches must be rebased. |
| `subako_nlp` | old -> `56c1f956ba336cbff24255c93a65836b8e9fe93d` | 8 | Includes EntryDecoder order fix, static FeatureLookupCache, `Decoder::Find` use, deterministic builders, and cache-preserving prune/quantize. Local 0005/0006 are superseded. |
| `tcmalloc` | old -> `5cdc16a61ceb97d4e06a4fa6f8957f8aca353684` | 20 | Still used for upstream auxiliary APIs; the allocator is not assumed to be globally replaced by pymecari. |

The range counts were obtained with `git rev-list --count OLD..NEW` in
isolated clones under `.cache/v050/deps`. They are counts from the old pin to
the selected pin, not counts to dependency HEAD.

The new upstream also adds an ICU data override patch and selects the stripped
Mecari ICU data archive by default. This is a build/runtime behavior change:
standalone tools must find the runfiles data or explicitly select
`full_icu_dat` when they require the full data set. The removed
`mecari/bazel/icu_wasm_data.bzl` is a compatibility-shim removal, not evidence
that ICU data is optional.

The candidate Linux build generated a workspace lock and passed both native
gtest targets. The lock is a build-workspace artifact and is not copied into
the repository. Its recorded values are Bazel 9.4.0, `MODULE.bazel` SHA-256
`5284d83c8c01a50a0ba40e9eac9c99a93ed711079c7b0c3a15989753a3e311db`, and
`MODULE.bazel.lock` SHA-256
`4cc52e653b51df66455aab6e469b799ebe69a2435a48913b41616d29be26ebb1`.
The isolated `bazel mod graph --lockfile_mode=update --output=text` replay is
saved as `.cache/v050/mod-graph-resolved.txt` with SHA-256
`4772c88f0d40e3bd11621503235c844696b6e6feef76c0f9cf410cbde2d66522`.
That replay reported one `googleapis/envoy_api` extension error, so it is
evidence of the graph used by the successful native build but not a claim that
the complete transitive graph has been independently replayed. The exact scope,
pins, licenses and unresolved items are machine-readable in
[`sbom-components-v0.5.0.json`](sbom-components-v0.5.0.json).

## Built artifact closure

The Linux x86_64 candidate library was inspected separately from the full
module graph. `bazel cquery 'deps(TARGET)' --output=label --noimplicit_deps`
completed successfully for the C ABI target (3,740 labels), the official CLI
(3,923), `capi_test` (3,811), and `tenji_test` (3,800). The four raw outputs,
their SHA-256 values, and the target-specific scope are recorded in the SBOM
component manifest. This is evidence for the actual inference, CLI, and test
closures used by the successful build; it does not include training-only or
WASM-only targets.

For `libmecari_capi.so` (SHA-256
`a297656d9ac1a306fe8c331de33262294e2433a09f2d56ae7d8f8f590ddee923`),
`readelf -d` and `ldd` reported only `libm.so.6`, `libstdc++.so.6`,
`libgcc_s.so.1`, `libc.so.6`, and the Linux loader as ELF runtime dependencies.
The Mecari, Tenji, Abseil, Gloop, Subako, FlatBuffers, ICU, XZ, and other
native components are statically represented in the cquery closure; their
absence from ELF `NEEDED` is expected. This link inspection covers Linux
x86_64 only. macOS, Windows and Linux aarch64 still require independent
link/dependency scans.

## Patch disposition

The six existing pymecari patches were checked against an exported clean
Mecari `e6e47b6` tree. None of the six applies unchanged. This is expected for
patches that target the old `MODULE.bazel` context, but it must be resolved
before changing `native/UPSTREAM_COMMIT`.

| Patch | Current finding | v0.5 action |
|---|---|---|
| 0001 portable module overrides | Fails unchanged at `MODULE.bazel`/`ci/BUILD`. Upstream now already carries `gloop_sysinfo_wasm.patch`, `tcmalloc_emscripten.patch`, the ICU data override, and GCC-like flag scoping. The local `cc_configure_extension`, Gloop portable/Windows/old-kernel patches, and TCMalloc portable patch remain candidates. | Rebase against the new module. Do not duplicate upstream's already integrated patch files. The Windows filewrapper hunk needs manual rebase because Gloop replaced `fts` with a recursive `dirent` implementation. |
| 0002 platform-specific Bazel config | Fails at the old `.bazelrc` context. Upstream already scopes GCC-like options. | Rebase only the still-needed `GLOOP_PORTABLE_BUILD`, TCMalloc warning, clang-cl toolchain and Windows ARM64 settings. |
| 0003 build tool without `InitGoogle` | Integrated upstream as `02f64fcf96520bde95381440ac887ba54f462e14`; the old patch fails because the source already uses `absl::ParseCommandLine`. | Retire; do not carry a duplicate patch. |
| 0004 Android Bionic | The `gloop/base/port.h` hunk applies unchanged to Gloop `ecf1492`. | Preserve as an isolated optional patch if the v0.5 patch set still exposes the Android overlay. pymecari itself does not claim Android support. |
| 0005 EntryDecoder evaluation order | Integrated in Subako as `118f625c70053886545d02aee6ba9fd333a3ed1a`; the source is already fixed. | Retire; do not carry a duplicate patch. |
| 0006 feature lookup cache | Superseded by upstream Subako. `FeatureIndexer` now has uncached and model-provided 2-way cached implementations, validates the cache header and entries, and uses Gloop `Decoder::Find`. | Retire completely. The upstream cache must be tested, not replaced by the old 2 MiB direct-mapped runtime cache. |

The old 0006 implementation is materially different from upstream's current
implementation: it allocated a per-indexer cache at runtime, while Subako now
loads and validates a static cache embedded in the model and falls back to the
Elias--Fano decoder. Treating the old patch as a performance optimization would
discard upstream model-format validation and could change memory behavior.

## Migration work and verification status

An exported upstream tree is available at
`.cache/v050/upstream-new-20261224` for local experiments only. Dependency
clones are under `.cache/v050/deps`; none are tracked or used as the repository
submodule checkout. The initial sequential `git apply --check` result was:

```
0001 FAIL (MODULE.bazel, ci/BUILD; upstream files already exist)
0002 FAIL (.bazelrc context)
0003 FAIL (already integrated)
0004 FAIL (MODULE.bazel, ci/BUILD context; Gloop source hunk applies)
0005 FAIL (already integrated)
0006 FAIL (already integrated)
```

The result is a migration task, not a compatibility pass. The retained patch
set has now been regenerated from the clean v0.5 candidate tree: 0001, 0002,
and 0004 apply in lexical order with both `git apply` and pymecari's no-Git
unified-diff applier. Patches 0003, 0005, and 0006 are retired because the
corresponding fixes are already upstream. The native
target on each supported host. In particular, the rebased Windows filewrapper
patch requires a compile test; a textual patch application is insufficient.

## Required follow-up checks

Before adopting `e6e47b6` and `models-20261223` in the release candidate:

1. Resolve the actual Bzlmod graph with the repository's Bazel/Bazelisk version
   and save the graph/build configuration in the v0.5 evidence directory.
2. Rebase and test the remaining portability patches, then verify the built
   workspace is identical between `git apply` and the built-in sdist applier.
3. Build the native library and run the native tests against the new Mecari
   source. Include a clean upstream CLI comparison for all five Mecari model
   kinds and the Tenji path once the Tenji overlay is integrated.
4. Verify the new stripped ICU data path in a wheel and an unpacked sdist,
   including a process whose current directory is outside the repository and
   a run with `RUNFILES_DIR` unset.
5. Verify the new Subako static cache with cache-present, cache-absent,
   malformed-cache and quantized/pruned model fixtures. Compare output and
   memory to the uncached decoder; do not infer a speedup from the commit
   message.
6. Re-run the model manifest and SHA-256 checks for `models-20261223`. The
   source update and model update are separate compatibility claims.

The audit does not make an Android, WASM, or full ICU support claim for
pymecari. It records upstream hooks and the local patch rationale so those
claims can be tested or explicitly kept out of the v0.5 support matrix.
