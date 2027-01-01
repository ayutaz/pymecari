// Copyright 2026 pymecari authors.
//
// Licensed under the Apache License, Version 2.0 (the "License");
// you may not use this file except in compliance with the License.
// You may obtain a copy of the License at
//
//     http://www.apache.org/licenses/LICENSE-2.0
//
// Unless required by applicable law or agreed to in writing, software
// distributed under the License is distributed on an "AS IS" BASIS,
// WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
// See the License for the specific language governing permissions and
// limitations under the License.
//
// Inference-only Mecari engine used by the pymecari C ABI.
//
// Parts of this file and engine.cc are adapted from the Mecari web demo
// (third_party/mecari/mecari/web_demo/mecari_web_demo_core.{h,cc} and
// wasm_icu_init.cc), Copyright 2026 Google LLC, licensed under the Apache
// License, Version 2.0. Changes: no debug lattice / visualization JSON, no
// pronunciation aligner, a single model per engine, JSON serialization, and
// input validation for untrusted text.

#ifndef PYMECARI_NATIVE_SRC_ENGINE_H_
#define PYMECARI_NATIVE_SRC_ENGINE_H_

#include <cstddef>
#include <cstdint>
#include <memory>
#include <string>
#include <vector>

#include "absl/status/status.h"
#include "absl/status/statusor.h"
#include "absl/strings/string_view.h"
#include "mecari/pron_type.h"

namespace subako_nlp {
struct FeatureIndexerData;
}

namespace pymecari {

// Default cap for the decompressed model size (mecari_capi.h).
inline constexpr uint64_t kDefaultMaxDecompressedBytes = 512ULL << 20;
// Fixed liblzma decoder memory limit (mecari_capi.h).
inline constexpr uint64_t kXzDecoderMemLimitBytes = 256ULL << 20;

// One-time process initialization of the library: silences Abseil logging
// (the C ABI never writes to stdout/stderr) and registers the embedded ICU
// data. Safe to call from many threads; returns the same status every time.
absl::Status EnsureLibraryInitialized();

// Validates a Subako FeatureIndexerData object, including the optional static
// lookup-cache layout and Elias-Fano/key/id consistency.  This is shared by
// Mecari model loading and Tenji's nested MaxEnt models so every native model
// path applies the same OOB/invalid-cache checks before dereferencing cache
// entries.
absl::Status ValidateFeatureIndexerData(
    const subako_nlp::FeatureIndexerData* indexer);

// Whether the ICU data slice is embedded in the library (build-time option).
bool IcuDataEmbedded();

// Returns OK iff `text` is well-formed UTF-8 (no overlongs, no surrogates, no
// code points above U+10FFFF). NUL bytes are allowed.
absl::Status ValidateUtf8(absl::string_view text);

// Decompresses an XZ stream with an output cap and a decoder memory limit.
absl::StatusOr<std::string> XzDecompress(absl::string_view compressed,
                                         uint64_t max_decompressed_bytes);

// Appends `s` to `out` as a JSON string literal (with quotes). `s` must be
// valid UTF-8; control characters are emitted as \uXXXX.
void AppendJsonString(std::string* out, absl::string_view s);

// mecari::NormalizeAndRewrite.
absl::StatusOr<std::string> Normalize(absl::string_view text, bool for_braille);

// JSON array of moras (MoraIterator::kYieldNonMoraAsIndividualCodePoints).
absl::StatusOr<std::string> SplitMorasJson(absl::string_view pron);

// Optional wall-clock timings (nanoseconds) of the stages of Engine::Create,
// for profiling tools only (not part of the C ABI). Stages that did not run
// stay 0.
struct CreateProfile {
  int64_t xz_ns = 0;         // XZ decompression (0 for a raw .bin)
  int64_t copy_ns = 0;       // copy into the aligned buffer
  int64_t verify_ns = 0;     // flatbuffers::Verifier + required-table checks
  int64_t resources_ns = 0;  // Owned*Resources::BuildFromRoot
  int64_t analyzer_ns = 0;   // analyzer construction
  uint64_t raw_bytes = 0;    // size of the (decompressed) FlatBuffer
};

// Optional wall-clock timings (nanoseconds) of one Engine::AnalyzeJson call,
// accumulated (+=) so a caller can sum over many calls. Profiling only.
struct AnalyzeProfile {
  int64_t validate_ns = 0;   // UTF-8 validation
  int64_t normalize_ns = 0;  // NormalizeAndRewrite (+ icu::Edits)
  int64_t analyze_ns = 0;    // analyzer.Analyze: lattice + scoring + Viterbi
  int64_t accent_ns = 0;     // analyzer.PredictAccents (pitch models)
  int64_t extract_ns = 0;    // token extraction / offset mapping
  int64_t serialize_ns = 0;  // JSON serialization
  int64_t calls = 0;
};

class Engine {
 public:
  enum class Kind { kLinearAccent, kLinearPronOnly };

