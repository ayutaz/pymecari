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

#include "pymecari_native/src/tenji.h"

#include <cstddef>
#include <cstdint>
#include <cstdlib>
#include <cstring>
#include <limits>
#include <mutex>
#include <optional>
#include <string>
#include <utility>

#include "absl/base/call_once.h"
#include "absl/status/status.h"
#include "absl/status/status_macros.h"
#include "absl/status/statusor.h"
#include "absl/strings/escaping.h"
#include "absl/strings/match.h"
#include "absl/strings/str_cat.h"
#include "absl/strings/string_view.h"
#include "absl/types/span.h"
#include "flatbuffers/buffer.h"
#include "flatbuffers/flatbuffer_builder.h"
#include "flatbuffers/verifier.h"
#include "mecari/pron_converter/pron_aligner_data.h"
#include "mecari/pron_converter/pron_aligner_data.lite.fbs.h"
#include "pymecari_native/src/engine.h"
#include "tenji/japanese_to_tenji_converter.h"
#include "tenji/kana_to_tenji.h"
#include "tenji/tenji_to_kana.h"
#include "tenji/whitespace/tenji_whitespace_model_data.lite.fbs.h"
#include "subako_nlp/maxent/maxent_classifier.h"
#include "subako_nlp/maxent/maxent_classifier_data.lite.fbs.h"
#include "unicode/edits.h"
#include "unicode/utypes.h"

namespace pymecari {
namespace {

constexpr absl::string_view kXzMagicHeader("\xFD" "7zXZ\x00", 6);
constexpr size_t kModelAlignment = 16;
constexpr size_t kMaxFlatbufferTables = 10'000'000;

// A model buffer must outlive the official Tenji converter.  std::string's
// alignment is not part of its contract, so keep a small explicit aligned
// owner here rather than relying on the allocator used by the caller.
class AlignedModelBuffer {
 public:
  AlignedModelBuffer() = default;
  ~AlignedModelBuffer() { Reset(); }

  AlignedModelBuffer(const AlignedModelBuffer&) = delete;
  AlignedModelBuffer& operator=(const AlignedModelBuffer&) = delete;

  AlignedModelBuffer(AlignedModelBuffer&& other) noexcept
      : raw_(std::exchange(other.raw_, nullptr)),
        data_(std::exchange(other.data_, nullptr)),
        size_(std::exchange(other.size_, 0)) {}

  AlignedModelBuffer& operator=(AlignedModelBuffer&& other) noexcept {
    if (this != &other) {
      Reset();
      raw_ = std::exchange(other.raw_, nullptr);
      data_ = std::exchange(other.data_, nullptr);
      size_ = std::exchange(other.size_, 0);
    }
    return *this;
  }

  static absl::StatusOr<AlignedModelBuffer> CopyFrom(absl::string_view bytes) {
    if (bytes.empty()) {
      return absl::InvalidArgumentError("Tenji model buffer is empty.");
    }
    if (bytes.size() > std::numeric_limits<size_t>::max() - kModelAlignment) {
      return absl::ResourceExhaustedError("Tenji model buffer is too large.");
    }
    auto* raw = static_cast<uint8_t*>(std::malloc(bytes.size() + kModelAlignment));
    if (raw == nullptr) {
      return absl::ResourceExhaustedError(
          "Out of memory allocating aligned Tenji model buffer.");
    }
    const uintptr_t address = reinterpret_cast<uintptr_t>(raw);
    const size_t offset =
        (kModelAlignment - address % kModelAlignment) % kModelAlignment;
    auto* aligned = raw + offset;
    std::memcpy(aligned, bytes.data(), bytes.size());
    AlignedModelBuffer result;
    result.raw_ = raw;
    result.data_ = aligned;
    result.size_ = bytes.size();
    return result;
  }

  void Reset() {
    std::free(raw_);
    raw_ = nullptr;
    data_ = nullptr;
    size_ = 0;
  }

  const uint8_t* data() const { return data_; }
  size_t size() const { return size_; }

