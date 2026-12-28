# Clean sdist verification (0.5.0rc1)

This report records a local Linux verification of the release-candidate sdist
and is not a publication approval. The source snapshot is commit
`863d9858c3ccffdc6c0693d677fea6669ae0e049`; no tag, upload, or GitHub release
was created.

## Source and build

- Input: `pymecari-0.5.0rc1.tar.gz` from the versioned local RC artifact set.
- The archive was extracted into a fresh directory outside the repository
  checkout used for the report. `third_party/mecari` and
  `native/UPSTREAM_COMMIT` were present in the sdist.
- Build: `CC=/usr/bin/clang-18 CXX=/usr/bin/clang++-18`, Bazelisk, C++20,
  `--jobs=3`, `PYMECARI_NATIVE_VERSION=0.5.0rc1`, and
  `SETUPTOOLS_SCM_PRETEND_VERSION_FOR_PYMECARI=0.5.0rc1`.
- `python scripts/build_native.py --with-cli --bazel-arg=--jobs=3` passed.
- Native tests passed: 2 targets, 54 passed, 3 skipped by the upstream test
  suite. `capi_test` took 553.2 seconds and `tenji_test` took 1.9 seconds.
- The wheel and sdist were built from this clean sdist extraction into a
  separate output directory. No generated native library was added to the
  source archive.

## Artifacts

| file | size | SHA-256 |
|---|---:|---|
| `pymecari-0.5.0rc1-py3-none-linux_x86_64.whl` | 2,652,305 | `88b10b3ab210452a7255b390c481497a39ff49552ed0ff21b3f0f8a15c33f0fd` |
| `pymecari-0.5.0rc1.tar.gz` | 2,172,109 | `c73e49321ed27fd622f9a6c70092ced60f14b04286582ba2f6cfbda3f71fc60b` |

`scripts/audit_artifacts.py` reported zero forbidden members and zero warnings
for both files. The wheel contains the expected Linux native library and the
Tenji license plus `THIRD_PARTY_NOTICES.md`; neither archive contains released
model binaries. The archive audit is an inventory/policy check, not a complete
native dependency SBOM.

## Installed wheel smoke

The wheel was installed with `--no-deps` into an external Python 3.12.16
virtual environment. The smoke ran with `PYTHONPATH`, `PYMECARI_NATIVE_LIB`,
`RUNFILES_DIR`, and `ICU_DATA` unset, `PYMECARI_OFFLINE=1`, and a separately
populated model cache. `scripts/ci/smoke_installed.py --require-site-packages
--phase offline` passed. It exercised all five analyzers, the foreign-to-kana
and pron-alignment auxiliary models, batch processing, and the Tenji forward
and reverse paths. The loaded native build reported version `0.5.0rc1`, ABI 1,
upstream commit `e6e47b6bf48fe26dff37d8eb224374674626a676`, and embedded ICU.

The installed library resolved only system `libm`, `libstdc++`, `libgcc_s`,
`libc`, and the dynamic loader under Ubuntu GLIBC 2.39. `readelf` showed no
RPATH or RUNPATH. The exported C ABI symbols included the engine, diagnostics,
foreign-to-kana, Tenji conversion, build-info, and `mecari_free` entry points.

## Reproducibility boundary

The clean sdist build reproduced the expected version, package layout, native
ABI, model behavior, and license contents. The resulting archive hashes are
recorded above for this build. Byte-for-byte identity with a separately built
wheel/sdist was not asserted because archive timestamps and build-environment
metadata are not normalized by the current packaging workflow.

## Remaining limitation

This is a local Linux x86_64 snapshot verification only. It does not establish
the Windows/macOS/ARM wheel matrix, PyPI availability, or complete Bazel
transitive SBOM coverage. Those remain release-gate evidence from their own
jobs.

The two local `whl` archives have identical SHA-256 digests for all 45 extracted files. Container hashes differ.

The two `tar.gz` archives differ in the following extracted files: `pymecari-0.5.0rc1/src/pymecari.egg-info/SOURCES.txt`.

## Recheck at e2833a877de6548e5c20e5b0d713701b916872af

On WSL2 Linux x86_64, Ryzen 9 5900X, CPython 3.12.16, Bazel 9.4.0 and
Clang 18, a fresh checkout and independent sdist extraction both used
`PYMECARI_NATIVE_VERSION=0.5.0rc1`,
`SETUPTOOLS_SCM_PRETEND_VERSION_FOR_PYMECARI=0.5.0rc1` and
`python scripts/build_native.py --extra-config=pymecari_static_cxx --bazel-arg=--jobs=3`.
The local wheel tag is `py3-none-linux_x86_64`. No manylinux repair or
other platform verification is implied.

