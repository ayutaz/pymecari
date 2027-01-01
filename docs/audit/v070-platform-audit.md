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

## Local distribution checkpoint (2027-01-01)

The current checkout at source SHA
`a9041bd58f32a81d1155da69a82d77266d07f1f1` was built with `uv build --sdist`
into a temporary, ignored audit directory. The resulting archive was
`pymecari-0.5.1.dev103+ga9041bd58.d20270101.tar.gz` (SHA-256
`25950083bd7838dbb38774ed2fd0bfee89610d78b582ecdb35668de23189f54a`). This
is a source-checkout artifact, not a v0.7.0 release artifact: the branch has
not yet supplied the final release tag/version.

The archive inventory passed `scripts/audit_artifacts.py` with no forbidden
members or warnings. It contained 1,333 members and 17 bundled license files;
no model files (`*.bin`, `*.bin.xz`) and no native binaries (`*.so`, `*.dylib`,
`*.dll`, `*.pyd`) were present. `scripts/ci/source_inputs.py` also matched the
catalog: Mecari `4c44452e`, 606 vendored upstream files, all 12 patches, and
the catalog's upstream/patch tree digests. Each of the 17 license files matched
the corresponding checkout bytes and catalog digest.

The complete six-wheel `scripts/ci/check_dist.py` gate was not run because no
Actions wheel set was available in this checkout. The existing files under
`.cache/site/audit/` are older development evidence and are not reused as
v0.7.0 artifacts.

## Dependency and advisory scan checkpoint

`uv lock --check` passed. `uv export --all-extras --all-groups --no-emit-project`
resolved the current 16-package lock; `pip-audit` was run through `uvx` on
the exported requirements for the current CPython 3.14 environment and on a
CPython 3.13 environment so the `zstandard` marker was included. Both reports
returned **no known vulnerabilities** (`13` and `14` scanned packages,
respectively). The local raw reports are retained under the ignored
`.cache/audit-dist-v070/` directory.

The release build requirements (`setuptools>=84.1.0` and `wheel>=0.46.2`) are
isolated build dependencies and are not in `uv.lock`; their exact versions
must be captured and rescanned by the release workflow. The Python scan does
not establish safety for the statically linked native graph, patched sources,
compiler/toolchain or the user's runtime libraries.

An OSV `querybatch` against the 17 current native catalog revisions and the
15 exact Python versions from the all-extra/dev lock returned 32 responses
with no findings. Commit-based OSV queries do not cover local patches or
registry archive contents, so this remains a supporting check rather than a
complete native SBOM vulnerability audit.

## Actions evidence checkpoint (run 53113539457)

The six `native-inputs-*` reports and six wheel archives from Actions run
`53113539457` (source SHA
`a6e6bd1967d883eb4b495ecc3c11c83a765f55cb`) were downloaded into the ignored
`.cache/evidence3/` directory and reconciled locally. All six reports had the
same source SHA, the reviewed module digest (`d6e3ca...` on Unix and
`77d43e...` on Windows), and the same lock digest
`428487a08ca160b8838ed76fe154459142619b9339d6c7c25169033e6782abb3`.
Each report's wheel SHA and native-library SHA matched the downloaded wheel;
the repository set was 17 components on Unix/macOS and the expected 16 on
Windows (zlib omitted). Registry archive counts were 11 on Unix/macOS and 10
on Windows, and every report had non-empty link-map evidence and dynamic
imports.

The catalog lock was corrected from the stale
`38c3ec985ba2...` value to the lock digest recorded consistently by all six
reports. With that correction, `scripts/ci/release_evidence.py` reconciled all
six wheels plus a locally built sdist at the same source SHA, produced seven
per-archive SPDX documents and the aggregate SPDX, verified registry/archive
checksums and notices, and completed 22 OSV queries with no findings. The
aggregate explicitly remains `native_graph_resolved: false`; link-map
observations do not prove complete attribution of inline/header/toolchain or
runtime code.

`scripts/ci/check_dist.py` also passed the six wheel + sdist set at version
`0.5.1.dev104`. The local sdist had to use the same
`SETUPTOOLS_SCM_OVERRIDES_FOR_PYMECARI='{ local_scheme = "no-local-version" }'`
setting as `release.yml`; without that release setting, a dirty checkout
produced a local-version suffix and the version-consistency gate correctly
failed.

## C03 training platforms

The source and wheel support matrix is independent from the training kit. The
kit uses the Mecari trainer and its native dependencies, so a successful
inference wheel on Windows or macOS does not establish training support there.
The candidate keeps the tested Linux x86_64 and Linux aarch64 paths and marks
Windows/macOS training as unsupported until a separate toolchain, archive,
license inventory and real training run exist.