  // Creates an engine from XZ-compressed or raw FlatBuffer model bytes.
  // `max_decompressed_bytes == 0` means kDefaultMaxDecompressedBytes.
  // `profile` (optional) receives stage timings.
  // `borrow`: for a raw (not XZ) FlatBuffer whose address is 16-byte aligned,
  // keep pointers into `model_bytes` instead of copying it. The caller must
  // then keep the bytes alive and unchanged until the engine is destroyed.
  // Ignored (the bytes are copied) for XZ input or a misaligned address.
  static absl::StatusOr<std::unique_ptr<Engine>> Create(
      absl::string_view model_bytes, uint64_t max_decompressed_bytes,
      CreateProfile* profile = nullptr, bool borrow = false);

  // Whether the model bytes passed to Create() are used in place (borrowed).
  bool borrows_model_bytes() const;

  ~Engine();
  Engine(const Engine&) = delete;
  Engine& operator=(const Engine&) = delete;

  Kind kind() const { return kind_; }
  bool has_pitch_accent() const { return kind_ == Kind::kLinearAccent; }
  mecari::PronType pron_type() const { return pron_type_; }

  std::string InfoJson() const;

  // Output formats of Analyze() (values = MECARI_OUTPUT_* in mecari_capi.h).
  enum class OutputKind : int {
    kJson = 0,
    kCompactJson = 1,
    kPron = 2,
    kMcorpus = 3,
    kLtsv = 4,
    kPartsJson = 5,
  };

  enum class InputKind : int { kPlain = 0, kCorpus = 1, kLtsv = 3 };

  // Flags for AnalyzeEx (values = MECARI_ANALYZE_* in mecari_capi.h).
  static constexpr uint32_t kNormalizeInput = 1u << 0;
  static constexpr uint32_t kPredictAccents = 1u << 1;
  static constexpr uint32_t kApplyMarkupConstraints = 1u << 2;
  static constexpr uint32_t kIgnoreMarkupPitchAccent = 1u << 3;

  // See mecari_engine_analyze_json() in mecari_capi.h. `profile` (optional)
  // accumulates stage timings; the output does not depend on it.
  absl::StatusOr<std::string> AnalyzeJson(
      absl::string_view text, AnalyzeProfile* profile = nullptr) const;

  // Runs one explicitly requested analysis diagnostics pass.  The result is
  // a bounded JSON object containing normalization metadata and the upstream
  // AnalyzerDiagnostics sections/messages.  It intentionally does not expose
  // lattice nodes, scores, probabilities, or N-best candidates: those values
  // are not part of the stable Mecari binding contract.  A zero limit uses a
  // 1 MiB cap; the normal analysis path never constructs diagnostics.
  absl::StatusOr<std::string> AnalyzeDiagnostics(
      absl::string_view text, uint64_t max_output_bytes = 0) const;

  // Opt-in bounded N-best analysis. Candidate scores are intentionally not
  // exposed because Mecari has no stable calibrated score contract here.
  absl::StatusOr<std::string> AnalyzeNBestJson(
      absl::string_view text, size_t nbest_size,
      uint64_t max_output_bytes = 0) const;