 private:
  uint8_t* raw_ = nullptr;
  uint8_t* data_ = nullptr;
  size_t size_ = 0;
};

absl::StatusOr<AlignedModelBuffer> PrepareModel(absl::string_view bytes,
                                                uint64_t max_bytes) {
  if (bytes.empty()) {
    return absl::InvalidArgumentError("Tenji model buffer is empty.");
  }
  if (absl::StartsWith(bytes, kXzMagicHeader)) {
    ABSL_ASSIGN_OR_RETURN(std::string decompressed,
                          XzDecompress(bytes, max_bytes));
    return AlignedModelBuffer::CopyFrom(decompressed);
  }
  if (bytes.size() > max_bytes) {
    return absl::ResourceExhaustedError(
        "Tenji model exceeds the maximum allowed size.");
  }
  return AlignedModelBuffer::CopyFrom(bytes);
}

flatbuffers::Verifier MakeVerifier(const AlignedModelBuffer& buffer) {
  flatbuffers::Verifier::Options options;
  options.max_tables = kMaxFlatbufferTables;
  return flatbuffers::Verifier(buffer.data(), buffer.size(), options);
}

absl::Status ValidateWhitespaceModel(const AlignedModelBuffer& buffer) {
  if (buffer.size() < flatbuffers::FlatBufferBuilder::kFileIdentifierLength +
                          sizeof(uint32_t)) {
    return absl::InvalidArgumentError(
        "Tenji whitespace FlatBuffer is too small.");
  }
  const absl::string_view identifier(
      flatbuffers::GetBufferIdentifier(buffer.data()),
      flatbuffers::FlatBufferBuilder::kFileIdentifierLength);
  if (identifier != tenji::TenjiWhitespaceModelDataFbIdentifier()) {
    return absl::InvalidArgumentError(
        absl::StrCat("Unsupported Tenji whitespace FlatBuffer identifier: ",
                     absl::CHexEscape(identifier)));
  }
  auto verifier = MakeVerifier(buffer);
  if (!tenji::VerifyTenjiWhitespaceModelDataFbBuffer(verifier)) {
    return absl::InvalidArgumentError(
        "Corrupted or invalid Tenji whitespace FlatBuffer.");
  }
  const auto* root = tenji::GetTenjiWhitespaceModelDataFb(buffer.data());
  if (root == nullptr || root->maxent_classifier() == nullptr) {
    return absl::InvalidArgumentError(
        "Tenji whitespace FlatBuffer is missing MaxEnt data.");
  }
  const auto* nested = root->maxent_classifier();
  // The nested table is a vector inside the outer FlatBuffer. Verify it with
  // its own bounded verifier before the model object dereferences it.
  flatbuffers::Verifier::Options options;
  options.max_tables = kMaxFlatbufferTables;
  flatbuffers::Verifier nested_verifier(nested->data(), nested->size(),
                                        options);
  if (!subako_nlp::VerifyMaxEntClassifierDataBuffer(nested_verifier)) {
    return absl::InvalidArgumentError(
        "Corrupted nested MaxEnt classifier FlatBuffer.");
  }
  const auto* nested_root = root->maxent_classifier_nested_root();
  if (nested_root == nullptr || nested_root->keys_index() == nullptr ||
      nested_root->models() == nullptr) {
    return absl::InvalidArgumentError(
        "Tenji whitespace MaxEnt data is incomplete.");
  }
  if (nested_root->keys_index()->size() == 0 ||
      nested_root->models()->size() == 0) {
    return absl::InvalidArgumentError(
        "Tenji whitespace MaxEnt data has no classifier entries.");
  }
  // FlatBuffers verification checks vector bounds, but table elements may
  // still be null and the trie/model cardinality is a semantic invariant.
  // Check every entry before MaxEntClassifier::Create can dereference it.
  for (const auto* model : *nested_root->models()) {
    if (model == nullptr || model->classes() == nullptr ||
        model->features() == nullptr) {
      return absl::InvalidArgumentError(
          "Tenji whitespace MaxEnt data contains an incomplete model.");
    }
    ABSL_RETURN_IF_ERROR(ValidateFeatureIndexerData(model->features()));
  }
  // This is the same construction path used by TenjiWhitespaceModel.  It
  // validates the Marisa key index/model count and each FeatureIndexer status,
  // including static lookup-cache invariants, without classifying input.
  auto classifier = subako_nlp::MaxEntClassifier::Create(nested_root);
  if (!classifier.ok()) {
    return classifier.status();
  }
  return absl::OkStatus();
}

absl::StatusOr<icu::Edits> InitialEdits(absl::string_view input) {
  if (input.size() > static_cast<size_t>(std::numeric_limits<int32_t>::max())) {
    return absl::ResourceExhaustedError(
        "Tenji input is too large for ICU Edits coordinates.");
  }
  icu::Edits edits;
  edits.addUnchanged(static_cast<int32_t>(input.size()));
  return edits;
}

absl::Status ValidateText(absl::string_view text) {
  // The C ABI never passes malformed UTF-8 into an upstream converter.  This
  // also prevents the rule converter's byte-oriented edits from being
  // mistaken for a recovery/transcoding operation.
  if (text.size() > static_cast<size_t>(std::numeric_limits<int32_t>::max())) {
    return absl::ResourceExhaustedError(
        "Tenji text is too large for ICU Edits coordinates.");
  }
  return ValidateUtf8(text);
}

}  // namespace

struct TenjiAdapter::Impl {
  // These members are declared before `converter`: destruction runs in the
  // reverse order, so the FlatBuffer backing storage outlives the converter.
  AlignedModelBuffer mecari_model;
  AlignedModelBuffer whitespace_model;
  std::optional<AlignedModelBuffer> pron_aligner_model;
  std::optional<tenji::JapaneseToTenjiConverter<>> converter;
  mutable std::mutex mutex;
};

TenjiAdapter::TenjiAdapter(std::unique_ptr<Impl> impl)
    : impl_(std::move(impl)) {}

TenjiAdapter::~TenjiAdapter() = default;

absl::StatusOr<std::unique_ptr<TenjiAdapter>> TenjiAdapter::Create(
    absl::string_view mecari_model, absl::string_view whitespace_model,
    absl::string_view pron_aligner_model, uint64_t max_decompressed_bytes) {
  ABSL_RETURN_IF_ERROR(EnsureLibraryInitialized());
  const uint64_t max_bytes = max_decompressed_bytes == 0
                                 ? kDefaultMaxDecompressedBytes
                                 : max_decompressed_bytes;
  auto* impl_ptr = new (std::nothrow) Impl();
  if (impl_ptr == nullptr) {
    return absl::ResourceExhaustedError("Out of memory creating Tenji model");
  }
  auto impl = std::unique_ptr<Impl>(impl_ptr);
  ABSL_ASSIGN_OR_RETURN(impl->mecari_model,
                        PrepareModel(mecari_model, max_bytes));
  ABSL_ASSIGN_OR_RETURN(impl->whitespace_model,
                        PrepareModel(whitespace_model, max_bytes));
  // Engine::Create is the single safety validator for Mecari model buffers.
  // In particular it checks the lattice and feature-indexer invariants before
  // any Tenji resource loader can dereference nested MaxEnt/cache tables.  The
  // model is already in an owned 16-byte-aligned buffer, so borrow=true avoids
  // a second copy while the temporary engine performs the validation and
  // PronType check.
  const absl::string_view mecari_raw(
      reinterpret_cast<const char*>(impl->mecari_model.data()),
      impl->mecari_model.size());
  ABSL_ASSIGN_OR_RETURN(
      std::unique_ptr<Engine> validated_engine,
      Engine::Create(mecari_raw, max_bytes, nullptr, /*borrow=*/true));
  if (validated_engine->pron_type() != mecari::PronType::kTenji) {
    return absl::InvalidArgumentError(
        "Loaded Mecari model is not a Tenji pronunciation model.");
  }
  ABSL_RETURN_IF_ERROR(ValidateWhitespaceModel(impl->whitespace_model));

  const void* aligner_ptr = nullptr;
  if (!pron_aligner_model.empty()) {
    ABSL_ASSIGN_OR_RETURN(AlignedModelBuffer aligner,
                          PrepareModel(pron_aligner_model, max_bytes));
    // PronAlignerData::FromFlatBuffer verifies the identifier, schema and
    // internal ranges before the official converter retains the view.
    ABSL_ASSIGN_OR_RETURN(
        auto unused_aligner_data,
        mecari::japanese_pron_aligner::PronAlignerData::FromFlatBuffer(
            absl::MakeConstSpan(aligner.data(), aligner.size())));
    (void)unused_aligner_data;
    impl->pron_aligner_model.emplace(std::move(aligner));
    aligner_ptr = impl->pron_aligner_model->data();
  }

  ABSL_ASSIGN_OR_RETURN(
      auto converter,
      tenji::JapaneseToTenjiConverter<>::Create(
          impl->mecari_model.data(), impl->whitespace_model.data(),
          aligner_ptr));
  impl->converter.emplace(std::move(converter));
  auto* adapter = new (std::nothrow) TenjiAdapter(std::move(impl));
  if (adapter == nullptr) {
    return absl::ResourceExhaustedError("Out of memory creating Tenji adapter");
  }
  return std::unique_ptr<TenjiAdapter>(adapter);
}

absl::StatusOr<std::string> TenjiAdapter::SerializeEdits(
    const icu::Edits& edits) {
  UErrorCode error = U_ZERO_ERROR;
  auto iterator = edits.getFineIterator();
  std::string json;
  json.reserve(64);
  json.push_back('[');
  bool first = true;
  while (iterator.next(error)) {
    if (U_FAILURE(error)) {
      return absl::InternalError(
          absl::StrCat("ICU Edits iteration failed: ", u_errorName(error)));
    }
    if (!first) json.push_back(',');
    first = false;
    json.append("{\"has_change\":");
    json.append(iterator.hasChange() ? "true" : "false");
    absl::StrAppend(&json, ",\"source_index\":", iterator.sourceIndex(),
                    ",\"old_length\":", iterator.oldLength(),
                    ",\"destination_index\":", iterator.destinationIndex(),
                    ",\"new_length\":", iterator.newLength(), "}");
  }
  if (U_FAILURE(error)) {
    return absl::InternalError(
        absl::StrCat("ICU Edits iteration failed: ", u_errorName(error)));
  }
  json.push_back(']');
  return json;
}

absl::StatusOr<TenjiTextConversion> TenjiAdapter::KanaToTenji(
    absl::string_view kana) {
  ABSL_RETURN_IF_ERROR(EnsureLibraryInitialized());
  ABSL_RETURN_IF_ERROR(ValidateText(kana));
  icu::Edits edits;
  edits.addUnchanged(static_cast<int32_t>(kana.size()));
  ABSL_ASSIGN_OR_RETURN(std::string output, tenji::KanaToTenji(kana, &edits));
  ABSL_ASSIGN_OR_RETURN(std::string edits_json, SerializeEdits(edits));
  return TenjiTextConversion{std::move(output), std::move(edits_json),
                             tenji::KanaToTenjiSupportedPrefixLen(kana), {}};
}

absl::StatusOr<TenjiTextConversion> TenjiAdapter::TenjiToHiragana(
    absl::string_view tenji) {
  ABSL_RETURN_IF_ERROR(EnsureLibraryInitialized());
  ABSL_RETURN_IF_ERROR(ValidateText(tenji));
  icu::Edits edits;
  ABSL_ASSIGN_OR_RETURN(std::string output,
                        tenji::TenjiToHiragana(tenji, &edits));
  ABSL_ASSIGN_OR_RETURN(std::string edits_json, SerializeEdits(edits));
  return TenjiTextConversion{std::move(output), std::move(edits_json),
                             tenji.size(), {}};
}

absl::StatusOr<TenjiTextConversion> TenjiAdapter::JapaneseToKanaForTenji(
    absl::string_view input) const {
  ABSL_RETURN_IF_ERROR(EnsureLibraryInitialized());
  ABSL_RETURN_IF_ERROR(ValidateText(input));
  ABSL_ASSIGN_OR_RETURN(icu::Edits edits, InitialEdits(input));
  std::lock_guard<std::mutex> lock(impl_->mutex);
  if (!impl_->converter.has_value()) {
    return absl::FailedPreconditionError("Tenji converter is not initialized.");
  }
  std::string diagnostics;
  ABSL_ASSIGN_OR_RETURN(
      std::string output,
      impl_->converter->ToKanaForTenji(input, &edits, &diagnostics));
  ABSL_ASSIGN_OR_RETURN(std::string edits_json, SerializeEdits(edits));
  return TenjiTextConversion{std::move(output), std::move(edits_json),
                             input.size(), std::move(diagnostics)};
}

absl::StatusOr<TenjiTextConversion> TenjiAdapter::JapaneseToTenji(
    absl::string_view input) const {
  ABSL_RETURN_IF_ERROR(EnsureLibraryInitialized());
  ABSL_RETURN_IF_ERROR(ValidateText(input));
  ABSL_ASSIGN_OR_RETURN(icu::Edits edits, InitialEdits(input));
  std::lock_guard<std::mutex> lock(impl_->mutex);
  if (!impl_->converter.has_value()) {
    return absl::FailedPreconditionError("Tenji converter is not initialized.");
  }
  std::string diagnostics;
  ABSL_ASSIGN_OR_RETURN(
      std::string output,
      impl_->converter->ToTenji(input, &edits, &diagnostics));
  ABSL_ASSIGN_OR_RETURN(std::string edits_json, SerializeEdits(edits));
  return TenjiTextConversion{std::move(output), std::move(edits_json),
                             input.size(), std::move(diagnostics)};
}

}  // namespace pymecari
