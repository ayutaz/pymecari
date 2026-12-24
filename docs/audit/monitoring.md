# Opt-in upstream monitoring

The reproducible source inventory is offline by design. Run
`scripts/audit_upstream.py` in normal CI and do not give that job network
access. A separate maintainer-only check can query the public GitHub API when
an upstream update is being considered:

```console
python scripts/check_upstream_updates.py \
  --snapshot docs/audit/inventory.json \
  --manifest docs/audit/model-assets.json \
  --output .cache/upstream-monitor.json
```

The command is read-only. It compares the pinned Mecari commit with the
selected branch, checks the explicitly pinned Mecari and Google Tenji commits,
and compares each project's latest release tag with the candidate tag in the
manifest. It also checks every model asset in the manifest against the release
API's asset size and SHA-256 digest. It never edits a pin, downloads a model,
changes a cache, opens a pull request, or publishes a release. A
`GITHUB_TOKEN` may be supplied to avoid low unauthenticated API limits; the
token is sent only as an HTTP header and is never written to the report or
stdout.

Exit status is:

- `0`: all API checks completed and the pinned revision/assets are unchanged;
- `1`: checks completed and upstream drift was found;
- `2`: a check was incomplete or failed (HTTP error, malformed response,
  missing release asset, or missing SHA-256 digest).

The report includes the checked repository, branch, API root, expected and
observed revisions, latest release tags, asset sizes and digests, and a UTC
timestamp. It contains
no source checkout path or credentials. The monitor is intentionally not part
of the offline unit-test path; its deterministic behavior is tested with an
in-process API fixture in `tests/unit/test_check_upstream_updates.py`.

The opt-in monitor was also executed on 2026-12-24 against the candidate manifest.
Both fixed source revisions, latest model tags and recorded asset metadata matched
the live GitHub API (status: ok). The local evidence is
`.cache/v050/online-monitor-candidate.json`. This is an update check, not an
inference or artifact-security acceptance result.
