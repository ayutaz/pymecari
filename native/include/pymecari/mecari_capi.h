/*
 * Copyright 2026 pymecari authors.
 *
 * Licensed under the Apache License, Version 2.0 (the "License");
 * you may not use this file except in compliance with the License.
 * You may obtain a copy of the License at
 *
 *     http://www.apache.org/licenses/LICENSE-2.0
 *
 * Unless required by applicable law or agreed to in writing, software
 * distributed under the License is distributed on an "AS IS" BASIS,
 * WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
 * See the License for the specific language governing permissions and
 * limitations under the License.
 */

/*
 * mecari_capi: a small, stable C ABI over the official Mecari C++ core.
 *
 * This header is the contract between the native library and every language
 * binding (Python/ctypes today; Rust, Go, C#/Unity later). Rules:
 *
 *  - Plain C99, no C++ types cross the boundary. No exceptions cross it either
 *    (the core is built with -fno-exceptions).
 *  - All text is UTF-8 with an explicit byte length. Embedded NUL is allowed in
 *    inputs. Outputs are NUL-terminated *and* come with a byte length.
 *  - Every function returning `int` returns a status code (MECARI_OK == 0, the
 *    other values mirror absl::StatusCode). On failure `*err_msg` (if the
 *    pointer is non-NULL) receives a heap string the caller must release with
 *    mecari_free(). On success `*err_msg` is set to NULL.
 *  - Every buffer the library hands out is released with mecari_free().
 *  - A MecariEngine is immutable after creation. All `const MecariEngine*`
 *    functions are safe to call concurrently from many threads.
 *    mecari_engine_destroy() must not race with any other call on that engine.
 *  - No function writes to stdout/stderr or aborts on bad input.
 */
#ifndef PYMECARI_MECARI_CAPI_H_
#define PYMECARI_MECARI_CAPI_H_

#include <stddef.h>
#include <stdint.h>

#if defined(_WIN32)
#if defined(MECARI_CAPI_BUILD)
#define MECARI_CAPI_EXPORT __declspec(dllexport)
#else
#define MECARI_CAPI_EXPORT __declspec(dllimport)
#endif
#else
#define MECARI_CAPI_EXPORT __attribute__((visibility("default")))
#endif

