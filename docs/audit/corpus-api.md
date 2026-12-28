# Corpus and upstream tool audit

This audit compares the checked-out pymecari source with Google Mecari at
`e6e47b6bf48fe26dff37d8eb224374674626a676` (the upstream `HEAD` observed on
2026-12-24). The repository submodule is still pinned to
`e6e47b6bf48fe26dff37d8eb224374674626a676`; the candidate still requires the
native build and installed-wheel checks recorded in the release ledger. This
document records source semantics and API gaps. It does not claim that an
upstream executable or model has passed compatibility checks.

## Upstream `mecari_analyze_main`

The implementation is `mecari/mecari_analyze_main.cc`. Its flags and actual
meaning are:

| Flag | Upstream source semantics | Current pymecari state |
| --- | --- | --- |
| `--model` | Model file passed to `LoadJapaneseAnalyzer`. | `Analyzer(model=...)` and `--model/--model-path` cover model selection for the Python binding. |
| `--input` | One file or stdin. Plain input is one sentence per line; corpus input is read as a training corpus. | `pymecari preprocess` reads text/JSONL/CSV/TSV/Parquet/Arrow; `pymecari analyze` reads arguments or stdin lines. Use `pymecari corpus` for plain or mcorpus files. |
| `--input_format=plain` | Every non-empty line is analyzed as text by `ProcessLine`. | `pymecari corpus --input-format plain` streams lines through `Analyzer.analyze_options`; empty lines are skipped. |
| `--input_format=corpus` | `io::LoadTrainingCorpusFromFile` parses mcorpus or LTSV by suffix, then `ProcessCorpus` either detokenizes each sentence or applies markup constraints. | `pymecari corpus --input-format corpus` selects LTSV for `.ltsv` and otherwise reads mcorpus lines. |
| `--input_format=detect` | `CorpusFormatFromFlags("input", path, "detect")` selects corpus from the filename; if it cannot, the input is treated as plain. | `pymecari corpus --input-format detect` selects mcorpus for `.mcorpus`, LTSV for `.ltsv`, otherwise plain; stdin defaults to plain. |
| `--output_format=ltsv` | Writes each token with `ToLTSV(token, kLTSVCorpusSentenceFlags)`, then a blank line per sentence. | `Analyzer.analyze_options(..., output_format="ltsv")` serializes one bounded sentence. |
| `--output_format=mcorpus` | Writes one sentence with `SerializeMcorpusLine`. | `Analyzer.analyze_options(..., output_format="mcorpus")` serializes one bounded sentence; `Analyzer.to_markup()` remains input markup construction. |
| `--normalize_input=true` | `ProcessLine` calls `NormalizeAndRewrite(line)` before `Analyze`; corpus constraints use `NormalizeSentence` when needed. | `Analyzer.analyze_options(..., normalize_input=...)` exposes the flag; `Analyzer.analyze()` keeps its existing normalized default. |
| `--predict_accents=true` | Calls `PredictAccents` after `Analyze`; false leaves the analyzer result without prediction. | `Analyzer.analyze_options(..., predict_accents=...)` exposes the flag; `Analyzer.analyze()` keeps its existing default. |
| `--apply_markup_constraints=false` | Only meaningful for corpus input. With true, `ProcessLineWithMarkupConstraints` preserves annotated paths and predicts the rest. | `Analyzer.analyze_options(..., input_format="corpus", apply_markup_constraints=...)` and the existing one-line markup APIs expose the bounded path. |
| `--ignore_markup_pitch_accent=false` | Removes accent annotations before constrained analysis, then predicts accents; otherwise oracle accents are retained. | `Analyzer.analyze_options(..., ignore_markup_pitch_accent=...)` and `Analyzer.analyze_markup(..., ignore_accent=True)` expose the bounded behavior. |

`detect` is path-based in the official tool. It is not an independent corpus
syntax: `mecari/corpus_format_flag.cc` accepts `mcorpus` and `ltsv`, and
`mecari/io.cc` loads a `.mcorpus` with `LoadMcorpus` and all other recognized
training corpus files with `LoadTrainingCorpusFromLTSV`.

The upstream plain pipeline is explicitly ordered as
`NormalizeAndRewrite -> Analyze -> PredictAccents (when enabled) ->
PopulateAnalyzerResult` (`ProcessLine`). The corpus constrained pipeline is
`LoadTrainingCorpusFromFile -> NormalizeSentence/RemoveAccentMarkup (when
requested) -> Analyze(AnnotatedSentence) -> PredictAccents (when enabled) ->
PopulateAnalyzerResult(..., use_oracle_accent)`. These are distinct from the
current binding's JSON path and must not be approximated by parsing the output
of `Analyzer.analyze()`.

## Current public surface and semantic gaps

The relevant current files are `src/pymecari/analyzer.py`,
`src/pymecari/cli.py`, `native/src/engine.cc`, and
`native/include/pymecari/mecari_capi.h`.