| Artifact | Bytes | SHA-256 |
| --- | ---: | --- |
| sdist | 2249027 | `76d2c731f27bd987ccc261a8e4fd0fb4f6e566d0eaabf3ac66880ce5796e5871` |
| wheel from checkout | 2916111 | `92a830fa7d32537359479e503459ff6faef6a83eddb92220c2f829911f75a2a1` |
| wheel from sdist | 2916111 | `58ca0a2d7b56ded91bc74a4a379245f9b556a58d48aeb25c3dbf9bfe9c436173` |

All 46 unpacked members matched. After clearing only DOS timestamp bytes
in ZIP local and central headers, both hashes were
`1ea9736bc4b243d40fb0740981ade6c9d79a45ded50d2b98586cb12b5c9e621d`.
The shared library hash was
`ea29f3de749d6df4969f54c3ce4c1de38cf955d3bdc5ff33a45d5acd3b246f93`.
ELF dependencies were libm, libc and the x86-64 dynamic loader. No
RUNPATH/RPATH, dynamic libgcc_s or dynamic libstdc++ was present.

Both wheels passed `python -I scripts/ci/smoke_installed.py --require-site-packages --phase offline`
from outside the source tree with freshly created environments. The first
also passed `scripts/ci/check_installed_preprocess.py` from a directory with
Japanese characters and spaces. Its 80-row forward output hash matched the
[Windows check](p0-verification.json), with 80 model-free reverse records
and exactly 16 requested retries.

## ABI 1.9 local check before the additional license files

The Linux x86_64 checkout at `47a7ce14546b01ea49e1afe0e67c74d863797c57`
built with Clang 18, static C++ runtime and CPython 3.12.16. The source
archive was unpacked outside Git and rebuilt. All 46 decompressed wheel
members matched. Both installed wheels passed the offline smoke test.
The checkout wheel also passed the staged preprocessing smoke test and
converted `surface:東京` with an EOS field to mcorpus outside the repository.

| Artifact | SHA-256 |
|---|---|
| Linux wheel | `e6aff848811430f50d62c1a4bf56a20172f5bc5b02c1a9b957f885d942a46bff` |
| sdist | `072513f035e317c2ee1267b3304eab18fa3ccee55211dce067e825ad5f153e60` |
| Rebuilt wheel | `b13e2d4e18ef550706c25dd2d0fa1ce6c6907023dfde31aae65b027c72192530` |
| Native library in both wheels | `16b4c0eabe5c74c77f39f3c58c7848f2397028d73991f0186ec22c4ef0bdb31f` |

The subsequent [license review](dependency-audit.md) requires a new build.
These local artifacts are unsuitable for distribution.

## Windows checkout to Linux rebuild

With the packaging fix based on `e7354d1`, a Windows x86-64 checkout had
LF in the index and CRLF on disk for the submodule's `MODULE.bazel`.
The sdist hook copies the selected files from the pinned Git archive into the
release tree, detaching hard links first. It leaves the checkout unchanged.
An unpacked source distribution requires no submodule checkout.

A local `uv build --sdist` used a version override of `0.5.0rc2` for testing.
The archive passed the policy check. In a fresh WSL2 Linux x86-64 directory,
all ten patches applied, Bazel 9.4.0 with Clang 18 and the local disk cache
built the library, and the wheel passed `check_wheel.py --forbid-vendored-libs`.
An isolated CPython 3.12 environment passed the offline installed smoke test
with the populated model cache and the site-packages requirement enabled.
This cross-check covers the line-ending regression.
<!-- TODO(verify): repeat from the final release sdist, including ICU isolation. -->

## Development rebuild at `129ff52`

A clean Windows checkout on x86-64 produced the
[0.4.1.dev49 source archive](distribution-129ff52.json) with
`uv build --sdist` and the no-local-version setting. The archive
contained 989 regular files in 1,075 entries, including all ten
patches. The extraction check rejected links, absolute paths and
parent traversal. The build used the extracted tree without Git,
Bazel 9.4.0 with the disk cache and Clang 18.1.3 on WSL2 Linux x86-64,
Ryzen 9 5900X. The wheel passed the vendored-library check. The
installed offline smoke passed on CPython 3.12.16 with the model cache
populated, runfile overrides unset and `ICU_DATA` pointing to a missing
directory.

The local Linux and CI manylinux x86-64 wheels had the same 50 file
paths. Of these, 46 matched byte for byte. The generated version module
lacked the Git commit ID in the archive build. WHEEL had a Linux tag
instead of the repaired manylinux tags. The native libraries and RECORD
also differed. The configured repository counts and module and lockfile
digests matched, while the link action keys differed. This comparison
establishes rebuildability only. The two build environments differ.
<!-- TODO(verify): compare release artifacts built in matching environments. -->
