# Distribution artifact verification

`scripts/audit_artifacts.py` inventories a wheel or source distribution without
extracting it. It records the archive SHA-256 and size, every member name and
uncompressed member total, wheel tags, and the small set of core metadata fields
needed for release review. It rejects path traversal, private-machine paths,
generated build directories, bundled model binaries, Python bytecode, and
prebuilt native libraries in an sdist. A wheel's native library is expected to
be inspected separately with `scripts/ci/check_native_deps.py`.

Run it against a local `dist/` directory after building the artifacts:

```console
python scripts/audit_artifacts.py dist --output artifact-audit.json
```

The command only reads archives. It never extracts them, so a suspicious tar
member cannot overwrite a checkout during inspection. The JSON report's
`sbom_scope` explicitly limits the result to archive contents and Python
metadata. It is not an SBOM for statically linked Mecari, Tenji, ICU, Abseil,
Gloop, Subako, or other Bazel dependencies. A release must attach an SPDX or
CycloneDX report generated from the exact build environment and the resolved
Bazel graph, together with native license provenance.

The audit is intentionally separate from `scripts/ci/check_dist.py`: that
script validates the release's expected wheel/sdist set and SHA256SUMS, while
this one checks archive contents and packaging policy. Neither script proves
that a wheel can run on every supported operating system; installed smoke tests
and the platform matrix remain required.

## Baseline evidence

On Windows, the script inspected the preserved v0.4.0 distribution directory
`.cache/release-v040-verified` on 2026-12-24. All seven archives (six wheels
and one sdist) had zero policy findings. The report is retained locally as
`.cache/v050/artifact-v040.json`; the following values are the measured archive
size and SHA-256:

| Archive | Bytes | SHA-256 |
|---|---:|---|
| `pymecari-0.4.0-py3-none-macosx_11_0_arm64.whl` | 2,276,280 | `1e5c95aa715041343da41107fc0cce66b894d105f1eae15d273fe493dbe6d755` |
| `pymecari-0.4.0-py3-none-macosx_11_0_x86_64.whl` | 2,412,647 | `49d1c0d9c990ab9ff00771ae05614af2a371b42ba0f25884beca83305830b5e8` |
| `pymecari-0.4.0-py3-none-manylinux_2_27_aarch64.manylinux_2_28_aarch64.whl` | 2,800,970 | `09529e9416e233fc45d9aa1cf1d2ff85cc9c8f0ac87c762db3c60a133111a303` |
| `pymecari-0.4.0-py3-none-manylinux_2_27_x86_64.manylinux_2_28_x86_64.whl` | 2,826,401 | `1fbe10a54ab9e888f994f802f4c050920afbc05af2ab56b98db51bde04bf5a2a` |
| `pymecari-0.4.0-py3-none-win_amd64.whl` | 2,482,520 | `dff8c8f0f8d7b933035303964f8bed6f26b6b5d93c8b124fd34f8aaeba56d8cb` |
| `pymecari-0.4.0-py3-none-win_arm64.whl` | 2,341,565 | `6cb73d52ba7304774520e4393cc0c28026c710393c1df6feb2e55c33b95d5d7d` |
| `pymecari-0.4.0.tar.gz` | 1,863,554 | `dbdd9875b33c281ffd03ffd3db29186665991662eb46ec25b5bf35885f42ddaf` |

This is packaging evidence for the released 0.4.0 files. It is not evidence
that the unreleased 0.5.0 candidate is ready to publish.

## SPDX preparation

`scripts/generate_sbom.py` can create an SPDX-2.3 JSON document from the archive
report and an explicit component manifest. It records the source SHA, artifact
checksums, declared licenses, build tools, runtime, and test commands. When the
component manifest still lists unresolved native dependencies, the SPDX
creation comment marks the document as incomplete. `--complete` is rejected
unless the manifest explicitly says that the native graph is resolved and has
no unresolved entries. This guard prevents a Python-only archive inventory
from being presented as a complete SBOM. The actual Bazel graph and final
wheel closure must be supplied after the native candidate build succeeds.

## Working wheel smoke snapshot

On 2026-12-24, a locally built working snapshot was installed into a fresh
CPython 3.12.16 venv outside the checkout on WSL Ubuntu. The wheel was
`pymecari-0.4.1.dev0+g96d81b5d3.d20261224-py3-none-linux_x86_64.whl`,
2,648,448 bytes, SHA-256
`f5d00211080d5fdd31dfbac11a69b5a6788be2524718af43d14b1e961b1d4817`.

The command ran with `PYTHONPATH`, `PYMECARI_NATIVE_LIB`, `RUNFILES_DIR`, and
`ICU_DATA` unset, `PYMECARI_OFFLINE=1`, and an isolated runtime cache. It
loaded all five Mecari models, `foreign_to_kana`, `pron_aligner`, and the
Tenji conversion path, and ended with `smoke_installed (offline): OK`.
The native build reported Mecari `e6e47b6...`, ABI 1, and embedded ICU data.
This is an installed-wheel smoke result for an unreleased development
snapshot; it is not a v0.5.0 release or a substitute for the failing native
gtest suite and final wheel matrix.

The follow-up archive audit of this same wheel found zero policy violations,
no bundled model files, and only the expected `pymecari/_lib/libmecari_capi.so`
native library. Its platform tag is `py3-none-linux_x86_64`, and the wheel
contains `THIRD_PARTY_NOTICES.md`. It does **not** contain the newly added
`licenses/tenji-LICENSE` file because the isolated working checkout used for
this build predates that license-file sync. This is a packaging blocker for a
0.5 candidate; the wheel was not rebuilt or treated as release evidence.

The license files were then synchronized into the isolated WSL checkout and a
second wheel was built into `.cache/v050/artifact-smoke-fixed`, preserving the
first wheel and its audit. The corrected wheel is the same development version,
2,652,946 bytes, SHA-256
`37727ca162b14587c0a245c87b77961d3ed32326520c6013122faeefb5dd2d7b`.
Its archive audit has zero policy findings, contains
`THIRD_PARTY_NOTICES.md` and `licenses/tenji-LICENSE`, contains no model files,
and contains only the expected `libmecari_capi.so` native binary. The isolated
offline installed smoke was rerun for all five models, foreign-to-kana,
pron-aligner, and Tenji and ended with `smoke_installed (offline): OK`.
This remains a working development snapshot, not a release candidate.

## Local candidate builds

An initial packaging run at `863d985` set only the Python package version.
The resulting Linux wheel advertised `0.5.0rc1` while the native library
reported `0.4.1.dev19+g863d985`. Discard such artifacts from release
consideration. In a clean checkout, set both variables **before compiling**
and leave them set through packaging. For example, on Linux with the
[native build prerequisites](../BUILDING.md) installed, run

```bash
export PYMECARI_NATIVE_VERSION=0.5.0rc1
export SETUPTOOLS_SCM_PRETEND_VERSION_FOR_PYMECARI=0.5.0rc1
python scripts/build_native.py --with-cli --test
uv build --wheel --sdist --out-dir dist
```

Install the wheel in a new environment outside the checkout. With a populated
model cache, set `PYMECARI_OFFLINE=1` and run `scripts/ci/smoke_installed.py
--require-site-packages --phase offline` using that environment's interpreter.
The release smoke check compares package metadata, the imported Python
version and the version embedded in the loaded library.
