# Opt-in upstream monitoring

Use a checkout of the candidate with `third_party/mecari` initialized at
the recorded gitlink. Generate the inventory locally from the committed
tree. The second command queries public upstream metadata and is opt-in.

```bash
mkdir -p .cache
python scripts/audit_upstream.py snapshot --candidate --output .cache/inventory.json
python scripts/check_upstream_updates.py \
  --snapshot .cache/inventory.json \
  --manifest docs/audit/model-assets-v0.7.0.json \
  --output .cache/upstream-monitor.json
```

The [0.7 manifest](model-assets-v0.7.0.json) supplies explicit source pins.
The [0.6 manifest](model-assets-v0.6.0.json) remains the release baseline.
The 2027-01-01 09:12 UTC read-only check at `6b0a334` returned `ok` with
no errors. At 11:18 UTC the same check returned `drift` (exit 1).
Only the Tenji source revision changed. Both model tags and all eight
assets still matched. The [candidate upstream audit](v070-upstream.md)
explains why the manifest retains the tested revision.
Check them against `native/UPSTREAM_COMMIT` and the Tenji overlay.
Compare its eight filenames, release tags, byte counts and SHA256 values
with `src/pymecari/models.py` and the inventory before checking for drift.
Keep [inventory.json](inventory.json) and [model-assets.json](model-assets.json)
as historical inputs to the 0.5 audit.

On 2026-12-31 JST the monitor for `0e1ac09` again returned `1`. Both release
tags and all eight asset sizes and digests matched. Tenji matched its
source pin. [Mecari was two commits ahead](https://github.com/google/mecari/compare/651b2de4fb15f51c9ceccc2aceebbc10442ab7a1...0bfeb424cf5bd2497935fb41243595b6ab9b1dca)
with changes to the web demo, counter suffix data and importer exclusions.
Review source changes in a dedicated update with compatibility tests.
This comparison does not change the candidate pins.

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

## Historical 0.5 check

The opt-in monitor was also executed on 2026-12-24 against the candidate manifest.
Both fixed source revisions, latest model tags and recorded asset metadata matched
the live GitHub API (status: ok). The local evidence is
`.cache/v050/online-monitor-candidate.json`. This is an update check, not an
inference or artifact-security acceptance result.
