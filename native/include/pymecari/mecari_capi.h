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

/* Mecari input normalization (NormalizeAndRewrite). */
MECARI_CAPI_EXPORT int mecari_normalize(const char* text, size_t text_len,
                                        int for_braille, char** out,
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
