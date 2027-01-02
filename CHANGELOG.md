# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

pymecari is an **unofficial**, community-maintained Python binding for
[Google Mecari](https://github.com/google/mecari). It is not an official Google product.

## [Unreleased]

## 0.7.0 - Pending publication

### Added

- Compare ranked pronunciation paths and inspect disagreement spans with
  `Analyzer.analyze_nbest()`, `Analyzer.analyze_ambiguity()` and their CLI equivalents.
  Scores are uncalibrated. Alternate paths can have identical pronunciations.
- Build a resumable SQLite review index from JSONL or Parquet and add selected
  analysis columns to Arrow record batches. Arrow remains optional.
- Inspect model provenance and structure with `validate_model()`. Native ABI v1
  adds validation in minor 11 and bounded N-best output in minor 12.
- Render escaped HTML ruby, read a restricted set of ruby and SSML annotations,
  and pass candidate paths to the optional g2pflow adapter.
- Separate sentence-level boundary and nucleus changes in training reports.
  Compare labelled gains and losses on development and holdout spans, including
  sentences without training terms. An offline JSUT evaluator checks both models
  against the same references.

- Allow a compatible parent model and explicit path and accent training settings.
  Continuation starts from the parent weights with fresh optimizer state.
  `train --user-dictionary` now accepts a separate pronunciation lexicon
  and reports overlap with development and holdout targets.
- Add an opt-in `kana_numbers` context profile and retain variation
  selectors when reporting unknown ideographs.

### Changed

- Pin Google Mecari at `4c44452` and use its sized loading and validation routines.
  Check custom models before deploying this update.
- Reuse character features across competing candidates in each sentence and
  build shared accent key prefixes once per label.
- Reuse resolved features and dictionary boundary checks. Short word keys can
  remain in memory for the lifetime of the analyzer. Plain pronunciation output
  skips token construction on pronunciation-only models.
- Group node feature lookups and skip absent keys using a filter built during
  model validation. This trades extra model loading time and memory for higher
  throughput on the [tested Linux workloads](docs/benchmarks/v0.7.0-perf.md#single-call-throughput).
- Filter candidate pairs before computing near-duplicate similarity in
  training data. Repetitive inputs may still require all comparisons.
- Check completed shard digests on resume when the manifest includes them.
  Keep existing 0.6 jobs and their checkpoints on the version that created them.


## [0.6.0] - 2027-01-01

Pronunciation-to-phone mapping and braille output can change. Pin
`pymecari==0.5.1` to reproduce earlier results or finish existing jobs.
The Mecari source (`651b2de`), models (`models-20261226` and Tenji whitespace
`models-20261227`) and C ABI 1 minor 10 are unchanged. Training is optional
and uses separate Linux x86_64 and aarch64 kits. No adapted model is installed by default.

### Added

- Check the native library and required models offline with `pymecari doctor`.
  Named cache inspections fail for missing files. Config files respect offline requests.
- Preview affected IDs with `readings inspect --against` and `--source`.
  The review page warns about unsaved work. Training accepts multiple
  non-overlapping corrections in one sentence.

- Expanded optional reading groups, dictionary import and priority merging, paged review and resumable edits.
- Validate JSONL, CSV, TSV and Parquet training data, compare settings and inspect candidate history.
- Stream dictionary-based analysis with `Analyzer.analyze_iter_with`. Inspect or transfer verified models with `pymecari cache`.
- Compare speech inventories and apply explicit Tenji overrides from the CLI.
- Generate explicit reading profiles and inspect dictionary conflicts with
  `pymecari readings`. Review proposed changes locally in an offline HTML page.
- Compare annotated validation targets before and after quantization, select
  local models in a registry and evaluate combinations with dictionaries.
- Add partial Tenji overrides with two-stage alignment, ESPnet and mecari_vv
  adapters, optional IPA rules, pyopenjtalk batches and g2pflow spans.
- Export aligned speech phones, pitch flags and token counts from `pymecari.tts`.
  Check a vocabulary and prepare Style-Bert-VITS2 inputs. Add broad IPA,
  an optional g2pflow adapter and explicit full-kana braille conversion.
- Review dictionary changes with `pymecari.review`. Add ordered priorities,
  numeric and identifier boundaries, optional NFKC matching and
  `Analyzer.analyze_batch_with` for repeated sentences.
- Add `pymecari.training` and verified opt-in kit installation. Adapt readings
  on all five analyzer models and optionally supply pitch annotations on
  the two pitch models. No custom model becomes the default.
- Add the local `pymecari train` validation, pronunciation training and fixed8
  quantization workflow for separately provisioned Linux tools.
- Package the optional training tools with ICU data and license texts. Record
  the input hashes and optimizer settings. Compare pronunciations and accent
  phrases before and after quantization with `--keep-unquantized`.
- Stream phonemes with `Analyzer.g2p_iter` and reduce the number of live
  analysis objects during native `g2p_batch` calls.
- Offer opt-in pyopenjtalk-style return types and Open JTalk pronunciation CSV
  previews in `pymecari.compat.pyopenjtalk`. The native G2P API is unchanged.
- Map pitch phrases to original and normalized text, mora and phoneme
  ranges with `map_analysis(..., include_accent=True)`.
- Add literal context rules for pronunciation and pitch overrides with
  `ContextRule`, `ContextDictionary` and `ContextMatch`. The CLI accepts
  `--user-dict words.context.json` for analysis and preprocessing.

### Fixed

- Preserve valid rows before stream errors. Report unencodable text per row
  with `on_error="return"` and support `preprocess --on-error record` and
  `skip` on the native batch path.
- Reject invalid readings and out-of-range accents in the correction import
  example. Explain how to retry when a cached JSON result is damaged.

- Use absolute documentation links in the PyPI description and check the
  training archive separately from the Python distributions.
- Use the correct XZ encoder callback type and skip empty copies in marisa-trie
  (overlay 0016). The Mecari pin and public C ABI are unchanged.

- Retain long-vowel context across token boundaries until a pause when
  mapping pronunciations to phonemes.
- Update Google Tenji to `0c520af` for whitespace candidates at the beginning
  and end of a node. The pinned model files remain unchanged.

## [0.5.1] - 2026-12-29

Pin `pymecari==0.5.0` to reproduce old readings, accents and braille or resume
unfinished 0.5.0 jobs. The Python API, output schema and C ABI 1 minor 10
are unchanged.

### Changed

- Update Mecari to `651b2de` with `models-20261226` and Tenji to `26ff4c9`
  with the `models-20261227` whitespace model. The two auxiliary Mecari
  model files retain their previous digests.
- Adopt the upstream PronAligner CPU update. Retire patch 0008 and narrow
  patch 0009 to binary test fixture writes on Windows.

### Fixed

- Keep connected lattice boundaries when whitespace touches a zero-width
  joiner (patch 0015). This prevents a new upstream analysis error on
  valid Unicode input.
- Include upstream dictionary checks and validation of empty pronunciation
  parts, oversized readings and out-of-range accent positions in mcorpus.
- Incorporate upstream numeral reading updates and Tenji handling of
  decimal numbers written in kanji.

### Output changes

- Compared with 0.5.0, the 391 golden records changed in 37 cases for
  `readings`, 100 for `readings_pitch`, 48 for `prons` and 116 for
  `prons_pitch`. These counts include token and accent changes.
- The `readings` model now reads 各務原 in 各務原の航空博物館に行った。
  as かかみがはら instead of かがみはら. Tenji renders 六十六・五 as 66.5.
  The pitch boundary in 東京へ行きます changed. See [Piper](docs/PIPER_PLUS.md).
- Known regression in `readings` for 目下の課題は人手不足だ。 The model now
  splits 目下 into もく + か, previously もっか. See [the workaround](docs/MODELS.md#051-output-changes).

## [0.5.0] - 2026-12-28

**Readings and pitch accents can change.** Pin `pymecari==0.4.0` to
reproduce previous output or resume a 0.4.0 job. See the
[migration guide](docs/MIGRATING_0_5.md) before reusing cached data.

Mecari `e6e47b6bf48fe26dff37d8eb224374674626a676`, `models-20261223`,
Google Tenji whitespace model `models-20261222`, C ABI 1 minor 10.
Compared with 0.4.0, [patches](patches/README.md) 0001, 0002 and 0004
changed, 0003, 0005 and 0006 were removed, and 0007–0014 were added.

### Known limitations

- We have not identified the causes of a Windows x64 access violation
  during Arrow multiprocessing or a stalled concurrent test on macOS
  ARM64 with free-threaded Python 3.13. For critical jobs, use a single
  process on Windows or a standard GIL-enabled Python on macOS if affected.
  See the [investigation](docs/audit/remaining-scope.md) for test coverage.

### Added

- Select output fields with `Analyzer.analyze_fields`, `analyze_batch_fields`
  and `analyze_iter_fields`. Pronunciation-only requests avoid JSON decoding.

- The `corpus` command reads plain text or one mcorpus sentence per line,
  preserves native LTSV and mcorpus output separators and accepts explicit
  normalization, accent and markup options. ABI v1 minor 9 adds bounded LTSV
  sentence input with LTSV or mcorpus output. The Tenji model now follows
  official CLI normalization for these two output formats.

- Model-free Braille input in `preprocess` via `tenji_hiragana` and
  `tenji_hiragana_edits`. Forward conversion includes the auxiliary model
  identities in the result cache.
- Streaming XZ text input, source ordinals for multi-file errors, and
  `--retry-errors --replace-fields --on-error record` for failed rows only.
  Multi-file Arrow staging opens one source at a time and compressed CSV
  schema detection uses the decompressed header.

- Google Tenji conversion APIs: Japanese-to-kana, Japanese-to-braille,
  model-free kana-to-braille and braille-to-hiragana, with explicit edit spans.
- Standalone foreign-to-kana conversion, upstream analysis options and bounded
  diagnostics. Minor 10 adds an optional parts-only JSON format for
  selected output fields, with a compact fallback for older libraries. Ordinary legacy
  calls retain capability checks for older native libraries.
- Structured mora/phoneme mapping with optional pronunciation alignment, and
  user-dictionary validation, persistence and update helpers.
- Bounded staging for compressed and multiple preprocessing inputs, Arrow IPC
  streams and parallel text-to-columnar output. Unsupported combinations are
  rejected explicitly; see the dataset guide for resume and provenance limits.

### Changed

- Pin Mecari to `e6e47b6bf48fe26dff37d8eb224374674626a676` and select verified
  `models-20261223` raw artifacts for five analyzer and two auxiliary models.
  Google Tenji uses its separately pinned whitespace model release.
- Remove upstream-integrated patches and retain the required portability fixes.
- Refresh four-model golden outputs after Linux official-CLI comparison.
  The new readings/prons models read the tested `鉛筆を二本ください` as `にほん`.
  See the migration guide for model, corpus-format and checkpoint differences.

### Fixed

- Require zlib 1.4 in the native build to supersede the transitive 1.3.2
  dependency flagged by [CVE-2026-85091](https://osv.dev/vulnerability/CVE-2026-85091).
  This changes the Bazel graph. The Python standard library and optional
  dependencies use their own compression libraries.

- Synchronize first use of the embedded foreign-to-kana converter and
  correct the XZ decoder callback signature.
- Treat unexpected worker exits after the final checkpoint as failures.
  Run `preprocess --resume` to reuse validated parts and finish the merge.
- Initialize Arrow conversion before inference in Windows workers for both
  columnar inputs and outputs, including Arrow-to-text conversions.
  The cause of the earlier access violation remains unconfirmed.
- Reuse feature decoder results across calls on one engine. See the
  [Windows comparison](docs/audit/rc2-stability.md) for the measured scope.

- Verify cached model bytes even when a verification marker exists; preserve
  raw/legacy-XZ and offline paths without overwriting existing user models.
- Validate static model caches, alignment and C ABI input bounds before use.
- Preserve quoted CSV records, input ordering and strict columnar schemas in
  staged parallel preprocessing.

## [0.4.0] - 2026-12-24

Resumable Parquet / Arrow multiprocessing, advisory memory budgets and input-length
guards. Same upstream Mecari commit (`00416d6d72baf77b68d848cb88bb68dd93cab6fe`),
models (`models-20261217`), patches and native C ABI 1 (minor 4) as 0.3.0.
No intentional change to readings or accents. Existing checkpoints remain tied
to their original package/model/native identity; complete old runs with that version.
Release publication status is tracked in `docs/RELEASING.md`.

### Fixed

- Preserve the requested shard count in new parallel manifests, so a run whose
  input has fewer boundaries than `--shards N` can resume with the same command.
- Keep cache-directory and memory-probe branches type-checkable on both Windows
  and Linux with strict mypy, without changing their platform behavior.
- Refuse linked/junction staging directories before preprocessing, including nested
  columnar shard staging, so overwrite/resume cannot write or clean a different
  directory through a link. POSIX symlink and Windows junction regression tests.

### Added

- Optional `preprocess --max-text-chars N` rejects oversized decoded text
  before cache lookup/native inference, with resume identity checks. This does
  not impose a parser/Arrow-buffer memory cap.
- Reproducible, pinned Wikipedia extraction and matched-dependency benchmarks
  for one million distinct segments; all nine outputs matched by row and byte.
  Four workers did not establish a speed gain in this workload.
- CI source: Arrow unit checks on Windows/macOS, shared-runner performance results
  reported without timing-only failures, and optional dedicated-runner gating via
  `PYMECARI_PERF_RUNNER`. Final integrated release checks remain pending.
- Dated 0.3.0/columnar worker matrices, 10M memory trace, 1M hard-kill recovery and
  a compact/verbose boundary profile in `docs/benchmarks/2026-12-22/` (raw JSON/CSV).
  No blanket uncached speed-up or native optimization is claimed.
- `benchmarks/bench_memory_cgroup.py`: Linux delegated cgroup v2 hard-limit test;
  1M warm-cache rows completed under 1GiB with all-row/hash equality and zero OOM
  events. A separate fresh-model-cache initialization test also passed under
  1GiB; whole-system cold starts, cgroup v1 and prolonged/giant-record runs remain unverified.
- Spaces source: four models, separate reading/pronunciation, multiple sentences,
  JSON and elapsed time; explicit request/queue/CPU bounds and shared analyzers.
  Server model-cache paths are excluded from JSON. Gradio and released pymecari
  versions are pinned; no hosted deployment is claimed.
- Colab/Jupyter notebook: optional Parquet, portable checked CLI calls, version/model
  cache fingerprint, streaming Dataset and a measured warm benchmark. All 15 code
  cells passed in local Jupyter; hosted Colab execution remains unverified.
- `scripts/verify_examples.py`: repeatable local CPU/HTTP queue and ordered notebook
  checks in a dedicated environment, without public sharing or kernel installation.
- `preprocess --memory-limit 2GiB`, an advisory startup budget for
  batch size and automatic worker counts; `--workers auto` now considers available
  physical/cgroup memory as well as CPUs. `info.memory` reports host and nested
  cgroup v1/v2 limit/headroom. Shared mmap pages are estimated once, explicit worker
  counts are retained or refused before output creation, and selected estimates
  are recorded in metadata. This is **not** an OS-enforced memory limit; long
  records/wide columns and native allocations may exceed it. Budget changes are
  compatible with resume. No new required dependencies.
- `preprocess --workers N|auto` with Parquet or
  Arrow IPC **file** input, including Parquet/Arrow output. Shards use Row Group /
  RecordBatch boundaries and absolute row checkpoints, preserve input order and
  columns, and resume only unfinished work. Workers retain committed Arrow streams;
  the parent assembles them with the single-process writer (no Parquet byte
  concatenation, no duplicate per-shard final files). Output bytes match for the
  same input/options/PyArrow version. IPC streams, compressed text, multiple inputs
  and text-to-columnar multiprocessing remain unsupported.
- Columnar unit and real-native spawn/restart tests; `benchmarks/bench_columnar.py`
  for bounded generation/verification, version/worker comparisons, process-tree
  RSS/PSS/USS sampling and JSON/CSV/Markdown results. See
  `docs/design/v0.4.0-status.md` for verification and open release gates.

## [0.3.0] - 2026-12-19

Large-scale preprocessing: Parquet / Arrow input and output, `--workers` to split a file over
processes, safer and faster `--resume`, `--cache` and `--user-dict` speed-ups, and free-threaded
CPython gains. Same upstream Mecari commit (`00416d6d72baf77b68d848cb88bb68dd93cab6fe`), models
(`models-20261217`) and native library as 0.2.1: C ABI version 1 (minor 4, unchanged), patches
unchanged, **readings and accents unchanged**. Behaviour change: `pymecari preprocess` picks the output
format from the output file's extension (see Changed).

**Upgrading from 0.2.x** (`pymecari preprocess`; the Python API is unchanged):

- The output format follows the output file's extension (`-o out.csv` now writes CSV) unless
  `--output-format` is given; output names ending in `.gz` / `.zst` are refused.
- Checkpoints from 0.2.x (format 1) are refused by `--resume`: finish such a run with 0.2.x, or delete the
  checkpoint and output and start again.
- Input records with a key named like an output field are refused unless `--replace-fields` is given.
- `--limit N` counts input records from the start of the output, including those processed before a resume.
- Duplicate CSV column names are refused with JSONL output.
- On free-threaded CPython, `analyze_batch()` with several threads runs on Python threads (faster, peak RSS
  about 40–50 MiB higher).

### Added

- `benchmarks/eval_accuracy.py --datasets ita`: the ITA corpus (mmorise/ita-corpus, public domain, 424 sentences,
  pronunciation only), downloaded at run time, as a set less likely to overlap with Mecari's training data.
  Results in docs/BENCHMARKS.md.
- `examples/spaces/`: a Hugging Face Spaces (Gradio) demo — pronunciation, pronunciation with accent marks
  and a token table, models `prons_pitch` / `prons`, `pymecari` from PyPI. Not yet deployed as a Space.
- `examples/colab/pymecari_quickstart.ipynb` (moved from `examples/colab_quickstart.ipynb`) with an
  "Open in Colab" badge, an accent display and `pymecari preprocess` on a small JSONL file; needs
  pymecari 0.2.1 or later. Not yet run on Colab.
- `pymecari preprocess --workers N|auto [--shards N]`: process one input file with N worker processes
  and merge the parts into an output that is byte-identical to a single-process run (same order). TXT
  and JSONL are split at line starts by seeking (no pass over the file); CSV / TSV boundaries are found
  with one `csv` parse, so quoted multi-line fields are never cut. Each shard has its own part file and
  checkpoint (whose settings include the shard's byte range); `<output>.parts/manifest.json` records
  the shards, and `--resume` runs only the unfinished ones. OS locks prevent two runs or two workers
  from writing the same part. SIGINT / SIGTERM stop every worker at a checkpoint (status 130 / 143);
  a failed or killed worker stops the run with a resumable state; workers stop if their parent dies.
  `--progress` reports all workers together with an ETA. Workers use `spawn` (Linux, macOS, Windows)
  and share the memory-mapped model. `auto` and the default `--threads` follow the CPU budget;
  oversubscription (workers x threads above the usable CPUs) prints a warning. Refused with status 2
  and a reason: stdin / stdout, `--limit`, compressed input (gzip / zstd, given or detected: no byte
  offsets to split at) and Parquet / Arrow input or output (not byte-concatenable; Parquet input by
  row group is not implemented yet).
- `pymecari info` shows the CPU budget under `cpu`: affinity, cgroup quota, `PYMECARI_NUM_THREADS`,
  usable CPUs, default threads and the `--workers auto` split.
- `pymecari preprocess` writes `<output>.meta.json` when a run completes: record and error counts
  and the same settings as the checkpoint (model SHA-256, versions, options). `--no-meta` turns it off.
- `pymecari preprocess --on-input-error fail|skip`: malformed input records (bad JSON, a missing or
  `null` text field, CSV rows with a wrong column count) stop the run as before, or are dropped,
  reported and counted (`input_errors` in the checkpoint and metadata).
- `pymecari preprocess --replace-fields`: allow input keys / columns named like an output field and
  replace them; without it such inputs are now refused instead of being silently overwritten.
- `pymecari preprocess` reads and writes Parquet and Arrow IPC files (`--format` / `--output-format
  parquet|arrow`, from `.parquet`, `.arrow`, `.feather`, ...; Arrow IPC streams as input). pyarrow is an
  optional dependency, `pip install "pymecari[parquet]"` (or `[arrow]`), imported only when these formats
  are used. Input is read batch by batch; every input column keeps its type, nulls, nesting and metadata,
  and the generated fields get Arrow types (`list<string>`, `list<struct<...>>`, ...). JSONL / CSV / TXT
  can be converted to Parquet / Arrow (a JSONL schema is inferred from the first 1,000 records) and back.
- Resumable Parquet / Arrow output: rows are written to part files in `<output>.parts/` at each
  checkpoint and assembled into `<output>` in row groups of `--row-group-size` rows (default 10,000) when
  the run completes, so a resumed run gives the same file, byte for byte, as an uninterrupted one.
  `--resume` continues after the last committed part without reading the output again and skips the
  Parquet row groups before the checkpoint from the footer metadata.
- `pymecari preprocess` reads gzip- and zstd-compressed TXT / JSONL / CSV / TSV input (`--compression`,
  detected from the first bytes by default). zstd uses `compression.zstd` on Python 3.14+, else the
  optional `zstandard` package (`pip install "pymecari[zstd]"`). Resuming decompresses the input again
  up to the checkpoint.
- `benchmarks/bench_freethreaded.py`: Python threads vs native threads vs processes, GIL and
  free-threaded interpreters side by side; results for CPython 3.13/3.13t, 3.14/3.14t and
  3.15/3.15t in docs/BENCHMARKS.md.
- Thread-safety stress tests (`tests/integration/test_thread_safety.py`): concurrent batch calls,
  `close()` while batches and streams run, cancelling `analyze_iter()` by `break` and by
  `KeyboardInterrupt`, shared analyzers across threads.

### Changed

- `get_shared_analyzer` is now in `pymecari.__all__` (it was already documented as public API).
- `pymecari preprocess --cache`: a text repeated within one chunk (`--batch-size` x 8 records) is analyzed
  once, not once per occurrence. Same output; on 20,000 lines with 90 % / 100 % duplicates the first run with
  an empty cache took 9.8 -> 5.7 s / 8.8 -> 1.3 s (docs/DATASET_PREPROCESSING.md).
- `pymecari preprocess --resume` with an uncompressed TXT / JSONL / CSV / TSV file seeks straight to where
  the last checkpointed record ended (checkpoints now record `input_offset` and `input_lines`) instead of
  reading and parsing the processed part of the input again; also for `--workers` shards. Same output.
  Compressed input, and checkpoints without these keys, are read from the start as before. CSV/TSV are
  now read through a line reader that tracks byte offsets (the one `--workers` already used to find
  shard boundaries).
- `examples/hf_datasets.py`: each process creates its own `Analyzer` on its first batch (keyed by process
  id, so a forked worker never uses its parent's), the threads per process and a cache tag (pymecari
  version, model SHA-256) go through `fn_kwargs` (so spawn / forkserver workers get them and the
  `datasets` cache is not reused across pymecari or model updates), and `--pron-only` adds only `pron`
  through `reading_batch`. docs/DATASET_PREPROCESSING.md §6 shows the pattern and when to go through
  Parquet and `pymecari preprocess` instead.
- `pymecari preprocess --user-dict` / `pymecari analyze --user-dict`: a sentence with a dictionary match is
  no longer analyzed twice (the constrained analysis reuses the result already computed). Same output;
  1.5–1.7x faster with `--fields` that need full results (20,000 sentences, `prons_pitch`, WSL2 Ryzen 9
  5900X, docs/BENCHMARKS.md). `--fields pron` is unchanged.
- `UserDictionary.find()` looks a candidate up once per distinct surface length instead of comparing every
  surface with the same first character, and building a dictionary no longer re-sorts per entry: with
  100,000 entries sharing a few first characters, building 6.1 s -> 0.6 s and a lookup 236 -> 6 µs per
  sentence. Same matches (leftmost, then longest).
- The usable CPU count (`num_threads=None`, `pymecari.analyzer.usable_cpu_count()`) also honours cgroup
  v1 CPU quotas (`cpu.cfs_quota_us`) and limits set on a parent cgroup (the smallest quota along the
  process's cgroup path), not only `/sys/fs/cgroup/cpu.max`.
- `pymecari preprocess`: checkpoints (format 2) record everything the output depends on: the model's
  SHA-256 and release (for `--model-path`, the file's own SHA-256), the pymecari version, the native
  library build (version, upstream commit, ABI minor version), the user dictionary's SHA-256, the input
  file and the output options. `--resume` refuses any difference and lists it, so a run interrupted
  before a model or library update can no longer be continued with the new one (it used to check only
  the model name and options). Checkpoints written by 0.2.x (format 1) are refused for the same reason;
  finish them with the version that started them or start over. A damaged checkpoint is now a usage
  error (status 2) instead of a traceback.
- `pymecari preprocess --limit` counts records from the start of the output, and a run that stopped at
  its limit can be extended with a larger `--limit` and `--resume` (with `--keep-checkpoint`). A limit
  smaller than the records already processed is refused.
- `pymecari preprocess` without `--resume` deletes an old checkpoint of the same output first, so a
  stale checkpoint can no longer be resumed against the new output.
- `pymecari preprocess` chooses the output format from the output file's extension (`.jsonl`, `.csv`,
  `.tsv`, `.parquet`, `.arrow`, ...) when `--output-format` is not given; before, `-o out.csv` with text or
  JSONL input wrote JSONL. Output names with a compression suffix (`.gz`, `.zst`, ...) are refused.
- Faster result construction: `analyze()`, `analyze_batch()`, `analyze_iter()` and the shortcuts
  that build `AnalysisResult` objects create them with positional arguments and list
  comprehensions. Same results; +7–12 % throughput at 8–24 threads on CPython 3.14 and 3.14t
  (WSL2, Ryzen 9 5900X; see docs/BENCHMARKS.md, free-threaded section).
- On free-threaded CPython without the GIL (3.13t / 3.14t / 3.15t), `analyze_batch()`,
  `accent_batch()` and `g2p_batch()` with `num_threads > 1` analyze on Python threads calling
  `analyze()`, so the results are built in parallel instead of by the calling thread: +23–43 %
  throughput at 24 threads in the same measurements (peak RSS about 40–50 MiB higher). Same results;
  GIL builds are unchanged.

### Fixed

- `pymecari preprocess --cache`: several processes creating the same new cache file at once could fail
  with "database is locked" (switching a new SQLite file to WAL mode does not wait for other
  connections); the setup is now retried for up to 60 s.
- `pymecari preprocess` data safety: the output, checkpoint, metadata file and `--cache` may no
  longer be the same file as the input, the user dictionary, the model or each other (symbolic and
  hard links included), so `--overwrite` cannot destroy the input. Write errors (a full disk, no
  permission) end with a message and status 1 instead of a traceback, keep the last checkpoint valid
  and close every file; the output file is now also closed on errors. SIGINT / SIGTERM stop at a record
  boundary (a second signal stops at once), so a checkpoint's record count and byte offset always
  agree. An input file that changes during a run stops it (status 1). Invalid UTF-8 in JSONL no longer
  raises a traceback (the record becomes an analysis error and the original bytes are kept), nor do
  broken CSV quoting or over-long CSV fields (status 2). Duplicate CSV column names are refused with
  JSONL output (one value was lost), as is a repeated text column. Blank lines in a CSV / TSV with
  several columns are skipped instead of stopping the run.
- `pymecari preprocess`: a second Ctrl+C / SIGTERM could, on CPython 3.13 or later, skip the handler
  that writes the last checkpoint (and, with `--workers`, the one that stops the workers at once): an
  interrupt raised at the end of a loop iteration bypassed the `except` of that function. The loops now
  run in functions of their own.
- `pymecari preprocess --resume` kept the error count of the resumed part only; it now continues
  from the checkpoint's count.
- `pymecari.reading()` / `pronunciation()` / `accent()` / `g2p()` / `analyze()` no longer raise
  `PymecariError` ("the analyzer is closed") when another thread calls `close_shared_analyzers()`
  at the moment they start; they retry with a new shared analyzer (up to 100 times, enough for a slow
  machine where creating an analyzer takes about as long as the interval between closes).

## [0.2.1] - 2026-12-18

Follows upstream Mecari commit `00416d6d72baf77b68d848cb88bb68dd93cab6fe` and the model release
`models-20261217`. C ABI version 1 (minor 4, unchanged). **Readings and accents change for some
texts** (see below); pin `pymecari==0.2.0` to keep the previous output.

### Changed

- **Output changes:** pymecari now follows upstream Mecari commit
  `00416d6d72baf77b68d848cb88bb68dd93cab6fe` (was `8c688b8`) and uses the model release
  `models-20261217` (was `models-20261212`). Upstream's commit messages name a fix for accents
  on moras that cannot carry the nucleus (`ん` / `ー` / `っ`), the removal of broken UniDic / Mozc
  dictionary entries and `いう` in the tenji model; its "Internal cleanup" commit also touches the
  number and counter-suffix code. Readings and accents change for some texts: of the 391 test
  sentences, `readings` 31, `readings_pitch` 102, `prons` 34 and `prons_pitch` 100 give a different
  output (`tests/data/golden`). Some changes are
  improvements and some are not; accuracy has not been re-evaluated. Examples: 「舞台の上手」 now
  reads かみて (was じょうず); 「鉛筆を二本ください」 reads ふたほん with `readings` / `prons` (was
  にほん; `prons_pitch` already read ふたほん; the same with the previous upstream code, so it
  comes from the models); 「東京へ行きます」 is one accent phrase (was two). To keep the 0.2.0 output, pin `pymecari==0.2.0`.
- The new models (SHA256 and sizes pinned in `pymecari.models`) are downloaded on first use; the
  old cache directory `models-20261212` is no longer read and can be deleted.
- The output matches the official CLI built from the same commit on all test sentences (4 models,
  including markup), as before. The Python API and C ABI (v1 minor 4) are unchanged.
- `patches/0005`: context updated for upstream's new Subako NLP commit (`c02a6f3`, training code
  only); the patch content is unchanged.

## [0.2.0] - 2026-12-17

Throughput, streaming and model-memory work, a command line, forced readings and user
dictionaries, and the auxiliary models. C ABI version 1 (minor 4, additions only), upstream Mecari
commit `8c688b865ea15adec1c7d8a7454d5dee6aa8ea95`, models `models-20261212`.
🚧 marks items whose verification is still partly open (see each item and `docs/PLATFORMS.md`).

### Added

- 🚧 `pymecari` command line (feat/cli-preprocess): `preprocess` (TXT / JSONL / CSV / TSV,
  order-preserving, checkpoints and `--resume`, `--on-error`), `analyze`, `download`, `info`;
  also `python -m pymecari`.
- 🚧 Examples: `examples/hf_datasets.py` (Hugging Face `Dataset.map`, several processes) and
  `examples/gradio_demo.py` (a local web demo); checked by hand on Linux, not in CI.
- 🚧 Throughput work (perf/phase0-1-baseline): C ABI v1 minor 1 adds `mecari_capi_abi_minor_version`,
  `mecari_engine_analyze` (JSON / compact JSON / pron output) and `mecari_engine_analyze_batch`
  (native threads, per-item status, cancel flag); `Analyzer.analyze_iter` (streaming),
  `reading_batch` / `pronunciation_batch` / `accent_batch` / `g2p_batch`, `PYMECARI_NUM_THREADS`.
  The existing JSON output is unchanged. Measurements: `docs/BENCHMARKS.md`.
- 🚧 Faster model loading and shared model memory (perf/mmap-init): C ABI v1 minor 2 adds
  `mecari_engine_create_ex` with `MECARI_CREATE_NO_COPY`. `Analyzer` keeps an uncompressed,
  SHA256-pinned `mecari_<name>.bin` next to the `.bin.xz` and memory-maps it (`PYMECARI_MMAP=0`
  disables); `pymecari.models.bin_path` / `ensure_model_bin`; `ModelSpec.bin_size` / `bin_sha256`.
  See `docs/ARCHITECTURE.md` (model loading) and `docs/BENCHMARKS.md`.
- 🚧 Forced readings and user dictionaries (feat/markup-constraints): C ABI v1 minor 3 adds
  `mecari_engine_analyze_markup` and `mecari_engine_analyze_markup_corpus` (upstream's mcorpus
  markup as path constraints, as `--apply_markup_constraints`). `Analyzer.analyze_with(text,
  overrides, dictionary=...)`, `ReadingOverride`, `UserDictionary` (TSV via `.load()`),
  `Analyzer.to_markup` / `analyze_markup`, and `--user-dict` for `pymecari preprocess` / `analyze`.
  The corpus output matches the official CLI byte for byte on the test sentences (compatibility
  workflow). See `docs/API.md`.
- 🚧 `pymecari preprocess --cache FILE` (feat/preprocess-cache): SQLite cache of processed texts,
  keyed by the text's SHA-256 and everything the output depends on (model SHA256, fields, options,
  user dictionary, pymecari / native versions); output is byte-identical to a run without it.
- 🚧 Auxiliary models (feat/aux-models): C ABI v1 minor 4 adds `mecari_engine_foreign_to_kana` and
  the pronunciation aligner (`mecari_pron_aligner_create` / `_destroy` / `_align` / `_to_pron`).
  `pymecari.PronAligner` (`align`, `to_pron`; `mecari_pron_aligner.bin` downloaded on first use,
  SHA256 pinned in `pymecari.models.AUX_MODELS`), `PronAlignment`, and
  `Analyzer.foreign_to_kana`. See `docs/API.md#auxiliary-models`.
- Python 3.15 and the free-threaded builds 3.13t / 3.14t / 3.15t are in the wheel install tests on all
  six platforms (the GIL stays disabled); classifiers `Python :: 3.15` and `Free Threading :: 2 - Beta`.
  3.16 pre-releases run in an informational job.
- 🚧 Docs and tooling: an API reference site (mkdocs, `mkdocs.yml`), published to
  <https://ayutaz.github.io/pymecari/> from `main`, `examples/colab_quickstart.ipynb`, a performance-regression job in `benchmark.yml`
  (`benchmarks/ab_regress.py`, baseline and candidate wheels alternately on one runner), and
  `benchmarks/soak.py` (long-running test).

### Fixed

- Wheels and the sdist now carry the license texts of the statically linked third-party code
  (`licenses/`, `THIRD_PARTY_NOTICES.md`, via `license-files`); 0.1.0 shipped only pymecari's own
  `LICENSE`. The wheel build checks that every text is present.

### Changed

- Faster inference (`patches/0006`): subako_nlp's `FeatureIndexer` remembers fingerprint → feature
  number lookups in a 2 MiB table per indexer shared by all threads (relaxed atomic 64-bit entries),
  and a miss uses a new one-step `elias_fano::Decoder::Find` (gloop) instead of `LowerBound` +
  `IteratorAt`. Output is unchanged (byte-identical on 20,000 texts, 4 models, JSON / pron, 1 and 8
  threads). Measured on WSL: single thread `prons_pitch` −31 %, `prons` −28 %; Python `analyze()`
  `prons_pitch` −28 %; native batch with 24 threads +32 %; peak RSS +5.7 MiB
  (`docs/BENCHMARKS.md`).

## [0.1.0] - 2026-12-16

First release on PyPI (six wheels and the sdist). The tag `v0.1.1` has documentation changes
only; no package was published for it.

### Added

- C ABI `mecari_capi` (ABI version 1, `native/include/pymecari/mecari_capi.h`) over the
  official Mecari C++ core, built from upstream commit
  `8c688b865ea15adec1c7d8a7454d5dee6aa8ea95` as an overlay Bazel workspace.
- ctypes binding (`pymecari._native`) that loads the shared library shipped in the wheel
  (or the one named by `PYMECARI_NATIVE_LIB`).
- `Analyzer` class and structured output (`AnalysisResult`, `Token`, `PronPart`,
  `AccentPhrase`, `ModelInfo`) with code-point and UTF-8 byte offsets into both the
  original and the normalized text.
- Module-level helpers: `reading()`, `pronunciation()`, `accent()`, `g2p()`, `analyze()`,
  `normalize()`, `split_moras()`, `count_moras()`.
- Support for the four official models of release `models-20261212`
  (`readings`, `readings_pitch`, `prons`, `prons_pitch`): automatic download,
  SHA256 verification, local cache (`PYMECARI_CACHE_DIR`) and offline mode
  (`PYMECARI_OFFLINE=1`).
- `Analyzer.analyze_batch(texts, num_threads=...)` for multi-threaded batch analysis
  (the GIL is released during native calls).
- `pymecari.phonemes`: kana-to-phoneme conversion and piper-plus style prosody symbols
  (see [docs/PIPER_PLUS.md](docs/PIPER_PLUS.md)).
- Byte-exact compatibility tests against the official `mecari_analyze_main` CLI.
- Wheel builds (`py3-none-<platform>`) for Linux, macOS and Windows on GitHub Actions.

### Changed

- Accent phrases with parts that carry no accent information in a pitch result (e.g. a word
  over upstream's 31-mora accent limit) are now *unknown* instead of heiban:
  `AccentPhrase.accent_type` is `None` when such a part comes before the nucleus (a nucleus found
  only after it is not used), and `phonemes.MoraProsody.accent_type` / `high` are `None` for
  those phrases (`accent_type: int | None`, `high: bool | None`). `to_prosody_symbols` emits no
  `[` / `]` for them. Proposed by uMecari.
- `phonemes`: `ヵ`/`ゕ`, `ヷ`, `ヸ`, `ヹ`, `ヺ` now give `k a`, `v a`, `v i`, `v e`, `v o` with the
  default table too (they produced no phonemes before; Mecari keeps them in prons).
  Proposed by uMecari.

### Fixed

- `phonemes.to_prosody_symbols`: the marks of a mora without phonemes (`ー` at the start or right
  after a pause), e.g. the `]` of a nucleus on it, were dropped; they are now placed right after
  the previous token. Proposed by uMecari.
- Windows: dictionary entries after the first one of a word were decoded from the wrong offset,
  because subako_nlp's `EntryDecoder` relied on the (unspecified) evaluation order of function
  arguments and clang-cl evaluates them right to left. Pronunciations and tags of such entries were
  wrong or dropped (e.g. `-` in `212-836-1725` or `-5度`), so Windows results differed from
  Linux / macOS. Fixed by `patches/0005-subako-nlp-entry-decoder-eval-order.patch`; Linux / macOS
  output is unchanged.

[Unreleased]: https://github.com/ayutaz/pymecari/compare/v0.6.0...develop
[0.6.0]: https://github.com/ayutaz/pymecari/compare/v0.5.1...v0.6.0
[0.5.1]: https://github.com/ayutaz/pymecari/compare/v0.5.0...v0.5.1
[0.5.0]: https://github.com/ayutaz/pymecari/compare/v0.4.0...v0.5.0
[0.4.0]: https://github.com/ayutaz/pymecari/compare/v0.3.0...v0.4.0
[0.3.0]: https://github.com/ayutaz/pymecari/compare/v0.2.1...v0.3.0
[0.2.1]: https://github.com/ayutaz/pymecari/compare/v0.2.0...v0.2.1
[0.2.0]: https://github.com/ayutaz/pymecari/compare/v0.1.0...v0.2.0
[0.1.0]: https://github.com/ayutaz/pymecari/releases/tag/v0.1.0