* `Analyzer.analyze(text)` returns structured JSON-derived results and always
  uses the normalizing engine path. `analyze_batch` and `analyze_iter` preserve
  input order, but accept text strings only.
* `Analyzer.analyze_options` is the explicit single-sentence API. It accepts plain or
  mcorpus input, all four upstream semantic flags, and JSON, compact JSON,
  pronunciation, mcorpus, or LTSV output. `Analyzer.analyze()` remains the
  backwards-compatible default path.
* `NativeEngine.analyze_corpus(text, format)` supports `mcorpus` and `ltsv`,
  but only for one plain text line. `Engine::AnalyzeCorpus` hard-codes
  normalization and accent prediction and does not parse a corpus line.
* `mecari_engine_analyze_ex` provides the bounded C ABI operation at minor
  version 6. `input_format=detect` remains rejected at this layer because file
  suffixes are not available.
* The CLI's `analyze` subcommand emits JSONL only. The `corpus` subcommand
  streams LTSV blocks and nonempty plain or `.mcorpus` lines through
  the explicit options API and supports JSON, pronunciation, mcorpus and LTSV
  output. `preprocess` remains the dataset-oriented command.

The CLI preserves the upstream sentence terminators for LTSV and mcorpus
output. LTSV input uses the pinned upstream
`io::LoadTrainingCorpusFromLTSVString` parser through the ABI's
`MECARI_INPUT_LTSV` value. The CLI buffers one bounded sentence block at a
time, ending at a blank line or `eos:true`, and passes each block to the native
parser. The in-memory API rejects blocks containing more than one sentence so
output remains unambiguous. See
[reference results](cli-parity.md) for the independently checked cases.

## Compatible API direction

The implemented ABI extension is a new minor-version entry point, leaving all
existing symbols unchanged:

```c
int mecari_engine_analyze_ex(const MecariEngine *engine,
                             const char *text, size_t text_len,
                             int input_format, int output_format,
                             uint32_t flags, char **out, size_t *out_len,
                             char **err_msg);
```

The following options apply to one sentence in memory.

* input: `PLAIN`, `CORPUS` (mcorpus) and `LTSV` (minor 9, LTSV or mcorpus output only). A
  separate `DETECT` value is not useful without a path and should stay in the
  Python/CLI layer;
* output: existing JSON/compact/pron plus `MCORPUS` and `LTSV` serialization;
* flags: `NORMALIZE_INPUT`, `PREDICT_ACCENTS`, `APPLY_MARKUP_CONSTRAINTS`, and
  `IGNORE_MARKUP_PITCH_ACCENT`.

The implementation shares the upstream `ProcessLine` and
`ProcessLineWithMarkupConstraints` ordering, return `MECARI_INVALID_ARGUMENT`
for unsupported combinations, and keep offsets explicitly defined in the
existing UTF-8-byte/code-point contract. A second entry point for a whole file
would duplicate streaming, error, and ordering policy already owned by the
Python CLI. The Python API accepts one sentence per call.

The Python layer now exposes these choices as
`Analyzer.analyze_options(input_format={"plain", "corpus", "ltsv"}, ...)`.
Existing `Analyzer.analyze()` defaults remain unchanged.
`--input_format=detect` should remain a CLI path/suffix feature and must not
silently reinterpret arbitrary text. A corpus preprocessor needs bounded
reader/writer queues, sentence-level error records, input order, and checkpoint
settings that include the corpus format and all four semantic flags.

## Upstream training, conversion, inspection, and evaluation tools

These are source targets at the audited upstream revision. They are not
currently built into the pymecari wheel; `scripts/build_native.py --with-cli`
only builds `//mecari:mecari_analyze_main`.