#ifdef __cplusplus
extern "C" {
#endif

/* Bumped on any incompatible change of this header or of the JSON schema. */
#define MECARI_CAPI_ABI_VERSION 1

/* Status codes (same numeric values as absl::StatusCode). */
#define MECARI_OK 0
#define MECARI_CANCELLED 1
#define MECARI_UNKNOWN 2
#define MECARI_INVALID_ARGUMENT 3
#define MECARI_NOT_FOUND 5
#define MECARI_FAILED_PRECONDITION 9
#define MECARI_OUT_OF_RANGE 11
#define MECARI_UNIMPLEMENTED 12
#define MECARI_INTERNAL 13
#define MECARI_RESOURCE_EXHAUSTED 8

typedef struct MecariEngine MecariEngine;

/* Returns MECARI_CAPI_ABI_VERSION of the loaded library. */
MECARI_CAPI_EXPORT uint32_t mecari_capi_abi_version(void);

/*
 * Returns a static NUL-terminated JSON object describing the build, e.g.
 * {"abi_version":1,"pymecari_native_version":"0.1.0",
 *  "upstream_commit":"8c688b8...","compiler":"clang 19.1.0"}
 * The pointer is owned by the library; do NOT free it.
 */
MECARI_CAPI_EXPORT const char* mecari_build_info(void);

/*
 * Creates an engine from model bytes. `data` may be XZ-compressed
 * (`*.bin.xz`, detected by magic) or a raw FlatBuffer (`*.bin`). The bytes are
 * copied; the caller may free `data` after the call returns.
 *
 * `max_decompressed_bytes` bounds XZ output (0 = library default, 512 MiB).
 * The XZ decoder memory limit is fixed at 256 MiB.
 * The FlatBuffer is verified (flatbuffers::Verifier) before use; truncated,
 * non-FlatBuffer, unknown-identifier and structurally broken models return
 * MECARI_INVALID_ARGUMENT, and XZ integrity-check (CRC) failures are reported
 * the same way. The Verifier only checks the FlatBuffer structure: the encoded
 * dictionaries inside a structurally valid buffer are not validated, so a
 * deliberately or randomly modified *raw* FlatBuffer can crash the process.
 * Only load trusted models (prefer `*.bin.xz`, whose CRC catches accidental
 * corruption, and check the published SHA-256).
 */
MECARI_CAPI_EXPORT int mecari_engine_create(const uint8_t* data, size_t len,
                                            uint64_t max_decompressed_bytes,
                                            MecariEngine** out_engine,
                                            char** err_msg);

/* Destroys an engine. NULL is a no-op. */
MECARI_CAPI_EXPORT void mecari_engine_destroy(MecariEngine* engine);

/*
 * Writes a JSON object describing the loaded model:
 * {"has_pitch_accent":true,"pron_type":"readings"|"prons"|"tenji"|"unknown",
 *  "model_kind":"linear_accent"|"linear_pron_only"}
 */
MECARI_CAPI_EXPORT int mecari_engine_info_json(const MecariEngine* engine,
                                               char** out_json,
                                               size_t* out_len,
                                               char** err_msg);

/*
 * Normalizes and analyzes `text` (exactly the web demo pipeline:
 * NormalizeAndRewrite -> Analyze -> PredictAccents (pitch models only) ->
 * token extraction mapped back onto the original text), but without the
 * debug lattice / visualization JSON. Output JSON schema (abi v1):
 *
 * {
 *   "normalized_text": str,
 *   "has_normalization_changes": bool,
 *   "has_pitch_accent": bool,
 *   "trailing_whitespace": str,
 *   "tokens": [
 *     {
 *       "surface": str,             // slice of the ORIGINAL input
 *       "normalized_surface": str,  // slice of normalized_text
 *       "leading_whitespace": str,  // original text between previous token and this
 *       "orig_byte_begin": int, "orig_byte_end": int,   // UTF-8 byte offsets
 *       "norm_byte_begin": int, "norm_byte_end": int,   // UTF-8 byte offsets
 *       "is_semiotic": bool,        // numbers, dates, ... (semiotic class)
 *       "semiotic_type": str|null,  // e.g. "CARDINAL" when available, else null
 *       "pron_parts": [
 *         {
 *           "pron": str,            // hiragana for every model: readings models
 *                                   // give readings (とうきょう, は, を), prons
 *                                   // models pronunciations (とーきょー, わ, お)
 *           "is_special": bool,     // "∅", "*", "sil", "sil-s/m/l" special prons
 *           "is_foreign_script": bool,
 *           "has_accent": bool,     // false for models without pitch accent
 *           "phrase_start": bool,   // accent phrase starts at this part
 *           "accent_type": int      // accent nucleus position in moras WITHIN
 *                                   // THIS PART (1-based); 0 = no nucleus in
 *                                   // this part. A phrase's nucleus is the
 *                                   // mora offset of the part in the phrase +
 *                                   // accent_type (e.g. いき^0 まし>1 た>0 ->
 *                                   // いきま\した, nucleus 3). 0 when has_accent
 *                                   // is false.
 *         }
 *       ]
 *     }
 *   ]
 * }
 *
 * Strings are JSON-escaped (\uXXXX only for control chars; other code points
 * are emitted as raw UTF-8). Invalid UTF-8 input returns
 * MECARI_INVALID_ARGUMENT.
 */
MECARI_CAPI_EXPORT int mecari_engine_analyze_json(const MecariEngine* engine,
                                                  const char* text,
                                                  size_t text_len,
                                                  char** out_json,
                                                  size_t* out_len,
                                                  char** err_msg);

/*
 * Runs the exact pipeline of the official `mecari_analyze_main` CLI for one
 * plain-text line (NormalizeAndRewrite -> Analyze -> PredictAccents ->
 * PopulateAnalyzerResult) and serializes the AnnotatedSentence the same way the
 * CLI does for `output_format` = "mcorpus" or "ltsv". Used for byte-exact
 * compatibility tests against the official CLI.
 */
MECARI_CAPI_EXPORT int mecari_engine_analyze_corpus(const MecariEngine* engine,
                                                    const char* text,
                                                    size_t text_len,
                                                    const char* output_format,
                                                    char** out,
                                                    size_t* out_len,
                                                    char** err_msg);

/* ------------------------------------------------------------------------
 * Additions in ABI v1, minor version 1 (functions only; nothing above
 * changed). A binding must check mecari_capi_abi_minor_version() >= 1 (the
 * symbol is missing in older libraries) before calling them.
 * ------------------------------------------------------------------------ */

/* Minor version of the C ABI: bumped when functions are added compatibly. */
#define MECARI_CAPI_ABI_MINOR_VERSION 12

/* Returns MECARI_CAPI_ABI_MINOR_VERSION of the loaded library. */
MECARI_CAPI_EXPORT uint32_t mecari_capi_abi_minor_version(void);

/*
 * Output formats of mecari_engine_analyze() / mecari_engine_analyze_batch().
 *
 * MECARI_OUTPUT_JSON: exactly the mecari_engine_analyze_json() JSON above.
 *
 * MECARI_OUTPUT_COMPACT_JSON: the same analysis as nested JSON arrays (no
 * keys), with code point offsets and moras precomputed:
 *   [normalized_text, flags, trailing_whitespace, [token, ...]]
 *     flags: bit 0 has_normalization_changes, bit 1 has_pitch_accent
 *   token = [surface, normalized_surface, leading_whitespace,
 *            orig_byte_begin, orig_byte_end, norm_byte_begin, norm_byte_end,
 *            orig_char_begin, orig_char_end, norm_char_begin, norm_char_end,
 *            is_semiotic (0|1), semiotic_type (str|null), [part, ...]]
 *     *_char_* are code point (not UTF-16, not byte) offsets.
 *   part = [pron, flags, accent_type, [mora, ...]]
 *     flags: bit 0 is_special, bit 1 is_foreign_script, bit 2 has_accent,
 *            bit 3 phrase_start
 *     moras: mecari_split_moras_json(pron), or [] when the part is special or
 *            pron is empty.
 *
 * MECARI_OUTPUT_PARTS_JSON (minor 10): [normalized_text, flags, [part, ...]].
 * The flags and parts follow COMPACT_JSON above. Parts follow input order
 * across all tokens. No surface forms, offsets or token boundaries are sent.
 *
 * MECARI_OUTPUT_PRON: plain UTF-8 text (not JSON): the concatenation of the
 * `pron` of every non-special part of every token, i.e. the reading
 * (readings models) or pronunciation (prons models) of the whole text.
 */
#define MECARI_OUTPUT_JSON 0
#define MECARI_OUTPUT_COMPACT_JSON 1
#define MECARI_OUTPUT_PRON 2
#define MECARI_OUTPUT_MCORPUS 3
#define MECARI_OUTPUT_LTSV 4
#define MECARI_OUTPUT_PARTS_JSON 5

#define MECARI_INPUT_PLAIN 0
#define MECARI_INPUT_CORPUS 1
#define MECARI_INPUT_DETECT 2
/* Minor 9. One LTSV sentence, with LTSV or mcorpus output. */
#define MECARI_INPUT_LTSV 3
#define MECARI_ANALYZE_NORMALIZE_INPUT (1u << 0)
#define MECARI_ANALYZE_PREDICT_ACCENTS (1u << 1)
#define MECARI_ANALYZE_APPLY_MARKUP_CONSTRAINTS (1u << 2)
#define MECARI_ANALYZE_IGNORE_MARKUP_PITCH_ACCENT (1u << 3)

/*
 * Same as mecari_engine_analyze_json() with a selectable output format. The
 * analysis is identical for every format; only the serialization differs.
 * Input text is limited to INT32_MAX UTF-8 bytes. Unknown `output_format`
 * returns MECARI_INVALID_ARGUMENT.
 */
MECARI_CAPI_EXPORT int mecari_engine_analyze(const MecariEngine* engine,
                                             const char* text, size_t text_len,
                                             int output_format, char** out,
                                             size_t* out_len, char** err_msg);

/* ------------------------------------------------------------------------
 * Addition in ABI v1, minor version 6: explicit upstream analysis options.
 * ------------------------------------------------------------------------ */
/* Analyze one plain-text line or one mcorpus sentence with explicit options.
 * MECARI_INPUT_DETECT is rejected at this in-memory ABI boundary. */
MECARI_CAPI_EXPORT int mecari_engine_analyze_ex(
    const MecariEngine* engine, const char* text, size_t text_len,
    int input_format, int output_format, uint32_t flags, char** out,
    size_t* out_len, char** err_msg);

/* MECARI_INPUT_LTSV was added in ABI v1, minor version 9. It accepts one
 * complete LTSV sentence block in the bounded in-memory API. The CLI splits
 * a file at blank lines and EOS records before calling this entry point. */

/*
 * Addition in ABI v1, minor version 7. Run an explicitly requested bounded
 * diagnostics pass. The result is JSON with normalized_text,
 * has_normalization_changes, and upstream diagnostic sections/messages. It
 * does not expose scores, probabilities, or N-best candidates. A zero limit
 * uses the native 1 MiB default; the maximum is 16 MiB.
 */
MECARI_CAPI_EXPORT int mecari_engine_analyze_diagnostics(
    const MecariEngine* engine, const char* text, size_t text_len,
    uint64_t max_output_bytes, char** out_json, size_t* out_len,
    char** err_msg);

/* Atomically set a caller-owned batch cancellation flag.  NULL is a no-op.
 * This helper lets bindings update the flag without racing the native batch
 * worker's atomic load. */
MECARI_CAPI_EXPORT void mecari_cancel_flag_store(int32_t* cancel_flag,
                                                 int32_t value);

/* Result of mecari_engine_analyze_batch(); owned by the caller. */
typedef struct MecariBatch MecariBatch;

/*
 * Analyzes `n` texts (texts[i] has text_lens[i] bytes; texts[i] may be NULL
 * only when text_lens[i] == 0) on up to `num_threads` native threads of
 * this call (0 = number of hardware threads; never more than `n`; 1 = only
 * the calling thread). The threads are created and joined inside the call;
 * nothing keeps running after it returns. Results are in input order.
 * Each input is limited to INT32_MAX UTF-8 bytes (the maximum coordinate size
 * accepted by the upstream ICU/edit and alignment APIs), and `n` is limited
 * to 2^20 items. Larger values are rejected before caller-owned buffers are
 * read or result metadata is allocated.
 *
 * Per-item failures (e.g. invalid UTF-8) do not fail the call: they are
 * reported per item (see mecari_batch_view). The call itself fails only for
 * bad arguments or when out of memory.
 *
 * `cancel_flag` (optional): another thread may set *cancel_flag to non-zero
 * (with an atomic store, e.g. a 32-bit aligned int written once) to stop
 * early; items that have not started then get MECARI_CANCELLED. Items
 * already running finish normally.
 *
 * Thread-safety: like every `const MecariEngine*` function, it may run
 * concurrently with other calls on the same engine, but not with
 * mecari_engine_destroy().
 */
MECARI_CAPI_EXPORT int mecari_engine_analyze_batch(
    const MecariEngine* engine, const char* const* texts,
    const size_t* text_lens, size_t n, int output_format, uint32_t num_threads,
    const int32_t* cancel_flag, MecariBatch** out_batch, char** err_msg);

/*
 * Views into a batch result, valid until mecari_batch_destroy(batch):
 * statuses[i] is the status code of item i (MECARI_OK or an error code);
 * item i is the byte range data[offsets[i], offsets[i + 1]) (offsets has
 * n + 1 entries): the output in the requested format when statuses[i] is
 * MECARI_OK, otherwise the UTF-8 error message. `data` is not NUL-terminated
 * per item. Any output pointer may be NULL. Returns the number of items
 * (0 for a NULL batch).
 */
MECARI_CAPI_EXPORT size_t mecari_batch_view(const MecariBatch* batch,
                                            const int32_t** statuses,
                                            const uint64_t** offsets,
                                            const char** data,
                                            size_t* data_len);

/* Releases a batch result. NULL is a no-op. Not mecari_free(). */
MECARI_CAPI_EXPORT void mecari_batch_destroy(MecariBatch* batch);

/* ------------------------------------------------------------------------
 * Additions in ABI v1, minor version 2.
 * ------------------------------------------------------------------------ */

/*
 * Flag for mecari_engine_create_ex(): the library may use the model bytes in
 * place instead of copying them. It does so only for a raw (uncompressed)
 * FlatBuffer whose address is 16-byte aligned (e.g. a read-only or
 * copy-on-write memory mapping of a `.bin` file); XZ input is always
 * decompressed into memory owned by the engine. When set, the caller must keep
 * the bytes alive and unchanged until mecari_engine_destroy() returns.
 * Several engines (or processes mapping the same file) can then share one
 * copy of the model in memory.
 */
#define MECARI_CREATE_NO_COPY 1u

/*
 * mecari_engine_create() with flags (MECARI_CREATE_*; unknown bits return
 * MECARI_INVALID_ARGUMENT). With flags == 0 it is mecari_engine_create().
 * Raw FlatBuffers get the same Verifier checks as XZ models, but have no
 * CRC: verify the file (e.g. its SHA-256) before passing it here.
 */
MECARI_CAPI_EXPORT int mecari_engine_create_ex(const uint8_t* data, size_t len,
                                               uint64_t max_decompressed_bytes,
                                               uint32_t flags,
                                               MecariEngine** out_engine,
                                               char** err_msg);

/* ------------------------------------------------------------------------
 * Additions in ABI v1, minor version 3.
 * ------------------------------------------------------------------------ */

/*
 * Analysis with annotation constraints. `markup` is one line of Mecari's
 * mcorpus markup (third_party/mecari/mecari/mcorpus/README.md): the text with
 * pronunciations in `{...}` (or pronunciations and pitch accents in `(...)`)
 * after the span they apply to, e.g. "今日{こんにち}は{わ}". Annotated spans
 * are path constraints: the analysis keeps them and analyzes the rest of the
 * sentence (unannotated text included) around them. Accents are predicted
 * where the markup has none. The constraints are those of
 *   mecari_analyze_main --input_format=corpus --apply_markup_constraints
 * (with --normalize_input --predict_accents, the CLI defaults).
 *
 * Output is that of mecari_engine_analyze() for the text of the markup (the
 * markup with annotations and escapes removed): offsets refer to that text.
 * Errors (MECARI_INVALID_ARGUMENT): invalid UTF-8, CR or LF in the markup,
 * markup syntax errors, an unknown output_format or unknown flag bits, and
 * markup whose annotated spans normalize differently from the whole text
 * (e.g. "ｶ[ﾞ]{...}": half-width kana and its voicing mark are combined by
 * normalization).
 */
#define MECARI_MARKUP_IGNORE_ACCENT 1u /* --ignore_markup_pitch_accent */

MECARI_CAPI_EXPORT int mecari_engine_analyze_markup(
    const MecariEngine* engine, const char* markup, size_t markup_len,
    int output_format, uint32_t flags, char** out, size_t* out_len,
    char** err_msg);

/*
 * The official CLI's output for the same markup, byte for byte, for
 * `output_format` = "mcorpus" or "ltsv" (NULL means "mcorpus"). Like the CLI,
 * this keeps text outside any annotation as a literal token that is NOT
 * analyzed (pronunciation "*"); it equals mecari_engine_analyze_markup() when
 * every span is annotated (as in the markup the Python binding's
 * Analyzer.analyze_with() builds). Used for compatibility tests against the
 * official CLI.
 */
MECARI_CAPI_EXPORT int mecari_engine_analyze_markup_corpus(
    const MecariEngine* engine, const char* markup, size_t markup_len,
    const char* output_format, uint32_t flags, char** out, size_t* out_len,
    char** err_msg);

/* ------------------------------------------------------------------------
 * Additions in ABI v1, minor version 4: auxiliary models.
 * ------------------------------------------------------------------------ */

/*
 * Upstream's foreign_to_kana model (Latin script to kana, e.g. "emperor" ->
 * "えんぺらー"), as embedded in the analysis model (every released model but
 * tenji). Converts each space/tab-delimited word of `text` and returns a JSON
 * array of {"surface": "...", "pron": "..." | null} in word order (pron is
 * null when the model finds no conversion for the word). The analysis itself
 * already uses this model for foreign words; this exposes it on its own.
 * MECARI_NOT_FOUND when the model has no embedded data. Thread-safe like
 * mecari_engine_analyze(); the converter is built on the first call.
 */
MECARI_CAPI_EXPORT int mecari_engine_foreign_to_kana(const MecariEngine* engine,
                                                     const char* text,
                                                     size_t text_len,
                                                     char** out_json,
                                                     size_t* out_len,
                                                     char** err_msg);

/*
 * Upstream's pronunciation aligner (mecari_pron_aligner.bin from the model
 * release; see third_party/mecari/mecari/pron_converter/README.md): aligns a
 * surface with its reading or pronunciation character by character, and
 * converts a reading to a pronunciation using the spelling (武井/たけい ->
 * たけい, not たけー). Separate from MecariEngine; immutable after creation and
 * safe to use from several threads at once. The FlatBuffers Verifier checks the
 * data; there is no CRC, so verify the file (SHA-256) before passing it here.
 */
typedef struct MecariPronAligner MecariPronAligner;

/* `data`: the raw .bin (or XZ). flags: 0 or MECARI_CREATE_NO_COPY (same
 * contract as mecari_engine_create_ex). Destroy with
 * mecari_pron_aligner_destroy(). */
MECARI_CAPI_EXPORT int mecari_pron_aligner_create(const uint8_t* data,
                                                  size_t len, uint32_t flags,
                                                  MecariPronAligner** out,
                                                  char** err_msg);

/* NULL is allowed. */
MECARI_CAPI_EXPORT void mecari_pron_aligner_destroy(MecariPronAligner* aligner);

#define MECARI_ALIGN_ROBUST 1u /* GetRobustPronAlignment */

/*
 * Alignment of `surface` (e.g. "東京") and `pron` (a hiragana reading or
 * pronunciation, e.g. "とうきょう") as JSON:
 *   {"cost": <unsigned int> | null, "alignment": [["東","とう"],["京","きょう"]]}
 * "cost" is null when no alignment is found; "alignment" is then the whole
 * input as one pair. MECARI_ALIGN_ROBUST predicts characters the data does
 * not know from their neighbours (upstream GetRobustPronAlignment). A pron
 * part that starts with "ー" marks a doubtful pronunciation (e.g. 武井 /
 * たけー -> [井, ー]).
 */
MECARI_CAPI_EXPORT int mecari_pron_aligner_align(
    const MecariPronAligner* aligner, const char* surface, size_t surface_len,
    const char* pron, size_t pron_len, uint32_t flags, char** out_json,
    size_t* out_len, char** err_msg);

#define MECARI_TO_PRON_TENJI 1u /* ToPronConversionOptions::kForTenji */

/*
 * Reading (hiragana) to pronunciation, guided by the spelling: upstream
 * japanese_pron_converter::ToPron(data, surface, reading). Default mode is
 * for standard-Japanese TTS; MECARI_TO_PRON_TENJI uses the braille rules.
 */
MECARI_CAPI_EXPORT int mecari_pron_aligner_to_pron(
    const MecariPronAligner* aligner, const char* surface, size_t surface_len,
    const char* reading, size_t reading_len, uint32_t flags, char** out,
    size_t* out_len, char** err_msg);

/* Mecari input normalization (NormalizeAndRewrite). */
MECARI_CAPI_EXPORT int mecari_normalize(const char* text, size_t text_len,
                                        int for_braille, char** out,
                                        size_t* out_len, char** err_msg);

/* ------------------------------------------------------------------------
 * Additions in ABI v1, minor version 5: Google Tenji conversion.
 * ------------------------------------------------------------------------
 *
 * Tenji conversion results are JSON objects of the following form:
 *   {"output": "...",
 *    "edits": [{"has_change": bool, "source_index": uint32,
 *               "old_length": uint32, "destination_index": uint32,
 *               "new_length": uint32}, ...],
 *    "supported_prefix_bytes": uint64,
 *    "diagnostics": "..." | null}
 *
 * All edit coordinates are UTF-8 byte offsets.  They are not Python code
 * point offsets or UTF-16 offsets.  `diagnostics` is an upstream diagnostic
 * string and may be empty/null; it is not a substitute for an error status.
 * The rule-only conversions do not need a model handle.  The Japanese
 * conversions require the Mecari Tenji model and the matching whitespace
 * model, and optionally accept the pronunciation aligner model.
 */
typedef struct MecariTenjiAdapter MecariTenjiAdapter;
typedef struct MecariForeignToKanaAdapter MecariForeignToKanaAdapter;

/* Creates a Tenji converter. The model bytes are copied and may be released
 * as soon as this function returns. `pron_aligner_data` may be NULL exactly
 * when `pron_aligner_len` is zero. The two required model buffers must be
 * non-NULL and non-empty. Both raw FlatBuffers and XZ-compressed buffers are
 * accepted; the native implementation verifies them before use. */
MECARI_CAPI_EXPORT int mecari_tenji_create(
    const uint8_t* mecari_model_data, size_t mecari_model_len,
    const uint8_t* whitespace_model_data, size_t whitespace_model_len,
    const uint8_t* pron_aligner_data, size_t pron_aligner_len,
    uint64_t max_decompressed_bytes, MecariTenjiAdapter** out,
    char** err_msg);

/* NULL is allowed. Destroy must not race with another call on the adapter. */
MECARI_CAPI_EXPORT void mecari_tenji_destroy(MecariTenjiAdapter* adapter);

/* Model-free rule conversions. */
MECARI_CAPI_EXPORT int mecari_tenji_kana_to_tenji(
    const char* kana, size_t kana_len, char** out_json, size_t* out_len,
    char** err_msg);

MECARI_CAPI_EXPORT int mecari_tenji_to_hiragana(
    const char* tenji, size_t tenji_len, char** out_json, size_t* out_len,
    char** err_msg);

/* Model-backed Japanese conversions. */
MECARI_CAPI_EXPORT int mecari_tenji_japanese_to_kana(
    const MecariTenjiAdapter* adapter, const char* text, size_t text_len,
    char** out_json, size_t* out_len, char** err_msg);

MECARI_CAPI_EXPORT int mecari_tenji_japanese_to_tenji(
    const MecariTenjiAdapter* adapter, const char* text, size_t text_len,
    char** out_json, size_t* out_len, char** err_msg);

/* Standalone foreign-to-kana model. This is separate from MecariEngine and
 * does not implicitly load or alter ordinary analysis. The input may be a raw
 * FlatBuffer or XZ-compressed model; the native side owns a verified copy. */
MECARI_CAPI_EXPORT int mecari_foreign_to_kana_create(
    const uint8_t* model_data, size_t model_len,
    uint64_t max_decompressed_bytes, MecariForeignToKanaAdapter** out,
    char** err_msg);
MECARI_CAPI_EXPORT void mecari_foreign_to_kana_destroy(
    MecariForeignToKanaAdapter* adapter);
MECARI_CAPI_EXPORT int mecari_foreign_to_kana_convert(
    const MecariForeignToKanaAdapter* adapter, const char* text,
    size_t text_len, char** out_json, size_t* out_len, char** err_msg);

/* ------------------------------------------------------------------------
 * Additions in ABI v1, minor version 11: explicit model validation.
 * ------------------------------------------------------------------------ */

/*
 * Validate a model without retaining an engine handle.  The model may be a
 * raw FlatBuffer or an XZ stream.  This performs the same bounded structural,
 * semantic and feature-index validation used before inference, then returns
 * the model information JSON on success.  The result is released with
 * mecari_free().  A successful call does not make an untrusted model safe to
 * execute indefinitely: callers should verify its published SHA-256 and use
 * process isolation for attacker-controlled bytes.
 *
 * `flags` must be zero for now. `max_decompressed_bytes == 0` selects the
 * library default. The output has the same schema as mecari_engine_info_json.
 */
MECARI_CAPI_EXPORT int mecari_engine_validate_model(
    const uint8_t* data, size_t len, uint64_t max_decompressed_bytes,
    uint32_t flags, char** out_json, size_t* out_len, char** err_msg);

/* ------------------------------------------------------------------------
 * Addition in ABI v1, minor version 12: bounded N-best candidates.
 * ------------------------------------------------------------------------ */

/*
 * Runs an opt-in N-best analysis. The result has normalized_text,
 * has_normalization_changes, has_pitch_accent, requested, returned,
 * candidate_completeness (currently "unknown"), and candidates. Each
 * candidate has rank, pron, score, tokens, complete and analysis. `score` is
 * the raw finite Viterbi path score (not a probability or confidence). It is
 * included for ranking/debugging only; no calibrated score contract is
 * provided. Candidate order is the upstream Viterbi decoder order.
 * `nbest_size` is limited to [1, 64]. A zero output limit uses 1 MiB and the
 * maximum is 16 MiB. The ordinary top-1 APIs do not pay this cost.
 */
MECARI_CAPI_EXPORT int mecari_engine_analyze_nbest_json(
    const MecariEngine* engine, const char* text, size_t text_len,
    size_t nbest_size, uint64_t max_output_bytes, char** out_json,
    size_t* out_len, char** err_msg);

/*
 * Splits a pronunciation into moras (non-mora chars become individual code
 * points), as a JSON array of strings. Same as the web demo's ruby renderer.
 */
MECARI_CAPI_EXPORT int mecari_split_moras_json(const char* pron,
                                               size_t pron_len, char** out_json,
                                               size_t* out_len,
                                               char** err_msg);

/* Number of moras in `pron` (LengthInMora). Returns 0 for invalid UTF-8. */
MECARI_CAPI_EXPORT size_t mecari_count_moras(const char* pron, size_t pron_len);

/* 1 if `pron` is a special Mecari pronunciation ("∅", "*", "sil*"), else 0. */
MECARI_CAPI_EXPORT int mecari_is_special_pron(const char* pron,
                                              size_t pron_len);

/* Releases any buffer returned by this library. NULL is a no-op. */
MECARI_CAPI_EXPORT void mecari_free(void* ptr);

#ifdef __cplusplus
} /* extern "C" */
#endif

#endif /* PYMECARI_MECARI_CAPI_H_ */
