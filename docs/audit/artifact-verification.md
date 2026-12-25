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
python scripts/audit_artifacts.py dist --source-sha "$BUILD_SHA" --output artifact-audit.json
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

## Six development wheels at e7354d1

[Build wheels 51709441395](https://github.com/ayutaz/pymecari/actions/runs/51709441395)
completed successfully after a retry. All six native dependency steps passed.
The four host jobs and the two Linux installation jobs passed. The wheels
carry version `0.4.1.dev45`. They are development artifacts for the 0.5 work.
[Per-wheel evidence](wheels-e7354d1.json) includes the Actions ZIP digest
and ID, wheel and native SHA-256 values, architecture and dynamic dependencies.
The downloaded ZIPs matched the digests reported by Actions.

With the source tree at the build revision and the inspection script available,
run this from the repository root on a directory holding the six wheels.
Set `BUILD_SHA` from the originating run, independently of the auditor checkout.

```console
uv run --no-project --with lief --with packaging python -m scripts.audit_wheel_set dist --source-sha "$BUILD_SHA" --output wheels.json
```

Local inspection on Windows x86-64 with CPython 3.12.13 and LIEF
`1.0.0-d05b3499b` verified each 49-file inventory against RECORD (the RECORD
entry itself has no digest), all 18 notice and license texts after line-ending
normalization, and all 37 exported function names against `native/mecari_capi.def`.
No extra packaged library or disallowed dynamic import was found. The macOS
install name is excluded from the import list. No binaries were loaded by this
inspection. Static dependencies, ICU data isolation and the complete release
SBOM remain open.
<!-- TODO(verify): retain configured link inputs per final wheel and resolve their licenses. -->

## SPDX preparation

Use `scripts/generate_sbom.py` with `packaging` installed. The release workflow
retains the inventory separately as `archive-audit`. The report and component
manifest must both supply the same full `source_sha` passed to the generator
before per-archive relationships can be asserted. The source revision is a
build provenance input. The generator cannot infer it from an archive.

Each `artifact_components` key is the full archive basename. Its value contains
the archive `sha256`, a `graph_sha256` identifying its reviewed graph, and a
nonempty `components` list of names from the top-level component inventory.
Only mapped dependencies appear as SPDX relationships. For example, one entry
has the following shape (replace the placeholders with measured values).

```json
{
  "artifact_components": {
    "pymecari-0.5.0-py3-none-win_arm64.whl": {
      "sha256": "<wheel digest>",
      "graph_sha256": "<resolved graph digest>",
      "components": ["google/mecari"]
    }
  }
}
```

`--complete` requires six distinct wheel targets and one sdist for one version,
no archive findings, complete mappings, known component versions and licenses,
`native_graph_resolved: true` and an explicit empty `unresolved` list.
Without the flag, missing evidence leaves the report incomplete. Conflicting
hashes or revisions fail either mode. Independently verify graph contents and
digests against the build logs before using this declaration. The generator
checks the supplied records and does not reconstruct Bazel link inputs.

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

## Installed quickstarts at `da69a3b`

On WSL2 Linux x86-64, Ryzen 9 5900X and CPython 3.15.3, each README
passed seven interactive examples, the analyzer block and seven CLI calls
against the installed 0.4.1.dev47 wheel with an offline cache. The sequential
and parallel JSONL files matched and Parquet preserved the 24 fixture rows.
The resume command only applies to interrupted runs. Running it on a
completed output correctly refused to overwrite it.

`python scripts/verify_examples.py --notebook --notebook-installed --spaces`
executed all 16 code cells against the installed wheel and checked the local
Gradio 6.34.0 request queue, validation and four model choices. The execution
copy substitutes a version assertion for the installation cell.
[Local results](installed-da69a3b.json) exclude hosted Colab and Spaces.
The public notebook remains pinned to the released package.

## Development artifacts at `129ff52`

The [distribution record](distribution-129ff52.json) ties the six wheels
to [the develop run](https://github.com/ayutaz/pymecari/actions/runs/51782912708).
For each target the wheel and configured-input ZIPs matched their Actions
digests. The extracted report identified the merge revision, wheel name,
wheel SHA-256 and native library SHA-256. Each native library also matched
its pre-repair digest. On Windows x64, Ryzen 9 5900X, CPython 3.12.13,
the wheel auditor checked 50 RECORD entries, 19 license and notice texts
and 37 exported functions per wheel, plus architecture and dynamic imports.
All six passed.

The six downloaded wheels and one [locally built sdist](sdist-verification.md)
passed `scripts/ci/check_dist.py` with expected version `0.4.1.dev49` and
`scripts/audit_artifacts.py` with no findings. This version identifies a
development build. There is no corresponding release tag.

### Examples and rollback

On WSL2 Linux x86-64, Ryzen 9 5900X, CPython 3.15.3, the installed
manylinux x86-64 wheel passed the seven interactive cases, analyzer block
and seven CLI calls in each README. Parallel JSONL matched sequential
output and Parquet preserved all 24 rows. The installed-package notebook
check passed all 16 code cells. The local Gradio 6.34.0 queue passed
request validation and the four model checks. Hosted services were excluded.

The [migration guide](../MIGRATING_0_5.md) Tenji example ran offline.
For rollback, separate installations of 0.4.0 and 0.4.1.dev49 used their
own cached `prons_pitch` releases and output files. Each run processed
2,048 numbered text lines with `--fields pron --batch-size 16 -t 1
--checkpoint-every 64`. Both processes were killed after a checkpoint
and partial output appeared. The development job resumed first, then
the baseline resumed from its own checkpoint. Both outputs matched
their respective uninterrupted runs byte for byte. See the distribution
record for model and output hashes. This check does not establish
cross-version checkpoint compatibility.
<!-- TODO(verify): repeat the artifact and example checks with the final release files. -->