| Bazel target | Direction and relevant inputs/outputs | Current status in pymecari |
| --- | --- | --- |
| `//mecari:mecari_train_main` | LTSV training/test corpora and dictionary globs -> a trained Mecari model prefix. `--pron_type` supports `prons`, `readings`, `tenji`; can train path and pitch models, lexical accents, foreign-to-kana, and static lookup caches. | Source exists upstream only. No Python wrapper or wheel target; training is outside runtime API. Audit/reproduction instructions are needed if this remains P1 tooling. |
| `//mecari:japanese_build_base_model_main` | LTSV dictionary plus auxiliary resources -> standalone `JapaneseModelBaseData` FlatBuffer. `--pron_type` selects output type. | Not exposed or shipped. Useful for model-build research, not a runtime API. |
| `//mecari/tools:quantize_model_main` | Existing Mecari model FlatBuffer -> model with feature indexers quantized to `fixed8` or `fixed16`; both node and pitch scorers are processed when present. | Not exposed. Must not be presented as supported unless the quantized output passes verifier, inference parity, and size/memory tests. |
| `//mecari/tools:prune_model_weights_main` | Existing model FlatBuffer -> pruned model. `--keep` and `--ja_pitch_accents_keep` are weight retention ratios. | Not exposed. Requires quality/performance evidence; no default model mutation is justified. |
| `//mecari:mecari_evaluate_main` | Oracle corpus + predicted corpus -> evaluation metrics, optional diff/error corpora. | Not exposed. The Python project has no equivalent independent oracle evaluator. |
| `//mecari/tools:fixup_corpus_prons_main` | LTSV/mcorpus glob -> fixed LTSV/mcorpus; repairs non-Hiragana and yōon/elongation pron tokenization, optionally inserts spaces or strips summaries. | Not exposed. Could be a developer command only if a reproducible corpus tool is explicitly scoped. |
| `//mecari/tools:split_ltsv_corpus_train_test_main` | LTSV corpus -> deterministic train/test LTSV split using ratio and random seed. | Not exposed. No effect on installed inference package. |
| `//mecari/tools:find_annotation_inserted_main` | Corpus plus model -> dictionary-like LTSV of annotation-inserted entries; optional normalization/resegmentation. | Not exposed; intended for corpus/model development. |
| `//mecari/tools:make_diff_corpus_main` | Two corpus files -> mcorpus containing sentence/token differences (bounded by `--max_diffs`). | Not exposed; evaluation support tool. |
| `//mecari/importers:make_mecab_unidic_model_main` | MeCab-UniDic directory and LTSV dictionaries -> Mecari MeCab model FlatBuffer. | Not exposed; imports external dictionary data and should not become a core dependency. |
| `//mecari/importers:resegment_corpus_main` | Corpus + base model -> resegmented LTSV/mcorpus and `.ltsv.failed` rows; supports normalization and failure policy. | Not exposed. Its failure artifact is relevant to future corpus recovery design. |
| `//mecari/foreign_script/foreign_to_kana/tools:train_and_eval_main` | surface/romaji TSV -> foreign-to-kana FlatBuffer plus metrics and train/test error TSVs; optional prune and fixed8/fixed16 quantization. | Not exposed. Runtime `Analyzer.foreign_to_kana` only consumes released auxiliary data. |
| `//mecari/foreign_script/foreign_to_kana/tools:debug_lattice_main` | foreign-to-kana model + one surface word -> normalized input, lattice nodes, scores, and fired features. | Not exposed. Debug output should not be added to normal inference without an explicit bounded diagnostics API. |
| `//mecari/foreign_script/foreign_to_kana/tools:analyze_features_main` | foreign-to-kana model + aligned TSV -> feature fire/non-zero-weight counts. | Not exposed; model research tool. |

The upstream build also contains lower-level dictionary, corpus import, and
feature targets. Their presence in the source tree is not evidence that a
released Mecari model can be regenerated: training data, external dictionaries,
resource files, and licenses are separate inputs.

## Recommended 0.5 classification

* **Existing and verified:** one-line plain analysis, one-line mcorpus markup
  constraints, LTSV block input and LTSV/mcorpus serialization, structured JSON analysis,
  and the explicit `Analyzer.analyze_options` flags (subject to the model/ABI
  tests already recorded elsewhere).
* **Remaining P1 implementation candidate:** a bounded Python corpus iterator
  and file-level recovery policy using the official formats. The one-line
  options API has compatibility tests against `mecari_analyze_main` for plain
  and corpus inputs.
* **P1 audit/tooling only unless a concrete user workflow is approved:** model
  training, dictionary import, prune, quantize, corpus repair/splitting,
  foreign-to-kana training, lattice debugging, and evaluator wrappers. These
  tools need upstream build targets and data inputs that are not part of the
  installed binding.
* **Do not claim:** full upstream CLI parity, `detect` parity for corpus files,
  training/quantization support, or model-inspection support based solely on
  source inventory.

## Reproduction commands

```text
git -C third_party/mecari rev-parse HEAD
git -C third_party/mecari show e6e47b6bf48fe26dff37d8eb224374674626a676:mecari/mecari_analyze_main.cc
git -C third_party/mecari show e6e47b6bf48fe26dff37d8eb224374674626a676:mecari/io.cc
git -C third_party/mecari show e6e47b6bf48fe26dff37d8eb224374674626a676:mecari/tools/BUILD
python scripts/build_native.py --with-cli --test
```

### Tool boundary check at `da69a3b`

Checked the 15 Bazel labels above against the pinned upstream BUILD files.
The two model transformation binaries are in `//mecari/tools`. Build developer
tools in a separate upstream checkout with its Bazel and Clang configuration.
Use only licensed local dictionary or corpus inputs. Validate transformed
models separately before using them for inference. No training data, trainer,
model editor or oracle evaluator is part of a wheel. The installed entry
points cover inference, diagnostics and corpus conversion. The command
matrix in [CLI parity](cli-parity.md) exercises the analyzer reference.
Source inventory alone establishes no runtime test result for the other
upstream binaries.