  // Same analysis as AnalyzeJson(), serialized as `kind` (see
  // mecari_engine_analyze() in mecari_capi.h). Thread-safe (const).
  absl::StatusOr<std::string> Analyze(absl::string_view text, OutputKind kind,
                                      AnalyzeProfile* profile = nullptr) const;

  // One plain-text line or one mcorpus sentence with explicit upstream CLI
  // options. This is intentionally a bounded, in-memory operation; file
  // format detection and streaming belong to the Python/CLI layer.
  absl::StatusOr<std::string> AnalyzeEx(absl::string_view text,
                                        InputKind input_kind, OutputKind kind,
                                        uint32_t flags) const;

  // See mecari_engine_analyze_corpus() in mecari_capi.h. `format` is
  // "mcorpus" or "ltsv".
  absl::StatusOr<std::string> AnalyzeCorpus(absl::string_view text,
                                            absl::string_view format) const;

  // See mecari_engine_analyze_markup() in mecari_capi.h: one mcorpus line
  // (pronunciation / accent annotations) analyzed with the annotations as
  // path constraints, serialized as `kind`. Offsets refer to the text of the
  // markup (annotations removed). Thread-safe (const).
  absl::StatusOr<std::string> AnalyzeMarkup(absl::string_view markup,
                                            OutputKind kind,
                                            bool ignore_markup_accent) const;

  // See mecari_engine_analyze_markup_corpus() in mecari_capi.h: the pipeline
  // of `mecari_analyze_main --input_format=corpus --apply_markup_constraints`
  // for one line, serialized as "mcorpus" or "ltsv" like the CLI.
  absl::StatusOr<std::string> AnalyzeMarkupCorpus(
      absl::string_view markup, absl::string_view format,
      bool ignore_markup_accent) const;

  // Converts each space/tab-delimited word of `text` with upstream's
  // foreign_to_kana model embedded in the analysis model (all released models
  // but tenji). Returns a JSON array of {"surface": s, "pron": p | null}
  // objects (null when the model has no path for the word). The converter is
  // built on first use. NotFound when the model has no embedded data.
  absl::StatusOr<std::string> ForeignToKanaJson(absl::string_view text) const;

 private:
  struct Impl;
  Engine(Kind kind, mecari::PronType pron_type, std::unique_ptr<Impl> impl);

  Kind kind_;
  mecari::PronType pron_type_;
  std::unique_ptr<Impl> impl_;
};

// Upstream's pronunciation aligner (mecari_pron_aligner.bin, a
// PronAlignerDataFbs FlatBuffer): character-level alignment of a surface and
// its pronunciation, and reading-to-pronunciation conversion
// (mecari/pron_converter). Immutable after Create(); thread-safe.
class PronAligner {
 public:
  // `bytes`: XZ-compressed or raw FlatBuffer. `borrow` as in Engine::Create.
  static absl::StatusOr<std::unique_ptr<PronAligner>> Create(
      absl::string_view bytes, uint64_t max_decompressed_bytes, bool borrow);
  ~PronAligner();
  PronAligner(const PronAligner&) = delete;
  PronAligner& operator=(const PronAligner&) = delete;

  bool borrows_model_bytes() const;

  // {"cost": n | null, "alignment": [[surface, pron], ...]} (cost null: no
  // alignment found, the whole input is one unaligned pair). `robust`:
  // GetRobustPronAlignment (predicts unknown kanji from their neighbours).
  absl::StatusOr<std::string> AlignJson(absl::string_view surface,
                                        absl::string_view pron,
                                        bool robust) const;

  // japanese_pron_converter::ToPron(data, surface, reading, mode).
  absl::StatusOr<std::string> ToPron(absl::string_view surface,
                                     absl::string_view reading,
                                     bool for_tenji) const;

 private:
  struct Impl;
  explicit PronAligner(std::unique_ptr<Impl> impl);
  std::unique_ptr<Impl> impl_;
};

}  // namespace pymecari

#endif  // PYMECARI_NATIVE_SRC_ENGINE_H_
