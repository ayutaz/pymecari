# Releasing

For maintainers: how pymecari is versioned and published to TestPyPI and PyPI by
`.github/workflows/release.yml`, using [Trusted Publishing](https://docs.pypi.org/trusted-publishers/)
(OIDC, no API tokens).

## 0.7 candidate checks

Use the [candidate ledger](design/v0.7.0-plan.md), [migration guide](MIGRATING_0_7.md)
and [release notes](release-notes/v0.7.0.md). The [0.6 record](audit/v060.md)
is a historical baseline. Branch wheel versions are derived from the reachable
tags. Record the exact SHA even if that version predates a published release.

```bash
gh workflow run ci.yml --ref "$BRANCH" -f native-review=true
gh workflow run build-wheels.yml --ref "$BRANCH"
gh workflow run compatibility.yml --ref "$BRANCH" -f tenji-reference=true
```

The `6b0a334` wheel checks predate patch 0018. Its
[local comparison](benchmarks/v0.7.0-perf.md#native-feature-reuse) covers Linux x86_64.
For a candidate that includes 0018, repeat the [independent CLI comparison](BUILDING.md#independent-cli-comparison)
and verify the native sanitizer runs, six wheels, Windows runtime and both
Linux training kits on that candidate. Keep performance claims tied to the
build and workload actually measured.

For the optional CPU training exercise add `-f training-exercise=true`.
For compiler trials add `-f a16-compile-variant=all` to the CI dispatch.
Keep experimental binaries out of release artifacts. Compare ordinary
analysis with N-best rank one, then review candidate ordering, resource
limits and the independent [scoring report](benchmarks/v0.7.0-candidates.md).
Changes to notices also change the training archives. Verify both digests
again when modifying licenses or build inputs.

On the exact candidate SHA, run the compatibility workflow with
`tenji-reference=true` and inspect its comparison artifact and upstream test.
This dispatch runs only the reference job. Check the ordinary Linux comparisons
separately on the same SHA. If the path filter skipped them, dispatch the
compatibility workflow without the reference option. Additional sanitizer or
training-platform dispatches likewise run only the requested jobs.

For a package release, inspect the wheel jobs within CI on the PR and the
standalone Build wheels run on main. A tag starts only the Release workflow,
which calls the same builder once with read-only caches.
Inspect all six wheel builds and the eight
install-test interpreters per platform. Read both groups in the macOS arm64 build log
and all four installation jobs per other wheel in `wheel-platform.yml`. Count each version once and exclude the informational
3.16 job. Check online retrieval, offline reuse,
missing-model handling and the GIL state on free-threaded interpreters.
Record the run IDs, event, head SHA and temporary merge tree in the
[0.7 audit](audit/v070.md). A new head needs its own checks.

Keep the [training kit](TRAINING.md) separate from the six wheels and sdist.
The Linux CI job stages the two executables, ICU data and notices as
`training-kit-linux-x86_64` and `training-kit-linux-aarch64`. A matrix job verifies the archive and runs
`scripts/ci/check_training.py` offline. Check the exact commit, the resolved
link dependencies and notices, then repeat the x86_64 check with that archive and wheel on WSL2.
Run `python scripts/ci/check_training.py /path/to/pymecari-training` from
the matching checkout with the installed wheel, a populated model cache and
no `PYTHONPATH` or `PYMECARI_NATIVE_LIB` overrides. This checks the frozen
model pair and the full reference report. Repeat with the tag-built wheel.
Record both digests. Before tagging, confirm that the successful main push
CI run at that SHA still has both training archives, `training-audit` and
`training-audit-aarch64`. If expired, rerun that main push CI and repeat the checks.
The kit job compares notices, inspects ELF imports and version requirements,
and verifies the installed tools, ICU and the frozen training result.

For each architecture, compare the size and SHA-256 of the CI archive with `TRAINING_KIT_SIZE` and
`TRAINING_KIT_SHA256` in `src/pymecari/training_kit.py`. Verify both the first
installation and cache reuse offline. Investigate any mismatch before changing
a pin. Check `scripts/ci/check_training_variants.py` for all model families.
The optional `training-platforms` builds do not add release targets.

On non-tag runs the first rerun of Apple Silicon unit, wheel and benchmark
jobs uses `macos-26`. The original run and later attempts use `macos-15`.
Retry failed jobs if a runner could not be acquired. Record the actual
image in the job log. Investigate build or test failures before retrying.
Keep both architectures and all Python checks.

Compare `quality.json` in `quality` and `quality-aarch64`. Review the domain
scores, setting trials and model variants separately. Check `profile-timing.json`
for the measurement environment. Validation with `train --check` covers inputs
only. Check `regression.losses` on both architectures and inspect any changed
TSV lines. The committed `benchmarks/data/domain_baseline.json` stores correct (1),
incorrect (0) and unscored (-) entries from line 2 in order. Update it only after
reviewing both reports for the same commit. Use `scripts.ci.domain_quality.snapshot`
on each report's `domains`, require equality and include `sha` for provenance.
Keep the evaluation set separate from tuning. Keep the WSL2 training result separate from installation and cache reuse.

When preparing Linux audit inputs on Windows, use
`git -c core.autocrlf=false archive` for both the selected repository commit and
its pinned submodule commit. Compare the extracted source bytes before building
the sdist. Investigate differences before accepting any new digest.

For a tag push, Release retrieves both kits from that successful main run,
compares their audits, and repeats offline training with the tag-built wheel.
The draft gets both kits and their separate checksums alongside the seven Python
archives and `SHA256SUMS.txt`. Release downloads and compares all twelve files
before requesting PyPI approval. Review the draft, the audit artifact and
the [0.7.0 notes](release-notes/v0.7.0.md) before approval. Re-running
the upload preserves any manual edits to the draft text. Keep the release
date pending until the publication date is known and record the actual date
in the changelog and publication record. Never use the candidate build date.

Before opening the release PR, review the [quality decision](audit/v070.md)
against the [release criteria](design/v0.7.0-plan.md). Freeze the configuration,
model digest and independent test set before running the comparison. Reject
a candidate that misses a required reading or changes a protected control.
Use a fresh holdout for further tuning. Keep the tag and PyPI approval pending
until the quality, installation and final main checks all pass.

### Publishing the benchmark comparison

Prepare the bilingual comparison for the 0.7.0 release in a separate Pages
change. Keep it off the live site until the package is published. The strict build still runs on
the release PR and on `main`. While the first version in `CHANGELOG.md` is
pending, both automatic and manual runs leave the published site unchanged.

After confirming the distribution on PyPI, include the dated changelog entry
(`## [X.Y.Z] - YYYY-MM-DD`), updated preview labels, data and both pages in the
publication record PR. With `PYMECARI_PAGES=true`, the workflow on `main`
checks that the recorded version has a non-yanked wheel and sdist on PyPI
before uploading or deploying. If the check fails, verify the record and
PyPI status before retrying the docs workflow. Check the live pages afterward.

1. Record the release wheel SHA-256, source commit, model and dictionary
   versions, input hashes and scoring script. Use the same machine, Python
   version and CPU budget for the 0.6.0 reference, release wheel and peers.
   Recheck the digest against the published wheel before posting results.
2. Compare pymecari, chibi-yomi, Haqumei, pyopenjtalk, pyopenjtalk-plus and
   Yomogi where outputs are comparable. Mark unavailable outputs explicitly.
   Report sentence pronunciation with strict and relaxed spelling, target
   word readings and pitch accent separately. Give counts and denominators.
3. Time warm single calls returning kana in sentences per second. Report
   startup, memory, accent extraction and parallel batches separately.
   Include the number of repeats, median, environment and raw aggregates.
4. Explain which library worked best for each task and where pymecari
   fell behind. Link the English and Japanese benchmark pages from the
   release notes after checking both live pages and their data links.

Earlier [local measurements](benchmarks/v0.7.0-perf.md#native-feature-reuse)
describe the effect of a single patch. Keep them separate from release comparisons.
<!-- TODO(verify): Check the release wheel digest and both live comparison pages. -->

## 0.6.0 publication record

[PyPI 0.6.0](https://pypi.org/project/pymecari/0.6.0/) and the
[GitHub Release](https://github.com/ayutaz/pymecari/releases/tag/v0.6.0)
were published on 2027-01-01. The annotated tag points to the merge of
[PR #117](https://github.com/ayutaz/pymecari/pull/117) at
`9151e785835917625d07e78793386ed6cff4a664`.
See the [changes since 0.5.1](https://github.com/ayutaz/pymecari/compare/v0.5.1...v0.6.0),
[platform results](PLATFORMS.md#v060-release-evidence) and [audit](audit/v060.md).

The [Release workflow](https://github.com/ayutaz/pymecari/actions/runs/53086910439)
verified the two kits from [main CI](https://github.com/ayutaz/pymecari/actions/runs/53081711086)
with the tagged wheels. Offline training on Linux x86_64, Linux aarch64 and
WSL2 x86_64 reproduced the fixed candidate and evaluation.
We downloaded the seven PyPI files and all twelve public GitHub assets.
The six wheels and sdist matched PyPI, the workflow files and
[SHA256SUMS.txt](https://github.com/ayutaz/pymecari/releases/download/v0.6.0/SHA256SUMS.txt).
The two kits matched their separate checksums.

A fresh Windows 11 x64 environment (Ryzen 9 5900X, CPython 3.12.13)
installed `pymecari==0.6.0` from PyPI and passed online, offline and empty-cache checks.
In a separate environment, all 17 notebook code cells ran locally with the PyPI pin.
Gradio 6.34.0 passed the local queue and input checks for all four demo models.
<!-- TODO(verify): Run the 0.6.0 examples on hosted Colab and Spaces. -->

## 0.5.1 publication record

[PyPI](https://pypi.org/project/pymecari/0.5.1/) and the
[GitHub Release](https://github.com/ayutaz/pymecari/releases/tag/v0.5.1)
went live on 2026-12-29. The annotated tag points to
`1d6aba14b0e800b41540cf39a4d3fad8f0c82ae1`. We downloaded all six wheels
and the source archive from PyPI and matched their SHA-256 hashes against
the [Release workflow](https://github.com/ayutaz/pymecari/actions/runs/52457614139)
artifacts, GitHub assets and
[SHA256SUMS.txt](https://github.com/ayutaz/pymecari/releases/download/v0.5.1/SHA256SUMS.txt).
See [platform checks](PLATFORMS.md#v051-release-evidence) for the installation matrix.

A clean Windows 11 x64 environment (Ryzen 9 5900X, CPython 3.12.13)
passed online model retrieval, offline reuse and the empty-cache error
check with the PyPI wheel. We also checked the reading of 東京 and kana
to braille conversion. A second environment on the same machine passed
33 Tenji tests and the updated examples pinned to 0.5.1. All 16 notebook
code cells ran locally, including the package install and Tenji conversions.
The local Gradio queue passed checks with all four demo models.
<!-- TODO(verify): Run the pinned examples on hosted Colab and Spaces. -->

## 0.5.0 publication record

[PyPI](https://pypi.org/project/pymecari/0.5.0/) and the
[GitHub Release](https://github.com/ayutaz/pymecari/releases/tag/v0.5.0) went live
on 2026-12-29 JST (2026-12-28 UTC). The annotated tag points to
`ca3a925328664001b4d806c8dd187228ac892ca5`. The
[Release workflow](https://github.com/ayutaz/pymecari/actions/runs/52296159070)
completed successfully. We downloaded all six wheels and the source archive
from PyPI and matched their SHA-256 hashes against the GitHub assets and
[SHA256SUMS.txt](https://github.com/ayutaz/pymecari/releases/download/v0.5.0/SHA256SUMS.txt).

A clean Windows 11 x64 installation (Ryzen 9 5900X, CPython 3.12.13)
passed online model retrieval, offline reuse and the empty-cache error
check. A second environment with the installed 0.5.0 package passed 35
Tenji conversion, analyzer and retry tests. The three-row JSONL to
Parquet conversion and reverse conversion matched the Python API.
The [platform record](PLATFORMS.md) lists the release jobs and limits.

The 16 notebook code cells and local Gradio queue checks passed with
`scripts/verify_examples.py --notebook --notebook-installed --spaces`.
The installed-package mode replaces the install cell in the execution
copy. The example sources at the 0.5.0 tag pinned 0.4.0.

The seven archive SPDX documents and the aggregate passed format
validation. The 20 scoped OSV lookups returned no matches. Static code
attribution and toolchain coverage remain partial. See the
[development audit](audit/remaining-scope.md) for outstanding work,
including the earlier Windows and macOS incidents.

## Previous releases

v0.1.0 was published with this workflow on 2026-12-16
([Release run 49806552062](https://github.com/ayutaz/pymecari/actions/runs/49806552062)): build and
verify, draft GitHub Release and the PyPI upload ✅. The TestPyPI path (manual run with
`publish-testpypi`) has not been run yet 🚧. The tag `v0.1.1` (documentation changes only) did
not publish anything: its Release run failed because a wheel job was cancelled by hand. v0.2.0 was
published on 2026-12-17
([Release run 50125198379](https://github.com/ayutaz/pymecari/actions/runs/50125198379)) after the
`pypi` environment was approved. v0.2.1 (upstream `00416d6`, models `models-20261217`) was
published on 2026-12-18
([Release run 50210168139](https://github.com/ayutaz/pymecari/actions/runs/50210168139)) the same way.

v0.3.0 (upstream `00416d6`, models `models-20261217`, C ABI 1 minor 4) was published to
[PyPI](https://pypi.org/project/pymecari/0.3.0/) on 2026-12-20 after approval of the `pypi`
environment ([Release run 50479545710](https://github.com/ayutaz/pymecari/actions/runs/50479545710)).
The [GitHub Release](https://github.com/ayutaz/pymecari/releases/tag/v0.3.0) was published on
2026-12-21 (JST). All six wheels and the sdist match both PyPI's SHA256 values and the release's
`SHA256SUMS.txt` ✅. On 2026-12-21 (JST), a fresh Windows x64 / CPython 3.12.13 environment
installed `pymecari==0.3.0` from PyPI; `scripts/ci/smoke_installed.py --require-site-packages`
passed in both online (empty model cache initially) and offline phases, and
`pymecari.reading("東京")` returned `とうきょう` ✅. The Colab quickstart remains unverified
🚧. <!-- TODO(verify): run examples/colab/pymecari_quickstart.ipynb on Colab with 0.3.0 from PyPI. -->

**2026-12-24 release record:** v0.4.0 was published to
[PyPI](https://pypi.org/project/pymecari/0.4.0/) and as a public
[GitHub Release](https://github.com/ayutaz/pymecari/releases/tag/v0.4.0).
The release source is `96d81b5d3769f8b4b081f01579017b19441270f9`, and
[release run 51548630087](https://github.com/ayutaz/pymecari/actions/runs/51548630087)
completed successfully. The seven distributions (six wheels and one sdist) match
the GitHub assets, PyPI SHA256 digests and `SHA256SUMS.txt`. A clean Windows
CPython 3.14.7 installation from PyPI passed both online and
`PYMECARI_OFFLINE=1` smoke tests. The expanded notebook's 15 code cells passed
locally; hosted Colab verification remains separate.

See the [integration and migration record](design/v0.4.0-status.md#integration-history)
and [measurements](benchmarks/2026-12-22/README.md). The separate [main Benchmark run 51545264075](https://github.com/ayutaz/pymecari/actions/runs/51545264075)
could not acquire a macOS ARM64 hosted runner; its retry is a benchmark concern,
not a failure of the published release build.

## Versioning

- [Semantic Versioning](https://semver.org/). Before 1.0.0, minor versions may contain
  breaking API changes; they are listed in [CHANGELOG.md](../CHANGELOG.md).
- Git tags are `vX.Y.Z` (e.g. `v0.1.0`); pre-releases use PEP 440 suffixes (`v0.1.0rc1`,
  `v0.1.0b1`).
- The version comes from the git tag through setuptools-scm (`dynamic = ["version"]` in
  `pyproject.toml`; tag `v0.1.0` → `0.1.0`). There is nothing to bump by hand.
- It is independent of the C ABI version (`MECARI_CAPI_ABI_VERSION`), the upstream Mecari
  commit and the model release (`models-20261226` for 0.7.0). Record all three in the release notes.

## One-time setup

Nothing is stored in the repository; only these settings are needed.

1. **PyPI and TestPyPI: pending publisher.** On **both** <https://pypi.org> and
   <https://test.pypi.org> (separate accounts): **Your account** → **Publishing** →
   **Add a new pending publisher** → **GitHub**, with:

   | Field | PyPI | TestPyPI |
   |---|---|---|
   | PyPI Project Name | `pymecari` | `pymecari` |
   | Owner | `ayutaz` | `ayutaz` |
   | Repository name | `pymecari` | `pymecari` |
   | Workflow name | `release.yml` | `release.yml` |
   | Environment name | `pypi` | `testpypi` |

   The project is created by the first successful upload. A pending publisher does **not**
   reserve the name: anyone can register `pymecari` until then, which invalidates the
   pending publisher. Publish the first release soon after registering.

2. **GitHub: environments.** **Settings** → **Environments** → **New environment**. The
   names must match the ones entered on PyPI / TestPyPI.
   - `pypi`: **Required reviewers** = the maintainers (every PyPI upload then waits for
     approval); **Deployment branches and tags** → *Selected branches and tags* → tag rule `v*`.
   - `testpypi`: reviewers optional. It is used by manual runs, so if you restrict
     deployment branches, allow the branch you run them from (e.g. `main`).

The publish jobs already have `environment:`, `permissions: id-token: write` and
`pypa/gh-action-pypi-publish` (v1.14.3, pinned by SHA). No `PYPI_API_TOKEN` secret is needed.

## What `release.yml` does

| Trigger | Build + verify | GitHub Release | TestPyPI | PyPI |
|---|---|---|---|---|
| Push of a tag `v*` (any, including `v0.1.0rc1`) | yes | **draft** created / updated | no | yes, after approval in the `pypi` environment |
| Manual run (`workflow_dispatch`) on a branch, `publish-testpypi` off | yes | no | no | no |
| Manual run on a branch, `publish-testpypi` on | yes | no | yes (`skip-existing`) | no |

- **Build + verify**: every wheel is built by `build-wheels.yml`, including its install
  tests, plus the sdist. The build restores the Bazel and model caches **read-only**: a tag
  run can only read the caches of its own ref and of `main`, which only pushes to `main`
  write, so nothing from a pull request reaches a release build (set `no-cache: true` in
  `release.yml` for a build from scratch). Then
  `twine check --strict`, `scripts/ci/check_dist.py` (metadata, platform set, version vs.
  tag) and `SHA256SUMS.txt`.
- Pre-release tags are **not** routed to TestPyPI: a pushed `v0.1.0rc1` goes to PyPI (as a
  pre-release) once approved. TestPyPI uploads also require explicit authorization.
- The GitHub Release stays a draft; publish it by hand after checking it. The workflow
  refuses to modify a release that is already published.

## Release branches

GitHub requires PRs for both protected branches, including for administrators.
The `develop` ruleset allows merge commits only. The `main` ruleset allows
squash merging only and requires linear history. Keep force pushes disabled.
Check the source branch and snapshot explicitly when reviewing a PR.

1. Merge everyday work into `develop`. Pin the full SHA of the reviewed
   candidate and the current `main` base. Use a clean, disposable worktree
   with the public maintainer identity and a verified GitHub noreply address.
2. Create a short-lived `release/vX.Y.Z` from `main` in the same repository.
   For the following example set `CANDIDATE` to the reviewed full SHA and
   replace `X.Y.Z` and the summary. Run the steps in order and stop on error.

    ```bash
    git fetch origin main develop --tags &&
    BASE=$(git rev-parse origin/main) &&
    test "$(git rev-parse origin/develop)" = "${CANDIDATE:?}" &&
    git merge-base --is-ancestor "$BASE" "$CANDIDATE" &&
    git switch -c release/vX.Y.Z "$BASE" &&
    git merge --squash "$CANDIDATE" &&
    test "$(git write-tree)" = "$(git rev-parse "$CANDIDATE^{tree}")" &&
    git commit -m "release: vX.Y.Z — summary" &&
    git diff --exit-code "$CANDIDATE" HEAD
    ```

3. Check the outgoing commit, metadata and PR text before pushing the
   release branch. Open a PR to `main` titled `release: vX.Y.Z — summary`.
   Record the candidate, base and release head SHAs in the PR body.
   Never squash the long-lived `develop` branch directly. Route fixes via
   `develop` and use a fresh branch if the base or candidate changes.
4. After the squash, bring `main` back into `develop` through a **merge
   commit** PR so the published tag is reachable for setuptools-scm.
   If there is no file diff, merge `origin/main` into a fresh branch from
   `origin/develop` and include the publication record or the next reviewed
   change in that PR. Preserve any newer development work. After fetching
   both branches and tags, check `git merge-base --is-ancestor origin/main origin/develop`
   and `git merge-base --is-ancestor vX.Y.Z origin/develop`.
5. For publication records alone, promote a reviewed docs-only snapshot
   through `release/vX.Y.Z-docs` with the title `docs: record vX.Y.Z publication`.
   Check the paths, tree and applicable workflows, then sync back as above.
   Do not include unreleased changes, create another tag or republish.

## Release checklist

### Before merging the release PR

1. Confirm the scope of authorization. When publication is on hold, leave
   the `release/*` → `main` PR open with auto-merge off. Keep the date in
   [CHANGELOG.md](../CHANGELOG.md) pending and review both READMEs, the
   migration guide, output changes and the release notes.
2. Check the [ABI](ARCHITECTURE.md#3-c-abi), [overlay](../patches/README.md),
   [model manifest](audit/monitoring.md) and build inputs. For 0.7.0 the expected values are ABI
   1.12, Mecari `4c44452` with [15 patches](../patches/README.md), `models-20261226` and the separate
   Google Tenji whitespace model `models-20261227`. Verify full commits,
   artifact sizes and digests. Check [notices](../THIRD_PARTY_NOTICES.md)
   against the actual inputs and bundled licenses.
3. Record PR head, base, test merge and workflow run IDs.
   Dispatch manual candidate checks on the release branch. Verify `headSha`,
   event, `status=completed` and `conclusion=success` for CI, Docs,
   Build wheels and Compatibility. Inspect the actual jobs, including the
   two Linux install jobs, all six platforms and the separate manual
   Tenji run described above. Python 3.16 pre-release is informational.
   A partial list after a rerun or `mergeStateStatus=CLEAN` is insufficient.
   Recheck after every change to the candidate.
4. Complete the [candidate checks](#07-candidate-checks). A manual branch
   run of Release with `publish-testpypi` off tests Python distributions.
   It skips the tag-only kit, draft and upload steps.

### After authorization and before tagging

1. Confirm the same-repository `release/*` head, unchanged `main` base and
   matching candidate tree. Squash the PR with `--match-head-commit` set
   to the verified release head and `--author-email` set to the verified
   public noreply address. Use the PR title as the subject, with no commit list.
   Confirm the squash has only the recorded base as its parent and the
   exact candidate tree. Check the new main push runs, including the
   training artifacts on the squash commit.
   Repeat the matrix checks. Dispatch `compatibility.yml` on `main` with
   `tenji-reference=true` and verify the exact SHA again. Confirm that Pages still serves
   the previous release while the publication record is pending.
2. When authorized to tag, fetch `main` and compare its full commit ID
   with the verified commit. In a shell with `VERIFIED_SHA` set to that ID,
   replace `X.Y.Z` with the approved version.

   ```bash
   git fetch origin main &&
   test "$(git rev-parse origin/main)" = "${VERIFIED_SHA:?}" &&
   git tag -a vX.Y.Z "$VERIFIED_SHA" -m "pymecari X.Y.Z" &&
   git push origin refs/tags/vX.Y.Z
   ```

Never move or delete a pushed release tag. Never force-push.

### Before and after PyPI approval

1. Inspect the twelve draft assets and verify the x86_64 tag wheel with its kit on
   WSL2. Finish the [independent review](#matching-native-build-evidence-before-approval)
   of the tag artifacts. The maintainer approves the protected `pypi`
   deployment. Automation must never approve or bypass this step.
2. Verify the six wheels and sdist against PyPI SHA256 values and
   `SHA256SUMS.txt`. Install `pymecari==X.Y.Z` in a clean environment
   and run the [smoke check](#verify-a-testpypi-upload). Publish the
   reviewed draft when authorized. Download the public assets into an
   empty directory. Verify `SHA256SUMS.txt` for the seven Python archives
   and the two separate `.sha256` files for the Linux kits.
3. Record the actual publication date, comparison links and run IDs.
   Only after PyPI has the new version, update the Colab and Spaces pins.
   Run `scripts/verify_examples.py` in a dedicated environment and
   record hosted Colab and Space checks separately. Complete the
   [post-release sync](#release-branches).

### Verify a TestPyPI upload

```bash
python -m venv "$(pwd)/.venv-testpypi" && . .venv-testpypi/bin/activate
python -m pip install --no-deps --only-binary=:all: --index-url https://test.pypi.org/simple/ \
    "pymecari==${VERSION:?}"
python -c "import pymecari; print(pymecari.__version__); print(pymecari.reading('東京'))"
```

Set `VERSION` to the uploaded version and run in an empty directory. The install uses only TestPyPI. The reading call downloads a model on first use.

## Troubleshooting

- **The same version cannot be uploaded twice.** PyPI and TestPyPI never accept the same
  file name again, even after deletion. Fix the problem and release a new version (e.g.
  `0.1.1`, or `0.1.0rc2` for pre-releases).
- **A broken release** should be **yanked** on PyPI (project → Manage → Releases → Yank),
  not deleted, and followed by a fixed release.
- **OIDC / "invalid publisher" error** in a publish job: the owner, repository, workflow file
  name and environment name on PyPI / TestPyPI must match exactly.
- **The TestPyPI job is skipped**: it runs only for a manual run with `publish-testpypi` on.
- **The GitHub Release job fails with "already published"**: the release for that tag was
  published by hand; release a new version instead of re-running it.

## See also

[CHANGELOG.md](../CHANGELOG.md) · [BUILDING.md](BUILDING.md) · [ARCHITECTURE.md](ARCHITECTURE.md)


## Matching native build evidence before approval

The verify job downloads the per-wheel native reports and isolated build tool
versions alongside the sdist build record. It compares the seven archives to
the inventory and the six native libraries and notices to the wheel records.
The reviewed catalog in `scripts/ci/native_catalog.json` comes from the
[configured input inventory](audit/components-129ff52.json). Review the actual
graph and licenses before updating that catalog when a module, lockfile,
platform repository set or notice changes.

The sdist check binds the vendored files to the pinned Mecari export.
To review a pin update, export that exact commit using `git -c core.autocrlf=false archive`
in the submodule and compare regular files against the packaged
`third_party/mecari/` tree. Compute the upstream and patch digests with
`scripts.ci.source_inputs.tree_hash` over maps from POSIX paths to lowercase
SHA-256 strings. Use paths relative to the upstream root for the export and
include the `patches/` prefix for patch files. Review changes before replacing
the catalog hashes. Missing registry archive digests now fail verification.

Inspect the `archive-audit` artifact before approval. Check the seven individual
SPDX documents alongside the aggregate, including the archive-specific build
tools, system imports and the sdist's included Mecari source. Each distribution must carry the same complete notice collection as the
checkout. Check the optional Python requirements and markers in SPDX against
the selected environment. They describe allowed versions, not installed
packages. Review the native relationship comments for configured headers,
observed link inputs and notice digests. Zero mapped inputs do not exclude
inline code. The configured SPDX inventory is partial. Its OSV report contains the responses for exact upstream
Git commit pins, upstream revisions for BCR archives and the direct and transitive
isolated Python backend requirements, with a UTC query time. For each BCR
entry, compare the catalog's source metadata digest with the matching
`module@version` entry from the wheel build's Bazel lock. Check the archive
URL, upstream tag resolution and downstream patches separately. Inspect
`configured_input_summary` for the compile and archive inputs reachable
from the native link. Counts are distinct artifacts per action category,
with one overall count per artifact kind. The API does not give a database snapshot timestamp.
Check each finding for applicability. A failed request or incomplete response
fails verification. Findings require manual review. A successful workflow
alone cannot certify header-only inputs, compiler runtimes, retained static
code, patched sources, the sdist build closure or optional
runtime dependencies. Keep publication on hold until the final independent
review and complete SBOM cover these items.
<!-- TODO(verify): run on the final distribution set and reconcile all remaining components. -->
