# v0.5.0 dependency and upstream audit

Status: audit snapshot, 2026-12-25 JST. This document records the RC1
dependency state observed in the working tree; it does not move the repository
submodule or change a Bazel pin. The RC1 source identity used for the generated
SPDX report is `863d9858c3ccffdc6c0693d677fea6669ae0e049` (the detached
source used by the RC1 package build).

## Fixed points inspected

| Component | pymecari 0.4 fixed point | v0.5 investigation point | Evidence |
|---|---|---|---|
| pymecari | `96d81b5d3769f8b4b081f01579017b19441270f9` | `863d9858c3ccffdc6c0693d677fea6669ae0e049` (detached RC1 package build) | `rc1-versioned-build-package.log` |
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

## Reproducible SPDX and vulnerability evidence

The deterministic generator is `scripts/generate_sbom.py`. The RC1 report was
generated without changing the build workspace with:

```text
python scripts/generate_sbom.py \
  --artifact-report .cache/v050/rc1-versioned-artifact-audit.json \
  --components docs/audit/sbom-components-v0.5.0.json \
  --source-sha 863d9858c3ccffdc6c0693d677fea6669ae0e049 \
  --build-tool "Bazel 9.4.0 (bazelisk)" \
  --build-tool "clang-18 (Linux candidate)" \
  --test-command "bazelisk cquery deps(//pymecari_native:mecari_capi) --output=label --noimplicit_deps" \
  --test-command "native capi_test + tenji_test (candidate)" \
  --runtime "Linux x86_64 RC1 candidate" \
  --output .cache/v050/remaining-work/pymecari-v050-rc1.spdx.json
```

The generated report contains the RC1 Linux x86_64 wheel and sdist inventory,
the resolved native component pins, and the four target-specific cquery
closures. It is intentionally marked **incomplete**: the isolated module-graph
replay reported the `googleapis/envoy_api` extension error, and final macOS,
Windows and Linux aarch64 closures are not present. The generated private
scratch report is not a release asset; regenerate it from the exact final
artifact report before publication.

Vulnerability applicability is recorded separately in
[`dependency-security.md`](dependency-security.md). The current review covers
the optional Python packages and the exact CI pins (`ruff==0.17.7`,
`mypy==2.4.1`, `pytest==9.2.0`) but is not a native-Bazel vulnerability scan.
The OSV records and their scope must be rescanned against the final build
environment; no blanket "all dependencies clean" claim is made here.

## Patch disposition

The tracked pymecari portability patches were checked against an exported
clean Mecari `e6e47b6` tree. The retained v0.5 set is 0001, 0002, 0004, 0007,
0008, 0009, 0010 and 0011. The overlays 0003, 0005 and 0006 are historical entries whose fixes
are already present upstream. The current source and patch pins must remain
fixed while the RC1 artifact evidence is reviewed.

| Patch | Current finding | v0.5 action |
|---|---|---|
| 0011 | The native library needs only the in-memory LTSV parser from `mecari/io.cc`. | Compile that subset under a target-local define. Linux cquery includes `//mecari:pymecari_ltsv_reader` and excludes `//mecari:io` and bounded_bundle. Other link paths can still include filesystem and Gloop base utilities. |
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

## Remaining release checks

The RC1 evidence closes the Linux x86_64 configured graph and artifact
inventory, but the following remain open and must not be silently converted to
complete-audit claims:

1. Resolve the isolated `googleapis/envoy_api` extension error, or document
   why that training/WASM-side extension is outside the RC1 inference closure.
2. Capture exact setuptools and wheel versions in the isolated build
   environment and rescan the final sdist/wheels with the OSV database version
   and timestamp retained.
3. Produce independent native link/dependency scans for macOS, Windows and
   Linux aarch64 wheels. The Linux x86_64 `readelf`/`ldd` result does not cover
   those platforms.
4. Re-run the model manifest and SHA-256 checks for `models-20261223`. The
   source update and model update are separate compatibility claims.

The audit does not make an Android, WASM, or full ICU support claim for
pymecari. It records upstream hooks and the local patch rationale so those
claims can be tested or explicitly kept out of the v0.5 support matrix.

## Configured Linux dependency closure, 2026-12-25

On WSL2 x86_64 with Bazel 9.4.0 and Clang 18, the RC1 overlay plus the
native changes from `4580537` built the shared library and both test targets.
For the concrete Linux target (including implicit dependencies) run in
`build/ws`:

```sh
bazelisk cquery 'deps(//pymecari_native:libmecari_capi.so)' --config=opt --output=label
bazelisk aquery 'mnemonic("CppLink", //pymecari_native:libmecari_capi.so)' --config=opt --output=text
```

