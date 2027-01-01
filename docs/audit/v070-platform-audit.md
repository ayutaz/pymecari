# v0.7.0 platform, dependency and distribution audit

This is a candidate audit. It does not make a release or support claim for
v0.7.0 until the release workflow has produced and checked artifacts from the
same source revision.

## B19 and C03 platform scope

The workflow configuration in `.github/workflows/build-wheels.yml` and
`.github/workflows/wheel-platform.yml` retains six inference targets.

| Target family | Wheel | Install interpreters | Candidate status |
|---|---|---|---|
| Linux | x86_64, aarch64 | CPython 3.11--3.15, 3.13t--3.15t | configured, release verification pending |
| macOS | arm64, x86_64 | CPython 3.11--3.15, 3.13t--3.15t | configured, release verification pending |
| Windows | x64, arm64 | CPython 3.11--3.15, 3.13t--3.15t | configured, release verification pending |
| Linux x86_64 prerelease | informational only | CPython 3.16, 3.16t | not a support promise |

The optional Arrow/Parquet checks stay separate from the base package. A
platform without a compatible Arrow wheel must still install and run the base
package. The training distribution remains Linux-specific. The current
training-kit workflow produces separate x86_64 and aarch64 archives and does
not claim Windows or macOS training support.

## B20 dependency and SBOM boundary

The candidate `scripts/ci/native_catalog.json` records 17 native components.
The Mecari, Gloop and Subako revisions are aligned with the candidate source
tree, and every component has a license identifier and a 64-character notice
digest. `tests/unit/test_native_inputs.py::test_native_catalog_records_current_upstream_and_license_metadata`
checks the upstream pin, the two dependency overrides and the catalog shape.

The release evidence path uses the catalog to bind the Bazel module lock,
registry source hashes, configured link inputs, packaged native library,
bundled notices and per-artifact SPDX documents. `scripts/generate_sbom.py`
keeps the `complete` flag false when any archive or native graph evidence is
missing. This is intentional. A complete SBOM can only be generated after the
six wheels and sdist have been built from one source SHA.

The candidate has not yet been through that artifact-level release audit.
Static catalog validation and unit tests do not substitute for the final
wheel, sdist, registry-cache and OSV checks.

## C03 training platforms

The source and wheel support matrix is independent from the training kit. The
kit uses the Mecari trainer and its native dependencies, so a successful
inference wheel on Windows or macOS does not establish training support there.
The candidate keeps the tested Linux x86_64 and Linux aarch64 paths and marks
Windows/macOS training as unsupported until a separate toolchain, archive,
license inventory and real training run exist.
