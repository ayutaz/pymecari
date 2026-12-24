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

#ifndef PYMECARI_NATIVE_SRC_TENJI_H_
#define PYMECARI_NATIVE_SRC_TENJI_H_

#include <cstddef>
#include <cstdint>
#include <memory>
#include <string>

#include "absl/status/statusor.h"
#include "absl/strings/string_view.h"
#include "unicode/edits.h"

namespace pymecari {

// Result of a model-free Tenji text conversion.  `edits_json` is a JSON array
// of byte-coordinate edit records.  The coordinates deliberately use UTF-8
// bytes, matching the native input/output contracts and the upstream Tenji
// web demo; callers must not treat them as Python code-point or UTF-16 units.
struct TenjiTextConversion {
  std::string output;
  std::string edits_json;
  size_t supported_prefix_bytes = 0;
  // Optional diagnostics returned by the upstream Tenji conversion.  This is
  // deliberately the same key emitted by the C ABI and parsed by Python;
  // whitespace-model internals must not leak into the public schema.
  std::string diagnostics;
};

// Thin adapter around the official Google Tenji converters.  Kana -> braille
// and reverse conversion use Tenji's model-free rule APIs; Japanese -> kana
// and Japanese -> braille retain the official model-backed converter with
// bounded, aligned model ownership.
class TenjiAdapter {
 public:
  // Creates a model-backed converter from raw FlatBuffer bytes or XZ
  // compressed bytes. The buffers are copied into aligned, owned storage;
  // this function performs no filesystem or network access. The optional
  // pronunciation aligner only controls the granularity of edit spans.
  static absl::StatusOr<std::unique_ptr<TenjiAdapter>> Create(
      absl::string_view mecari_model, absl::string_view whitespace_model,
      absl::string_view pron_aligner_model = {},
      uint64_t max_decompressed_bytes = 0);

  ~TenjiAdapter();
  TenjiAdapter(const TenjiAdapter&) = delete;
  TenjiAdapter& operator=(const TenjiAdapter&) = delete;

  static absl::StatusOr<TenjiTextConversion> KanaToTenji(
      absl::string_view kana);
  static absl::StatusOr<TenjiTextConversion> TenjiToHiragana(
      absl::string_view tenji);

  // Converts Japanese input through the official Tenji Mecari model and
  // whitespace model. The output is either spaced kana or Unicode Braille;
  // `edits_json` contains UTF-8-byte edit spans for input -> output.
  absl::StatusOr<TenjiTextConversion> JapaneseToKanaForTenji(
      absl::string_view input) const;
  absl::StatusOr<TenjiTextConversion> JapaneseToTenji(
      absl::string_view input) const;

  // Serializes an ICU edit stream as a JSON array.  Each element has
  // `has_change`, `source_index`, `old_length`, `destination_index`, and
  // `new_length`; all lengths and offsets are UTF-8 byte counts for this
  // adapter's inputs.
  static absl::StatusOr<std::string> SerializeEdits(const icu::Edits& edits);

 private:
  struct Impl;
  explicit TenjiAdapter(std::unique_ptr<Impl> impl);
  std::unique_ptr<Impl> impl_;
};

}  // namespace pymecari

#endif  // PYMECARI_NATIVE_SRC_TENJI_H_
