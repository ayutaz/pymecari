# Releasing

This document is for maintainers. It describes how pymecari is versioned and published to
TestPyPI and PyPI with [Trusted Publishing](https://docs.pypi.org/trusted-publishers/)
(OIDC, no API tokens).

Status: no release has been made yet. The release workflow (`.github/workflows/release.yml`)
is still being written, so the trigger and job details below are 🚧 being verified.
<!-- TODO(verify): align this document with the actual .github/workflows/release.yml (triggers, job names, environments) -->

## Versioning

- [Semantic Versioning](https://semver.org/). Before 1.0.0, minor versions may contain
  breaking API changes; they are listed in [CHANGELOG.md](../CHANGELOG.md).
- Git tags are `vX.Y.Z` (e.g. `v0.1.0`). Pre-releases use PEP 440 suffixes:
  `v0.1.0rc1`, `v0.1.0b1`.
- The pymecari version is independent of the C ABI version (`MECARI_CAPI_ABI_VERSION`), the
  upstream Mecari commit and the model release (`models-20261212`). All three are recorded in
  the release notes.
- Source of the package version (static in `pyproject.toml` vs. derived from the git tag with
  setuptools-scm): 🚧 being verified.
  <!-- TODO(verify): version source (static vs setuptools-scm) once pyproject.toml exists -->

## One-time setup

### 1. PyPI and TestPyPI: register a pending publisher

Do this on **both** <https://pypi.org> and <https://test.pypi.org> (separate accounts).
Because the project does not exist yet, use a *pending* publisher:

1. Log in → **Your account** → **Publishing** → **Add a new pending publisher** → **GitHub**.
2. Fill in:

   | Field | PyPI | TestPyPI |
   |---|---|---|
   | PyPI Project Name | `pymecari` | `pymecari` |
   | Owner | `ayutaz` | `ayutaz` |
   | Repository name | `pymecari` | `pymecari` |
   | Workflow name | `release.yml` | `release.yml` |
   | Environment name | `pypi` | `testpypi` |

3. Save. The project is created on the first successful upload from that workflow.

Note: a pending publisher does **not** reserve the name. Anyone can register `pymecari`
until the first upload succeeds, so publish the first release soon after registering. If the
name is taken in the meantime, the pending publisher becomes invalid.

### 2. GitHub: create environments

In the repository: **Settings** → **Environments** → **New environment**.

- `pypi`
  - **Required reviewers**: add the maintainers (the publish job waits for approval).
  - **Deployment branches and tags**: *Selected branches and tags* → add a tag rule `v*`.
- `testpypi`
  - Reviewers optional. Restrict to tags `v*` (and/or the branches used for test releases).

The environment names must match exactly what was entered on PyPI / TestPyPI.

### 3. Workflow requirements

The publish job in `release.yml` needs:

```yaml
environment: pypi            # or testpypi
permissions:
  id-token: write            # required for Trusted Publishing
steps:
  - uses: pypa/gh-action-pypi-publish@release/v1
    # for TestPyPI:
    # with:
    #   repository-url: https://test.pypi.org/legacy/
```

No `PYPI_API_TOKEN` secret is needed. Pin the action to a commit SHA in the real workflow.
<!-- TODO(verify): match against the job written by the ci owner -->

## Release checklist

1. All CI on `main` is green, including the wheel builds, install tests on Python
   3.11 / 3.12 / 3.13 / 3.14, and the compatibility tests against the official
   `mecari_analyze_main` CLI.
2. [CHANGELOG.md](../CHANGELOG.md): move items from `[Unreleased]` to a new
   `## [X.Y.Z] - YYYY-MM-DD` section and update the compare links.
3. Check and record:
   - `MECARI_CAPI_ABI_VERSION` in `native/include/pymecari/mecari_capi.h` (bumped if the
     header or JSON schema changed incompatibly).
   - Upstream Mecari commit (`third_party/mecari`, currently
     `8c688b865ea15adec1c7d8a7454d5dee6aa8ea95`).
   - Model release (`MODEL_RELEASE = "models-20261212"`) and pinned SHA256 values.
4. Update the platform table and benchmark numbers in the README only with verified results.
5. [THIRD_PARTY_NOTICES.md](../THIRD_PARTY_NOTICES.md) and the bundled license files match
   the dependencies actually linked.
6. Version bumped (if the version is static).

## Cutting a release

Tags are created on `main` after the release PR is merged:

```bash
git switch main
git pull --ff-only
git tag -a v0.1.0 -m "pymecari 0.1.0"
git push origin v0.1.0
```

Planned flow (🚧 being verified):

- Pre-release tags (`v0.1.0rc1`) → build wheels → publish to **TestPyPI**.
- Final tags (`v0.1.0`) → build wheels → (approval in the `pypi` environment) → publish to
  **PyPI** → create a GitHub Release with the wheels attached.
<!-- TODO(verify): actual tag patterns and TestPyPI/PyPI routing in release.yml -->

Never move or delete a pushed release tag, and never force-push.

### Verify a TestPyPI upload

```bash
python -m venv /tmp/pymecari-test && . /tmp/pymecari-test/bin/activate
pip install --index-url https://test.pypi.org/simple/ \
            --extra-index-url https://pypi.org/simple/ \
            pymecari==0.1.0rc1
python -c "import pymecari; print(pymecari.__version__); print(pymecari.reading('東京'))"
```

`--extra-index-url` lets dependencies resolve from PyPI. The second command downloads a
model.

## When something goes wrong

- PyPI and TestPyPI never accept the same file name twice, even after deletion. Fix the
  problem and release a new version (e.g. `0.1.1`, or `0.1.0rc2` for pre-releases).
- A broken release should be **yanked** on PyPI (project → Manage → Releases → Yank), not
  deleted, and followed by a fixed release.
- If the publish job fails with an OIDC / "invalid publisher" error, check that owner,
  repository, workflow file name and environment name on PyPI match exactly.

## See also

- [CHANGELOG.md](../CHANGELOG.md)
- [BUILDING.md](BUILDING.md)
- [ROADMAP.md](ROADMAP.md)
