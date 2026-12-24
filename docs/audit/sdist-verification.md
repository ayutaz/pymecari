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
