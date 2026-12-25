# Third-party notices

pymecari is licensed under the Apache License 2.0 (see [LICENSE](LICENSE)).
pymecari is an unofficial community project and is not an official Google product.

The native library shipped in pymecari wheels (`libmecari_capi.so`, `libmecari_capi.dylib`,
`mecari_capi.dll`) is built from the upstream Mecari source and **statically links** the
third-party components listed below. This file lists each component, the version pinned by the
build, its license and where the license text comes from.

Status of this document: the v0.5 RC1 list is derived from the resolved
Mecari `e6e47b6bf48fe26dff37d8eb224374674626a676` overlay and the pinned
license files, checked on 2026-12-25. The candidate also pins Google Tenji at
`18dbfae69ce89557cf8c4c9a14490e8ce2849590`. The Linux x86_64 candidate
dependency graph was checked with target-specific Bazel `cquery` closures and
the native ELF `readelf`/`ldd` result; the latter reports only system runtime
libraries because the Mecari/Tenji stack is statically represented in the
closure. 🚧 macOS, Windows and Linux aarch64 link scans remain open, and the
isolated full module-graph replay reported a `googleapis/envoy_api` extension
error. See [`docs/audit/dependency-audit.md`](docs/audit/dependency-audit.md)
and [`docs/audit/sbom-components-v0.5.0.json`](docs/audit/sbom-components-v0.5.0.json)
for the exact SHA-256 evidence and unresolved scope. The RC1 package-build
source was detached at `863d9858c3ccffdc6c0693d677fea6669ae0e049`.

Every wheel ships the full license texts: see section 4.

## 1. Mecari (upstream)

| | |
|---|---|
| Component | Mecari C++ core |
| Version | git commit `e6e47b6bf48fe26dff37d8eb224374674626a676` (v0.5 RC1 overlay; repository submodule remains separately pinned) |
| Copyright | Copyright Google LLC |
| License | Apache-2.0 |
| Source | <https://github.com/google/mecari> |
| License text | `third_party/mecari/LICENSE` |

Mecari is "not an official Google Product" (upstream README). pymecari applies the retained
portability and Tenji/Windows patches from `patches/` to an extracted copy of the upstream tree at
build time; fixes already present in the selected upstream/Subako/Gloop revisions are not duplicated.
The patched files are those of the components named here; the upstream source in
`third_party/mecari` is unchanged in the repository.

### Mecari models (not redistributed)