The 4,677 configured labels include Google RPC status protobuf targets.
The link command uses `google/rpc/_objs/status_proto/status.pb.pic.o`
and `tcmalloc/_objs/malloc_extension/malloc_extension.pic.o`. Neither
the configured labels nor the link action reference `envoy_api`,
`com_google_googleapis_imports`, the TCMalloc allocator implementation
`tcmalloc.cc`, or an allocator override. In particular, excluding the
unresolved extension cannot be used to exclude all of googleapis from the
component list. The full module graph still reports a repository mapping
error outside this configured dependency set.

The plain opt build (`aabbe6e969029534cf7bacadca2ee1c86d2b97164a0142d58778096e1dfbd80e`)
uses dynamic libstdc++ and libgcc_s. Check the separate
`--config=pymecari_static_cxx` build for wheel distribution.

## ABI 1.9 Linux link check

At `47a7ce1` the Linux x86_64 static-C++ build had the same 37
`mecari_*` exports as the header. `readelf -d` found libm, libc and
the dynamic loader. The local Ubuntu build requires GLIBC_2.38 and
cannot establish the manylinux_2_28 release baseline.

Reproduce in the generated workspace with the same Clang 18 toolchain.

```sh
bazelisk cquery --config=opt --config=pymecari_static_cxx 'deps(//pymecari_native:libmecari_capi.so)' --output=label
bazelisk aquery --config=opt --config=pymecari_static_cxx 'mnemonic("CppLink", //pymecari_native:libmecari_capi.so)' --output=text
```

The second command included zlib objects, `status.pb.pic.o` and TCMalloc
extension and hook objects. The prior notice incorrectly grouped these with
build-only dependencies. Their license texts were added after this build.
They came from the resolved `zlib+`, `googleapis+` and `tcmalloc+` repositories.
The [component manifest](sbom-components-v0.5.0.json) retains the earlier
artifact fields as historical evidence. It also lists these additional
components for subsequent inventory generation. Link inputs alone do not
prove retention of every symbol after dead-code elimination.

## Configured inputs for individual wheels

The Linux x86-64 configured link at the `da69a3b` checkpoint included
`rules_cc+/cc/runfiles/_objs/runfiles/runfiles.pic.o`. The resolved
`rules_cc` module reports 0.2.31 and its runfiles source carries the
Bazel Authors' Apache-2.0 notice. The [license text](../../licenses/rules_cc-LICENSE)
was copied from that module. Its SHA-256 is
`58d1e17ffe5109a7ae296caafcadfdbe6a7d176f0bc4ab01e12a689b0499d8bd`.

The wheel workflow requests a separate `native-inputs-<platform>` artifact.
The build script runs `aquery` on the platform-specific CppLink target
with the build flags. It records configured Bazel object and library paths,
action key, module and lock digests, before/after repair library digests,
final wheel SHA-256, build revision and matching bundled license hashes.
Check the run's checkout revision, including the synthetic merge revision
on PR runs. A null notice hash requires review. Matching by filename is
only an inventory aid. No compiler environment, raw query data or local
absolute paths are uploaded by this report.

System link flags, library contents retained after dead-code elimination,
header-only components and source provenance need separate review. The
reports do not automatically set the SPDX completeness flag.
<!-- TODO(verify): reconcile final releases against the configured inputs and toolchain licenses. -->

## Six development wheels at `129ff52`

The [distribution record](distribution-129ff52.json) binds each wheel
to its native report. The [component inventory](components-129ff52.json)
records the 17 repository groups across all targets. The patched module
matched the Windows reports using CRLF and the other reports using LF.
All lockfile hashes matched. Versions were checked against the upstream
pin, patched module or resolved lockfile. License identifiers and source
links use the earlier inventory as a starting point.

| Platform | Configured object and library paths | Repository groups |
|---|---:|---:|
| Linux x86-64 | 982 | 17 |
| Linux aarch64 | 981 | 17 |
| macOS arm64 and x86-64, each | 273 | 17 |
| Windows arm64 and x64, each | 271 | 16 |

The Windows reports omit the zlib group. All 100 wheel-to-repository
mappings had a notice digest matching a checked-in license file.
The wheel inventory verified the packaged texts separately. The local
SPDX run generated 100 relationships for six wheels and rejected a
request for a complete report. Header-only dependencies, toolchain
inputs, linker retention, the release source archive and an advisory
scan remain outside this result. The RC1 inventory describes its own
historical revision.
<!-- TODO(verify): resolve remaining inputs and scan the final distribution set. -->
