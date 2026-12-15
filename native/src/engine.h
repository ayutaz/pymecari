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

namespace pymecari {

// Default cap for the decompressed model size (mecari_capi.h).
inline constexpr uint64_t kDefaultMaxDecompressedBytes = 512ULL << 20;
// Fixed liblzma decoder memory limit (mecari_capi.h).
inline constexpr uint64_t kXzDecoderMemLimitBytes = 256ULL << 20;

// One-time process initialization of the library: silences Abseil logging
// (the C ABI never writes to stdout/stderr) and registers the embedded ICU
// data. Safe to call from many threads; returns the same status every time.
absl::Status EnsureLibraryInitialized();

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

class Engine {
 public:
  enum class Kind { kLinearAccent, kLinearPronOnly };

  // Creates an engine from XZ-compressed or raw FlatBuffer model bytes.
  // `max_decompressed_bytes == 0` means kDefaultMaxDecompressedBytes.
  static absl::StatusOr<std::unique_ptr<Engine>> Create(
      absl::string_view model_bytes, uint64_t max_decompressed_bytes);

  ~Engine();
  Engine(const Engine&) = delete;
  Engine& operator=(const Engine&) = delete;

  Kind kind() const { return kind_; }
  bool has_pitch_accent() const { return kind_ == Kind::kLinearAccent; }
  mecari::PronType pron_type() const { return pron_type_; }

  std::string InfoJson() const;

  // See mecari_engine_analyze_json() in mecari_capi.h.
  absl::StatusOr<std::string> AnalyzeJson(absl::string_view text) const;

  // See mecari_engine_analyze_corpus() in mecari_capi.h. `format` is
  // "mcorpus" or "ltsv".
  absl::StatusOr<std::string> AnalyzeCorpus(absl::string_view text,
                                            absl::string_view format) const;

 private:
  struct Impl;
  Engine(Kind kind, mecari::PronType pron_type, std::unique_ptr<Impl> impl);

  Kind kind_;
  mecari::PronType pron_type_;
  std::unique_ptr<Impl> impl_;
};

}  // namespace pymecari

#endif  // PYMECARI_NATIVE_SRC_ENGINE_H_