The models (`mecari_*.bin` in the current release, with legacy `.bin.xz` accepted; release
[`models-20261223`](https://github.com/google/mecari/releases/tag/models-20261223)) are published by
Google under the Apache License 2.0. pymecari does **not** bundle them; they are downloaded from the
official release at runtime and verified with SHA256.

### Google Tenji (candidate v0.5 integration)

The optional Tenji converter follows the separate [google/tenji](https://github.com/google/tenji)
project. Its source is pinned for the v0.5 candidate at commit
`18dbfae69ce89557cf8c4c9a14490e8ce2849590` and its license text is retained in
`licenses/tenji-LICENSE`. The whitespace model `ja_tenji_whitespace.bin` is downloaded from the
Tenji `models-20261222` release and is not redistributed. The Linux x86_64 candidate graph includes
the Tenji path; other platform link scans remain unverified and are not implied by this notice.

## 2. Statically linked into the native library

Versions are the Bazel module versions requested by upstream `MODULE.bazel`. Where upstream uses
`git_override`, the overriding commit is what is actually built (the overlay build keeps upstream as
the root module so these overrides apply; see [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)).

| Component | Version built | License (SPDX) | Upstream | License file checked |
|---|---|---|---|---|
| Abseil C++ | `20260817.0`, overridden to commit `c74b5eef58a62c50fff819c69773e93ef9afd356` | Apache-2.0 | <https://github.com/abseil/abseil-cpp> | [LICENSE](https://github.com/abseil/abseil-cpp/blob/20260817.0/LICENSE) |
| Gloop | commit `ecf1492b40015f1958f4cf2f66a25ed0c64ddc4b` (+ upstream/pymecari patches) | Apache-2.0 | <https://github.com/abseil/gloop> | [LICENSE](https://github.com/abseil/gloop/blob/ecf1492b40015f1958f4cf2f66a25ed0c64ddc4b/LICENSE) |
| Subako NLP | commit `56c1f956ba336cbff24255c93a65836b8e9fe93d` (+ upstream/pymecari patches) | Apache-2.0 | <https://github.com/google/subako-nlp> | [LICENSE](https://github.com/google/subako-nlp/blob/56c1f956ba336cbff24255c93a65836b8e9fe93d/LICENSE) |
| Protocol Buffers | `37.1` | BSD-3-Clause | <https://github.com/protocolbuffers/protobuf> | [LICENSE](https://github.com/protocolbuffers/protobuf/blob/v37.1/LICENSE) |
| FlatBuffers | `25.12.19` (BCR `25.12.19.bcr.1`) | Apache-2.0 | <https://github.com/google/flatbuffers> | [LICENSE](https://github.com/google/flatbuffers/blob/v25.12.19/LICENSE) |
| ICU (ICU4C) | `78.2` (BCR `78.2.bcr.3`, with upstream `ci/icu_asan_odr.patch`) | Unicode-3.0, plus the third-party terms in ICU's LICENSE (see below) | <https://github.com/unicode-org/icu> | [LICENSE](https://github.com/unicode-org/icu/blob/release-78.2/LICENSE) |
| RE2 | `2025-11-05` (BCR `2025-11-05.bcr.1`) | BSD-3-Clause | <https://github.com/google/re2> | [LICENSE](https://github.com/google/re2/blob/2025-11-05/LICENSE) |
| xxHash | `0.8.3` (BCR `0.8.3.bcr.1`) | BSD-2-Clause (library) | <https://github.com/Cyan4973/xxHash> | [LICENSE](https://github.com/Cyan4973/xxHash/blob/v0.8.3/LICENSE) |
| marisa-trie | `0.3.1` (BCR `0.3.1.bcr.2`) | BSD-2-Clause OR LGPL-2.1-or-later — **pymecari uses it under BSD-2-Clause** | <https://github.com/s-yata/marisa-trie> | [COPYING.md](https://github.com/s-yata/marisa-trie/blob/v0.3.1/COPYING.md) |
| XZ Utils — liblzma | `5.4.5` (BCR `5.4.5.bcr.9`, with upstream `ci/xz_emscripten.patch`) | Public domain (liblzma in 5.4.x; see note) | <https://github.com/tukaani-project/xz> | [COPYING](https://github.com/tukaani-project/xz/blob/v5.4.5/COPYING) |
| libunibreak | `8.0` | Zlib | <https://github.com/adah1972/libunibreak> | [LICENCE](https://github.com/adah1972/libunibreak/blob/libunibreak_8_0/LICENCE) |
| GCC runtime: libstdc++, libgcc (`libgcc.a`, `libgcc_eh.a`) — **Linux wheels only** | from the newest gcc-toolset in the `manylinux_2_28` image, the GCC installation clang selects (`--config=pymecari_static_cxx`, see [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md#5-overlay-build)) | GPL-3.0-or-later WITH GCC-exception-3.1 | <https://gcc.gnu.org/> | [GCC Runtime Library Exception 3.1](https://www.gnu.org/licenses/gcc-exception-3.1.html) |
| LLVM libc++ / libc++abi (if statically linked) | toolchain-dependent | Apache-2.0 WITH LLVM-exception | <https://github.com/llvm/llvm-project> | [libcxx/LICENSE.TXT](https://github.com/llvm/llvm-project/blob/main/libcxx/LICENSE.TXT) |

The Linux v0.5 native link includes protobuf. See the [resolved dependency audit](docs/audit/dependency-audit.md).
<!-- TODO(verify): whether libc++ is statically linked on each OS (macOS normally uses the system libc++; Windows uses the MSVC runtime?) and the exact LLVM version used. -->
<!-- TODO(verify): which ICU data (.dat slice from @icu//icu4c/source/common:platform) is embedded; if it contains the CJ word-break dictionary (cjdict), the IPADIC-derived notice in ICU's LICENSE applies to the binary. -->

### Notes on specific components

- **ICU.** ICU's LICENSE file contains the Unicode License V3 for ICU itself followed by
  "Third-Party Software Licenses" (Chinese/Japanese word break dictionary data derived from IPADIC,
  Lao and Burmese word break dictionary data, the Time Zone Database, Google double-conversion, nlohmann/json,
  and autoconf build files that are not part of the binary). pymecari redistributes ICU's **complete**
  LICENSE file rather than an excerpt, so every notice that may apply to the embedded code and data is included.
- **marisa-trie** is dual-licensed (BSD-2-Clause OR LGPL-2.1-or-later). pymecari elects the
  **BSD-2-Clause** option, which allows static linking with attribution only. Only the BSD-2-Clause
  text is shipped.
- **xz / liblzma.** For XZ Utils 5.4.x, liblzma is in the **public domain** (the switch of liblzma to
  0BSD happened in XZ Utils 5.6.0). Only liblzma is linked; the xz command-line tools, the LGPL getopt
  replacement and the GPL scripts are not built into pymecari. The COPYING file of 5.4.5 is shipped for reference.
  If the pinned version is ever bumped to 5.6 or later, update this entry to 0BSD.
- **GCC runtime (Linux wheels).** libstdc++ and libgcc are GPL-3.0-or-later with the GCC Runtime
  Library Exception 3.1, which permits distributing the resulting object code (the "Target Code") under
  terms of our choice; the exception attaches no notice condition. It is listed here for transparency.
  The runtime's symbols are hidden (not exported) from `libmecari_capi.so`.
  <!-- TODO(verify): record the exact gcc-toolset / libstdc++ version per architecture (the `.comment` section printed by ci.yml). -->
- **xxHash.** The library (`xxhash.c` / `xxhash.h`) is BSD-2-Clause. The `xxhsum` command-line tool
  (GPL-2.0) is not built or shipped.
- **Gloop** contains its own implementations of CityHash / FarmHash-style / Murmur hashes under
  `gloop/util/hash/`. At the pinned commit those files carry Google LLC Apache-2.0 headers and Gloop has
  no vendored `third_party/` directory, so they are covered by Gloop's Apache-2.0 license. The separate
  [google/farmhash](https://github.com/google/farmhash) repository (MIT) is **not** a dependency.
- **Subako NLP** has no vendored third-party code at the pinned commit; it depends on the same Bazel
  modules listed above (abseil, gloop, protobuf, flatbuffers, xxhash, icu, libunibreak, marisa-trie, re2).

## 3. Additional link inputs and build dependencies

The Linux x86_64 ABI 1.9 link action on 2026-12-25 included zlib objects,
Google RPC status protobuf code and TCMalloc extension and hook objects.
The link action did not include the TCMalloc allocator implementation.
The ELF dynamic dependency list alone cannot identify static link inputs.
See [the dependency audit](docs/audit/dependency-audit.md). The following
license files come from the resolved Bazel repositories.

| Component | Link input or dependency | License |
|---|---|---|
| TCMalloc (`google/tcmalloc`, override commit `5cdc16a61ceb97d4e06a4fa6f8957f8aca353684`) | `malloc_extension`, hook helpers | [Apache-2.0](licenses/tcmalloc-LICENSE) |
| Bazel rules_cc 0.2.31 (Copyright 2018 The Bazel Authors) | `cc/runfiles/runfiles.cc` | [Apache-2.0](licenses/rules_cc-LICENSE) |
| zlib 1.3.2 | `@zlib//:z` | [Zlib](licenses/zlib-LICENSE) |
| googleapis 0.0.0-20260716-3e4ab771 | `google/rpc/status.proto` | [Apache-2.0](licenses/googleapis-LICENSE) |
| BoringSSL, gRPC | Gloop dependencies outside the inspected link action | Apache-2.0 & others / Apache-2.0 |
| googletest, Google Benchmark, protobuf-matchers, fuzztest | test / benchmark only (dev dependencies) | BSD-3-Clause / Apache-2.0 / Apache-2.0 / Apache-2.0 |
| emsdk | WebAssembly toolchain for the upstream web demo only | MIT / NCSA (Emscripten) |
| Bazel rules (`platforms`, `bazel_skylib`, `rules_cc`, `rules_license`, `rules_shell`, `rules_proto`, `rules_python`, ...) | build rules only | Apache-2.0 |

Python runtime dependencies: none (`dependencies = []` in `pyproject.toml`).

## 4. License files shipped in the wheel

Since pymecari 0.2.0, every wheel and the sdist carry the license texts:

1. `licenses/` in the repository holds the full license text of every component in section 2, plus
   `licenses/mecari-LICENSE` for upstream Mecari: one file per component, named
   `licenses/<component>-<license file name>` (e.g. `licenses/abseil-cpp-LICENSE`,
   `licenses/icu-LICENSE`, `licenses/marisa-trie-COPYING.md`, `licenses/xz-COPYING`,
   `licenses/libunibreak-LICENCE`).
2. The texts were copied on 2026-12-17 from the Bazel external repositories of a build, i.e. from the
   **exact pinned versions** in `MODULE.bazel`.
3. `license-files` in `pyproject.toml` (PEP 639) lists `LICENSE`, `THIRD_PARTY_NOTICES.md` and
   `licenses/*`, so they land in `*.dist-info/licenses/` of every wheel; `MANIFEST.in` adds them to
   the sdist. `scripts/ci/check_wheel.py` fails the wheel build if any of them is missing.
4. Not shipped: the GCC runtime (Linux wheels) is used under the GCC Runtime Library Exception, which
   asks for no notice in the binary; the C++ runtime of macOS (system libc++) and Windows (MSVC
   runtime) is not one of the components above. 🚧 Whether libc++ is statically linked anywhere is
   still being verified (see section 2).
5. Any change to `MODULE.bazel` pins, to `patches/`, or to the submodule commit must update this file
   and `licenses/` in the same change. Release checklist: [docs/RELEASING.md](docs/RELEASING.md).
