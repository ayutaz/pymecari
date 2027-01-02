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
// Portions adapted from the Mecari web demo
// (third_party/mecari/mecari/web_demo/mecari_web_demo_core.cc and
// wasm_icu_init.cc), Copyright 2026 Google LLC, Apache License 2.0:
// AlignedByteBuffer, the XZ decoding loop, model FlatBuffer verification,
// MapNormalizedSpanToOriginalSpan, ExtractTokens and IsForeignScript.

#include "pymecari_native/src/engine.h"

#include <algorithm>
#include <bit>
#include <chrono>
#include <cstddef>
#include <cstdint>
#include <cmath>
#include <cstring>
#include <limits>
#include <memory>
#include <mutex>
#include <new>
#include <optional>
#include <sstream>
#include <string>
#include <utility>
#include <variant>
#include <vector>

#include "absl/base/log_severity.h"
#include "absl/functional/overload.h"
#include "absl/log/globals.h"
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
#include "lzma.h"
#include "mecari/corpus.pb.h"
#include "mecari/corpus_to_ltsv.h"
#include "mecari/analyzer_diagnostics.h"
#include "mecari/detokenizer.h"
#include "mecari/foreign_script/foreign_to_kana/foreign_to_kana.h"
#include "mecari/input_normalization.h"
#include "mecari/io.h"
#include "mecari/japanese_analyzer_linear.h"
#include "mecari/japanese_analyzer_linear_pron_only.h"
#include "mecari/japanese_analyzer_linear_pron_only_resources.h"
#include "mecari/japanese_analyzer_linear_resources.h"
#include "mecari/japanese_feature_extractor.lite.fbs.h"
#include "mecari/japanese_lattice_mecari.h"
#include "mecari/japanese_lattice_mecari_pron_only.h"
#include "mecari/japanese_lattice_populator.lite.fbs.h"
#include "mecari/japanese_mcorpus_format.h"
#include "mecari/japanese_model_linear.lite.fbs.h"
#include "mecari/japanese_model_linear_pron_only.lite.fbs.h"
#include "mecari/japanese_moras.h"
#include "mecari/japanese_node_mecari.h"
#include "mecari/japanese_node_mecari_pron_only.h"
#include "mecari/japanese_nodes_to_sentence.h"
#include "mecari/japanese_util.h"
#include "mecari/pitch_accent/japanese_accent_feature_extractor.lite.fbs.h"
#include "mecari/pitch_accent/japanese_accent_label.h"
#include "mecari/pron_converter/pron_aligner.h"
#include "mecari/pron_converter/pron_aligner_data.h"
#include "mecari/pron_converter/pron_converter.h"
#include "mecari/pron_type.h"
#include "mecari/special_prons.h"
#include "mecari/util.h"
#include "gloop/util/coding/elias_fano/coding.h"
#include "subako_nlp/unicode/utf8_decode.h"
#include "subako_nlp/structured_perceptron/feature_indexer.h"
#include "unicode/edits.h"
#include "unicode/putil.h"
#include "unicode/uchar.h"
#include "unicode/udata.h"
#include "unicode/uscript.h"
#include "unicode/utypes.h"

#ifdef PYMECARI_EMBED_ICU_DATA
#include "pymecari_native/pymecari_icu_data.h"
#endif

namespace pymecari {
namespace {

using ::mecari::JapaneseAnalyzerLinear;
using ::mecari::JapaneseAnalyzerLinearPronOnly;
using ::mecari::JapaneseLatticeMecari;
using ::mecari::JapaneseLatticeMecariPronOnly;
using ::mecari::JapaneseNodeMecari;
using ::mecari::JapaneseNodeMecariPronOnly;
using ::mecari::PronType;

using LinearAnalyzer = JapaneseAnalyzerLinear<JapaneseLatticeMecari>;
using PronOnlyAnalyzer =
    JapaneseAnalyzerLinearPronOnly<JapaneseLatticeMecariPronOnly>;

constexpr absl::string_view kXzMagicHeader(
    "\xFD"
    "7zXZ\x00",
    6);

// ---------------------------------------------------------------------------
// Library initialization (logging + embedded ICU data).
// ---------------------------------------------------------------------------

struct LibraryInitState {
  absl::Status status;
  uint8_t* icu_data = nullptr;  // intentionally leaked (ICU keeps a pointer)
};

LibraryInitState InitLibraryOnce() {
  LibraryInitState state;
  // The C ABI never writes to stdout/stderr. Abseil is linked privately into
  // the shared library, so this does not affect the host process.
  absl::SetMinLogLevel(absl::LogSeverityAtLeast::kInfinity);
  absl::SetStderrThreshold(absl::LogSeverityAtLeast::kInfinity);

  // Prevent BCR @icu's u_getDataDirectory() fallback from looking for Bazel
  // runfiles (there are none next to an installed shared library).
  u_setDataDirectory("");
#ifdef PYMECARI_EMBED_ICU_DATA
  UErrorCode icu_error = U_ZERO_ERROR;
  udata_setFileAccess(UDATA_NO_FILES, &icu_error);
  if (U_FAILURE(icu_error)) {
    state.status = absl::InternalError(
        absl::StrCat("udata_setFileAccess: ", u_errorName(icu_error)));
    return state;
  }
  absl::StatusOr<std::string> decoded =
      XzDecompress(absl::string_view(reinterpret_cast<const char*>(
                                         kEmbeddedIcuDataXz),
                                     sizeof(kEmbeddedIcuDataXz)),
                   /*max_decompressed_bytes=*/64ULL << 20);
  if (!decoded.ok()) {
    state.status = absl::InternalError(absl::StrCat(
        "embedded ICU data: ", decoded.status().message()));
    return state;
  }
  // ICU requires common data registered with udata_setCommonData() to stay
  // valid for the lifetime of the process and to be 16-byte aligned.
  const size_t size = decoded->size();
  state.icu_data = static_cast<uint8_t*>(
      ::operator new(size == 0 ? 1 : size, std::align_val_t{16}));
  std::memcpy(state.icu_data, decoded->data(), size);
  udata_setCommonData(state.icu_data, &icu_error);
  if (U_FAILURE(icu_error)) {
    // ICU documents the common-data pointer as retained only after a
    // successful registration.  Do not leak the aligned temporary when
    // registration fails before the process can use it.
    ::operator delete(state.icu_data, std::align_val_t{16});
    state.icu_data = nullptr;
    state.status = absl::InternalError(
        absl::StrCat("udata_setCommonData: ", u_errorName(icu_error)));
    return state;
  }
#endif
  state.status = absl::OkStatus();
  return state;
}

// ---------------------------------------------------------------------------
// Stage timing (profiling tools only).
// ---------------------------------------------------------------------------

// Adds the elapsed wall time to `*slot` when stopped or destroyed. With a null
// slot (the normal, non-profiling path) it never reads the clock.
class ScopedStageTimer {
 public:
  explicit ScopedStageTimer(int64_t* slot) : slot_(slot) {
    if (slot_ != nullptr) start_ = std::chrono::steady_clock::now();
  }
  ~ScopedStageTimer() { Stop(); }
  ScopedStageTimer(const ScopedStageTimer&) = delete;
  ScopedStageTimer& operator=(const ScopedStageTimer&) = delete;

  void Stop() {
    if (slot_ == nullptr) return;
    *slot_ += std::chrono::duration_cast<std::chrono::nanoseconds>(
                  std::chrono::steady_clock::now() - start_)
                  .count();
    slot_ = nullptr;
  }

 private:
  int64_t* slot_;
  std::chrono::steady_clock::time_point start_;
};

template <typename P>
int64_t* Slot(P* profile, int64_t P::* member) {
  return profile != nullptr ? &(profile->*member) : nullptr;
}

// ---------------------------------------------------------------------------
// Buffers / XZ / FlatBuffer validation.
// ---------------------------------------------------------------------------

// Owns a 16-byte aligned copy of the model.  The current Subako feature lookup
// cache contains a vector of 16-byte aligned structs.  FlatBuffers aligns that
// vector relative to the start of the buffer, so a raw model loaded at an
// address that is only 8-byte aligned must be copied before it is accessed.
class AlignedByteBuffer {
 public:
  // Owning copy of `bytes`, 16-byte aligned.
  explicit AlignedByteBuffer(absl::string_view bytes) : size_(bytes.size()) {
    data_ = static_cast<uint8_t*>(
        ::operator new(size_ == 0 ? 16 : size_, std::align_val_t{16}));
    if (size_ > 0) std::memcpy(data_, bytes.data(), size_);
  }
  // Non-owning view of `bytes` (already 16-byte aligned; kept alive by the
  // caller of Engine::Create).
  static std::unique_ptr<AlignedByteBuffer> Borrow(absl::string_view bytes) {
    return std::unique_ptr<AlignedByteBuffer>(new AlignedByteBuffer(
        reinterpret_cast<const uint8_t*>(bytes.data()), bytes.size()));
  }
  ~AlignedByteBuffer() {
    if (owned_ && data_ != nullptr) {
      ::operator delete(data_, std::align_val_t{16});
    }
  }
  bool owned() const { return owned_; }
  AlignedByteBuffer(const AlignedByteBuffer&) = delete;
  AlignedByteBuffer& operator=(const AlignedByteBuffer&) = delete;

  const uint8_t* data() const { return data_; }
  size_t size() const { return size_; }

 private:
  AlignedByteBuffer(const uint8_t* borrowed, size_t size)
      : data_(const_cast<uint8_t*>(borrowed)), size_(size), owned_(false) {}

  uint8_t* data_ = nullptr;
  size_t size_ = 0;
  bool owned_ = true;
};

flatbuffers::Verifier MakeModelVerifier(const AlignedByteBuffer& buf) {
  flatbuffers::Verifier::Options opts;
  opts.max_tables = 10'000'000;
  return flatbuffers::Verifier(buf.data(), buf.size(), opts);
}

absl::Status ValidateLatticePopulatorData(
    const mecari::JapaneseLatticePopulatorData* populator) {
  if (populator == nullptr || populator->dictionary_nested_root() == nullptr ||
      populator->suffix_word_verbalizer_nested_root() == nullptr) {
    return absl::InvalidArgumentError(
        "Model FlatBuffer is missing required lattice populator tables.");
  }
  return absl::OkStatus();
}

absl::Status ValidateFeatureIndexerDataImpl(
    const subako_nlp::FeatureIndexerData* indexer);

absl::Status ValidateNodeScorerData(
    const mecari::JapaneseFeatureExtractorData* node_scorer) {
  if (node_scorer == nullptr || node_scorer->config() == nullptr ||
      node_scorer->indexer() == nullptr) {
    return absl::InvalidArgumentError(
        "Model FlatBuffer is missing required node scorer tables.");
  }
  return ValidateFeatureIndexerDataImpl(node_scorer->indexer());
}

absl::Status ValidateAccentScorerData(
    const mecari::JapaneseAccentFeatureExtractorData* accent_scorer) {
  if (accent_scorer == nullptr || accent_scorer->config() == nullptr ||
      accent_scorer->indexer() == nullptr) {
    return absl::InvalidArgumentError(
        "Model FlatBuffer is missing required accent scorer tables.");
  }
  return ValidateFeatureIndexerDataImpl(accent_scorer->indexer());
}

// Validate the optional static Subako feature lookup cache before any
// upstream code can reinterpret its 16-byte entries.  FlatBuffers' structural
// verifier checks bounds and table offsets, but it does not enforce the cache
// invariants documented in feature_indexer.fbs.  In particular, malformed
// ids would later be used as weight indexes and a malformed bucket layout can
// make the fast path read an entry outside the intended bucket.
absl::Status ValidateFeatureIndexerDataImpl(
    const subako_nlp::FeatureIndexerData* indexer) {
  if (indexer == nullptr) {
    return absl::InvalidArgumentError("Model is missing a feature indexer.");
  }
  const auto hash_fn = indexer->hash_fn();
  if (hash_fn != subako_nlp::FeatureIndexerHashFunction::FARMHASH32 &&
      hash_fn != subako_nlp::FeatureIndexerHashFunction::XXHASH32 &&
      hash_fn != subako_nlp::FeatureIndexerHashFunction::XXHASH3_32) {
    return absl::InvalidArgumentError(
        "Model contains an unsupported feature hash function.");
  }

  const subako_nlp::FeatureLookupCache* cache = indexer->lookup_cache();
  // FeatureIndexer::New performs the same structural checks as the upstream
  // loader and is safe to use after the enclosing model FlatBuffer verifier.
  // Keep this validation independent of the optional lookup cache: models
  // without a cache still need their keys and weight tables checked.
  std::unique_ptr<subako_nlp::FeatureIndexer> feature_indexer =
      subako_nlp::FeatureIndexer::New(indexer);
  if (!feature_indexer->status().ok()) {
    return absl::InvalidArgumentError(absl::StrCat(
        "Invalid model feature indexer: ", feature_indexer->status().message()));
  }
  const size_t num_keys = feature_indexer->size();
  const auto* keys = indexer->keys();
  if (keys == nullptr) {
    return absl::InvalidArgumentError(
        "Model feature indexer is missing Elias--Fano keys.");
  }
  absl::StatusOr<elias_fano::Decoder> decoder =
      elias_fano::Decoder::Make(absl::MakeConstSpan(
          reinterpret_cast<const char*>(keys->data()), keys->size()));
  if (!decoder.ok()) {
    return absl::InvalidArgumentError(absl::StrCat(
        "Invalid model feature indexer keys: ", decoder.status().message()));
  }
  if (decoder->size() != num_keys) {
    return absl::InvalidArgumentError(
        "Model feature indexer key count is inconsistent.");
  }

  // FeatureIndexer::Load validates the vector lengths, but the generated
  // FlatBuffer does not constrain every quantized weight index to the
  // codebook.  A structurally valid model with an out-of-range index would
  // otherwise reach Dot()/GetWeight() and read past the codebook.  Check the
  // references while the model is still in the validated, read-only buffer.
  switch (indexer->weights_type()) {
    case subako_nlp::FeatureWeightsData::FeatureWeightsFloats: {
      const auto* weights = indexer->weights_as_FeatureWeightsFloats();
      if (weights == nullptr || weights->weights() == nullptr ||
          weights->weights()->size() != num_keys) {
        return absl::InvalidArgumentError(
            "Model has invalid floating-point feature weights.");
      }
      for (uint32_t i = 0; i < weights->weights()->size(); ++i) {
        if (!std::isfinite(weights->weights()->Get(i))) {
          return absl::InvalidArgumentError(
              "Model has a non-finite feature weight.");
        }
      }
      break;
    }
    case subako_nlp::FeatureWeightsData::FeatureWeightsQuantizedFixed8: {
      const auto* weights =
          indexer->weights_as_FeatureWeightsQuantizedFixed8();
      if (weights == nullptr || weights->codebook() == nullptr ||
          weights->weight_indices() == nullptr ||
          weights->codebook()->size() != (1u << 8) ||
          weights->weight_indices()->size() != num_keys) {
        return absl::InvalidArgumentError(
            "Model has invalid quantized 8-bit feature weights.");
      }
      for (uint32_t i = 0; i < weights->codebook()->size(); ++i) {
        if (!std::isfinite(weights->codebook()->Get(i))) {
          return absl::InvalidArgumentError(
              "Model has a non-finite weight codebook entry.");
        }
      }
      for (uint32_t i = 0; i < weights->weight_indices()->size(); ++i) {
        if (weights->weight_indices()->Get(i) >= weights->codebook()->size()) {
          return absl::InvalidArgumentError(
              "Model has an out-of-range 8-bit weight codebook index.");
        }
      }
      break;
    }
    case subako_nlp::FeatureWeightsData::FeatureWeightsQuantizedFixed16: {
      const auto* weights =
          indexer->weights_as_FeatureWeightsQuantizedFixed16();
      if (weights == nullptr || weights->codebook() == nullptr ||
          weights->weight_indices() == nullptr ||
          weights->codebook()->size() != (1u << 16) ||
          weights->weight_indices()->size() != num_keys) {
        return absl::InvalidArgumentError(
            "Model has invalid quantized 16-bit feature weights.");
      }
      for (uint32_t i = 0; i < weights->codebook()->size(); ++i) {
        if (!std::isfinite(weights->codebook()->Get(i))) {
          return absl::InvalidArgumentError(
              "Model has a non-finite weight codebook entry.");
        }
      }
      for (uint32_t i = 0; i < weights->weight_indices()->size(); ++i) {
        if (weights->weight_indices()->Get(i) >= weights->codebook()->size()) {
          return absl::InvalidArgumentError(
              "Model has an out-of-range 16-bit weight codebook index.");
        }
      }
      break;
    }
    case subako_nlp::FeatureWeightsData::NONE:
      return absl::InvalidArgumentError("Model has no feature weights.");
  }

  if (cache == nullptr) return absl::OkStatus();
  const auto* entries = cache->entries();
  if (entries == nullptr || entries->size() == 0 ||
      (entries->size() & 1u) != 0) {
    return absl::InvalidArgumentError(
        "Model feature lookup cache has an invalid entry count.");
  }
  if (cache->hash_multiplier() == 0) {
    return absl::InvalidArgumentError(
        "Model feature lookup cache has a zero hash multiplier.");
  }
  const size_t num_buckets = entries->size() / 2;
  if (!std::has_single_bit(num_buckets) || num_buckets > (size_t{1} << 26)) {
    return absl::InvalidArgumentError(
        "Model feature lookup cache has an invalid bucket count.");
  }
  if ((reinterpret_cast<uintptr_t>(entries->Data()) & 0x0Fu) != 0) {
    return absl::InvalidArgumentError(
        "Model feature lookup cache entries are not 16-byte aligned.");
  }

  const auto* raw_entries = reinterpret_cast<
      const subako_nlp::FeatureLookupCacheEntry*>(entries->Data());
  const uint32_t invalid_id = std::numeric_limits<uint32_t>::max();
  const uint32_t multiplier = cache->hash_multiplier();
  const int shift = 32 - std::countr_zero(num_buckets);
  for (size_t i = 0; i < entries->size(); ++i) {
    const uint32_t fp = raw_entries[i].fingerprint();
    const uint32_t id = raw_entries[i].id();
    if (fp == 0) {
      if (id != 0) {
        return absl::InvalidArgumentError(
            "Model feature lookup cache has a non-empty id in an empty slot.");
      }
      continue;
    }
    if (id >= num_keys && id != invalid_id) {
      return absl::InvalidArgumentError(
          "Model feature lookup cache contains an out-of-range feature id.");
    }
    const size_t expected_id = decoder->Find(fp);
    if ((id == invalid_id && expected_id != num_keys) ||
        (id != invalid_id &&
         (expected_id == num_keys || id != expected_id))) {
      return absl::InvalidArgumentError(
          "Model feature lookup cache does not match the feature keys.");
    }
    const uint32_t hashed = fp * multiplier;
    const size_t bucket =
        static_cast<size_t>(static_cast<uint64_t>(hashed) >> shift);
    if (bucket != i / 2) {
      return absl::InvalidArgumentError(
          "Model feature lookup cache contains an entry in the wrong bucket.");
    }
  }
  return absl::OkStatus();
}

// Resource-building errors from a model that passed the Verifier are still
// caused by the model bytes, so report them as INVALID_ARGUMENT.
absl::Status AsModelError(const absl::Status& s) {
  if (s.ok() || absl::IsInvalidArgument(s)) return s;
  return absl::InvalidArgumentError(
      absl::StrCat("Invalid Mecari model: ", s.message()));
}

// ---------------------------------------------------------------------------
// Token extraction (adapted from mecari_web_demo_core.cc).
// ---------------------------------------------------------------------------

struct PronPart {
  std::string pron;
  bool has_accent = false;
  bool phrase_start = false;
  uint8_t accent_type = 0;
  bool is_foreign_script = false;
};

struct TokenOut {
  std::string leading_whitespace;
  std::string surface;
  std::string normalized_surface;
  size_t orig_byte_begin = 0;
  size_t orig_byte_end = 0;
  size_t norm_byte_begin = 0;
  size_t norm_byte_end = 0;
  bool is_semiotic = false;
  std::string semiotic_type;  // empty = null
  std::vector<PronPart> pron_parts;
};

struct ByteSpan {
  size_t begin = 0;
  size_t end = 0;
};

bool IsForeignScript(absl::string_view text) {
  bool has_foreign_letter = false;
  while (!text.empty()) {
    size_t mblen = 0;
    const char32_t cp = subako_nlp::DecodeUtf8(text, &mblen);
    if (mblen == 0) break;
    text.remove_prefix(mblen);
    if (mecari::japanese_util::IsKana(cp) || cp == U'ｰ' ||
        mecari::japanese_util::IsKanji(cp)) {
      return false;
    }
    UErrorCode err = U_ZERO_ERROR;
    const UScriptCode script =
        uscript_getScript(static_cast<UChar32>(cp), &err);
    if (U_FAILURE(err)) continue;
    if (script == USCRIPT_HAN || script == USCRIPT_HIRAGANA ||
        script == USCRIPT_JAPANESE || script == USCRIPT_KATAKANA ||
        script == USCRIPT_KATAKANA_OR_HIRAGANA) {
      return false;
    }
    if (script != USCRIPT_COMMON && script != USCRIPT_INHERITED &&
        script != USCRIPT_UNKNOWN && script != USCRIPT_INVALID_CODE &&
        (U_GET_GC_MASK(static_cast<UChar32>(cp)) & U_GC_L_MASK) != 0) {
      has_foreign_letter = true;
    }
  }
  return has_foreign_letter;
}

// Maps a normalized byte span back onto the original text via `edits`.
absl::StatusOr<ByteSpan> MapNormalizedSpanToOriginalSpan(
    const icu::Edits& edits, size_t norm_begin, size_t norm_end) {
  if (!edits.hasChanges()) return ByteSpan{norm_begin, norm_end};
  if (norm_begin >= norm_end) {
    icu::Edits::Iterator it = edits.getFineIterator();
    UErrorCode err = U_ZERO_ERROR;
    const int32_t src = it.sourceIndexFromDestinationIndex(
        static_cast<int32_t>(norm_begin), err);
    if (U_FAILURE(err)) {
      return absl::InternalError(
          absl::StrCat("icu::Edits lookup failed: ", u_errorName(err)));
    }
    const size_t pos = static_cast<size_t>(src);
    return ByteSpan{pos, pos};
  }
  icu::Edits::Iterator it = edits.getFineIterator();
  UErrorCode err = U_ZERO_ERROR;
  if (!it.findDestinationIndex(static_cast<int32_t>(norm_begin), err) ||
      U_FAILURE(err)) {
    return absl::InternalError(absl::StrCat(
        "findDestinationIndex(norm_begin) failed: ", u_errorName(err)));
  }
  const size_t orig_begin =
      it.hasChange()
          ? static_cast<size_t>(it.sourceIndex())
          : static_cast<size_t>(it.sourceIndex()) +
                (norm_begin - static_cast<size_t>(it.destinationIndex()));
  const size_t last_norm = norm_end - 1;
  if (!it.findDestinationIndex(static_cast<int32_t>(last_norm), err) ||
      U_FAILURE(err)) {
    return absl::InternalError(absl::StrCat(
        "findDestinationIndex(norm_end - 1) failed: ", u_errorName(err)));
  }
  const size_t orig_end =
      it.hasChange()
          ? static_cast<size_t>(it.sourceIndex() + it.oldLength())
          : static_cast<size_t>(it.sourceIndex()) +
                (norm_end - static_cast<size_t>(it.destinationIndex()));
  return ByteSpan{orig_begin, orig_end};
}

template <bool kIncludeAccents, typename NodeT>
void AppendSubnodePronParts(const NodeT& node, std::vector<PronPart>& out) {
  const bool node_is_foreign_script =
      !node.has_semiotic_type() && IsForeignScript(node.surface());
  out.reserve(out.size() + node.subnodes.size());
  for (const auto& subnode : node.subnodes) {
    PronPart part;
    part.pron = std::string(subnode.pron());
    part.is_foreign_script = node_is_foreign_script;
    if constexpr (kIncludeAccents) {
      const std::optional<mecari::JapaneseAccentLabel> accent =
          subnode.accent();
      if (accent.has_value()) {
        part.has_accent = true;
        part.phrase_start = accent->phrase_start;
        part.accent_type = accent->type;
      }
    }
    out.push_back(std::move(part));
  }
}

template <typename NodeT, bool kIncludeAccents, typename LatticeT>
absl::Status ExtractTokens(absl::string_view raw_input,
                           absl::string_view normalized_text,
                           const icu::Edits& edits, const LatticeT& lattice,
                           absl::Span<const NodeT* const> nodes,
                           std::vector<TokenOut>* tokens,
                           std::string* trailing_whitespace) {
  tokens->reserve(nodes.size());
  const absl::string_view lattice_str = lattice.text().str();
  size_t prev_orig_end = 0;
  for (const NodeT* node : nodes) {
    const size_t norm_begin =
        static_cast<size_t>(node->surface().data() - lattice_str.data());
    const size_t norm_end = norm_begin + node->surface().size();
    if (norm_begin == norm_end && node->subnodes.empty()) continue;
    if (norm_end > normalized_text.size()) {
      return absl::InternalError("Lattice node is outside of the text.");
    }
    ABSL_ASSIGN_OR_RETURN(
        ByteSpan orig_span,
        MapNormalizedSpanToOriginalSpan(edits, norm_begin, norm_end));
    orig_span.begin = std::min(orig_span.begin, raw_input.size());
    orig_span.end = std::clamp(orig_span.end, orig_span.begin, raw_input.size());

    const absl::string_view semiotic =
        node->has_semiotic_type() ? node->semiotic_type_string()
                                  : absl::string_view();

    if (!tokens->empty() &&
        (orig_span.begin < prev_orig_end || orig_span.begin == orig_span.end)) {
      // Consecutive lattice nodes inside one indivisible icu::Edits change
      // (e.g. "㈱" -> "株式会社"): merge into the previous token.
      TokenOut& prev = tokens->back();
      prev_orig_end = std::max(prev_orig_end, orig_span.end);
      prev.orig_byte_end = prev_orig_end;
      prev.surface = std::string(raw_input.substr(
          prev.orig_byte_begin, prev_orig_end - prev.orig_byte_begin));
      prev.norm_byte_end = norm_end;
      prev.normalized_surface = std::string(normalized_text.substr(
          prev.norm_byte_begin, norm_end - prev.norm_byte_begin));
      prev.is_semiotic = prev.is_semiotic || node->has_semiotic_type();
      if (prev.semiotic_type.empty() && !semiotic.empty()) {
        prev.semiotic_type = std::string(semiotic);
      }
      AppendSubnodePronParts<kIncludeAccents>(*node, prev.pron_parts);
      continue;
    }

    const size_t token_orig_begin = std::max(prev_orig_end, orig_span.begin);
    const size_t token_orig_end = std::max(token_orig_begin, orig_span.end);

    TokenOut token;
    token.leading_whitespace = std::string(
        raw_input.substr(prev_orig_end, token_orig_begin - prev_orig_end));
    token.surface = std::string(
        raw_input.substr(token_orig_begin, token_orig_end - token_orig_begin));
    token.normalized_surface =
        std::string(normalized_text.substr(norm_begin, norm_end - norm_begin));
    token.orig_byte_begin = token_orig_begin;
    token.orig_byte_end = token_orig_end;
    token.norm_byte_begin = norm_begin;
    token.norm_byte_end = norm_end;
    token.is_semiotic = node->has_semiotic_type();
    token.semiotic_type = std::string(semiotic);
    AppendSubnodePronParts<kIncludeAccents>(*node, token.pron_parts);

    prev_orig_end = token_orig_end;
    tokens->push_back(std::move(token));
  }
  *trailing_whitespace = std::string(raw_input.substr(prev_orig_end));
  return absl::OkStatus();
}

void AppendBool(std::string* out, bool v) { out->append(v ? "true" : "false"); }

// UTF-8 byte offset -> code point offset table for `s` (entry i is valid when
// i is a code point boundary; entry s.size() is the code point count).
// Empty when `s` is ASCII-only (offsets are equal).
std::vector<uint32_t> CharIndexTable(absl::string_view s) {
  bool ascii = true;
  for (unsigned char c : s) {
    if (c >= 0x80) {
      ascii = false;
      break;
    }
  }
  std::vector<uint32_t> table;
  if (ascii) return table;
  table.resize(s.size() + 1);
  // table[i] = number of code points in s[0, i).
  uint32_t chars = 0;
  for (size_t i = 0; i < s.size(); ++i) {
    table[i] = chars;
    if ((static_cast<unsigned char>(s[i]) & 0xC0) != 0x80) ++chars;
  }
  table[s.size()] = chars;
  return table;
}

uint32_t CharAt(const std::vector<uint32_t>& table, size_t byte_offset) {
  return table.empty() ? static_cast<uint32_t>(byte_offset)
                       : table[std::min(byte_offset, table.size() - 1)];
}

// The N-best decoder returns paths as vectors of node pointers.  Mecari's
// scorer is exactly the node score (see
// JapaneseAnalyzerWithLinearNodeScorer::NBest), so summing the path nodes
// recovers the raw Viterbi path score without inventing a probability model.
// Keep this separate from the established top-1 serializer.
template <typename NodeT>
absl::StatusOr<double> PathScore(absl::Span<const NodeT* const> nodes) {
  double total = 0.0;
  // TextLatticeViterbiDecoder accumulates `gx` from EOS towards BOS.  Keep
  // the same order so the reported finite double matches the decoder's
  // floating-point ranking as closely as possible.
  for (size_t i = nodes.size(); i > 0; --i) {
    const NodeT* node = nodes[i - 1];
    if (node == nullptr || !std::isfinite(node->score)) {
      return absl::InternalError("N-best path contains a non-finite score");
    }
    total += static_cast<double>(node->score);
    if (!std::isfinite(total)) {
      return absl::InternalError("N-best path score is non-finite");
    }
  }
  return total;
}

// Everything the serializers need from one analysis.
struct AnalysisOut {
  std::string normalized_text;
  bool has_normalization_changes = false;
  std::string trailing_whitespace;
  std::vector<TokenOut> tokens;
  std::optional<double> score;
};

std::string SerializeJson(const AnalysisOut& a, bool has_pitch_accent,
                          size_t input_size) {
  std::string out;
  out.reserve(256 + input_size * 8);
  out.append("{\"normalized_text\":");
  AppendJsonString(&out, a.normalized_text);
  out.append(",\"has_normalization_changes\":");
  AppendBool(&out, a.has_normalization_changes);
  out.append(",\"has_pitch_accent\":");
  AppendBool(&out, has_pitch_accent);
  out.append(",\"trailing_whitespace\":");
  AppendJsonString(&out, a.trailing_whitespace);
  out.append(",\"tokens\":[");
  for (size_t i = 0; i < a.tokens.size(); ++i) {
    const TokenOut& t = a.tokens[i];
    if (i > 0) out.push_back(',');
    out.append("{\"surface\":");
    AppendJsonString(&out, t.surface);
    out.append(",\"normalized_surface\":");
    AppendJsonString(&out, t.normalized_surface);
    out.append(",\"leading_whitespace\":");
    AppendJsonString(&out, t.leading_whitespace);
    absl::StrAppend(&out, ",\"orig_byte_begin\":", t.orig_byte_begin,
                    ",\"orig_byte_end\":", t.orig_byte_end,
                    ",\"norm_byte_begin\":", t.norm_byte_begin,
                    ",\"norm_byte_end\":", t.norm_byte_end);
    out.append(",\"is_semiotic\":");
    AppendBool(&out, t.is_semiotic);
    out.append(",\"semiotic_type\":");
    if (t.semiotic_type.empty()) {
      out.append("null");
    } else {
      AppendJsonString(&out, t.semiotic_type);
    }
    out.append(",\"pron_parts\":[");
    for (size_t j = 0; j < t.pron_parts.size(); ++j) {
      const PronPart& p = t.pron_parts[j];
      if (j > 0) out.push_back(',');
      out.append("{\"pron\":");
      AppendJsonString(&out, p.pron);
      out.append(",\"is_special\":");
      AppendBool(&out, mecari::IsSpecialPron(p.pron));
      out.append(",\"is_foreign_script\":");
      AppendBool(&out, p.is_foreign_script);
      out.append(",\"has_accent\":");
      AppendBool(&out, p.has_accent);
      out.append(",\"phrase_start\":");
      AppendBool(&out, p.phrase_start);
      absl::StrAppend(&out, ",\"accent_type\":", p.accent_type, "}");
    }
    out.append("]}");
  }
  out.append("]}");
  return out;
}

void AppendCompactPart(std::string& out, const PronPart& p) {
  const bool special = mecari::IsSpecialPron(p.pron);
  out.push_back('[');
  AppendJsonString(&out, p.pron);
  absl::StrAppend(&out, ",",
                  (special ? 1 : 0) | (p.is_foreign_script ? 2 : 0) |
                      (p.has_accent ? 4 : 0) | (p.phrase_start ? 8 : 0),
                  ",", p.accent_type, ",[");
  if (!special && !p.pron.empty()) {
    bool first = true;
    for (mecari::MoraIterator it(
             p.pron,
             mecari::MoraIterator::kYieldNonMoraAsIndividualCodePoints);
         !it.AtEnd(); ++it) {
      if (!first) out.push_back(',');
      first = false;
      AppendJsonString(&out, *it);
    }
  }
  out.append("]]");
}

// Projections that only consume pronunciation parts need no character
// offset tables, surface strings or token metadata.
std::string SerializePartsJson(const AnalysisOut& a, bool has_pitch_accent) {
  std::string out;
  out.reserve(32 + a.normalized_text.size() * 2);
  out.push_back('[');
  AppendJsonString(&out, a.normalized_text);
  absl::StrAppend(&out, ",",
                  (a.has_normalization_changes ? 1 : 0) |
                      (has_pitch_accent ? 2 : 0),
                  ",[");
  bool first = true;
  for (const TokenOut& t : a.tokens) {
    for (const PronPart& p : t.pron_parts) {
      if (!first) out.push_back(',');
      first = false;
      AppendCompactPart(out, p);
    }
  }
  out.append("]]");
  return out;
}

// Compact JSON (mecari_capi.h, MECARI_OUTPUT_COMPACT_JSON): arrays instead of
// objects, code point offsets and moras precomputed.
std::string SerializeCompactJson(const AnalysisOut& a, bool has_pitch_accent,
                                 absl::string_view raw_input) {
  const std::vector<uint32_t> orig_chars = CharIndexTable(raw_input);
  const std::vector<uint32_t> norm_chars = CharIndexTable(a.normalized_text);
  std::string out;
  out.reserve(128 + raw_input.size() * 4);
  out.push_back('[');
  AppendJsonString(&out, a.normalized_text);
  absl::StrAppend(&out, ",",
                  (a.has_normalization_changes ? 1 : 0) |
                      (has_pitch_accent ? 2 : 0),
                  ",");
  AppendJsonString(&out, a.trailing_whitespace);
  out.append(",[");
  for (size_t i = 0; i < a.tokens.size(); ++i) {
    const TokenOut& t = a.tokens[i];
    if (i > 0) out.push_back(',');
    out.push_back('[');
    AppendJsonString(&out, t.surface);
    out.push_back(',');
    AppendJsonString(&out, t.normalized_surface);
    out.push_back(',');
    AppendJsonString(&out, t.leading_whitespace);
    absl::StrAppend(&out, ",", t.orig_byte_begin, ",", t.orig_byte_end, ",",
                    t.norm_byte_begin, ",", t.norm_byte_end, ",",
                    CharAt(orig_chars, t.orig_byte_begin), ",",
                    CharAt(orig_chars, t.orig_byte_end), ",",
                    CharAt(norm_chars, t.norm_byte_begin), ",",
                    CharAt(norm_chars, t.norm_byte_end), ",",
                    t.is_semiotic ? 1 : 0, ",");
    if (t.semiotic_type.empty()) {
      out.append("null");
    } else {
      AppendJsonString(&out, t.semiotic_type);
    }
    out.append(",[");
    for (size_t j = 0; j < t.pron_parts.size(); ++j) {
      const PronPart& p = t.pron_parts[j];
      if (j > 0) out.push_back(',');
      AppendCompactPart(out, p);
    }
    out.append("]]");
  }
  out.append("]]");
  return out;
}

// Concatenation of the non-special part prons (AnalysisResult.pron).
std::string SerializePron(const AnalysisOut& a) {
  std::string out;
  for (const TokenOut& t : a.tokens) {
    for (const PronPart& p : t.pron_parts) {
      if (!mecari::IsSpecialPron(p.pron)) out.append(p.pron);
    }
  }
  return out;
}

// Candidate token metadata intentionally uses code-point offsets, while the
// regular analysis schema retains both byte and code-point offsets elsewhere.
// This compact projection is sufficient for ambiguity review and avoids
// changing the established top-1 JSON schema.
std::string SerializeCandidateTokens(const AnalysisOut& a,
                                     absl::string_view raw_input) {
  const std::vector<uint32_t> chars = CharIndexTable(raw_input);
  std::string out("[");
  for (size_t i = 0; i < a.tokens.size(); ++i) {
    if (i != 0) out.push_back(',');
    const TokenOut& token = a.tokens[i];
    absl::StrAppend(&out, "{\"surface\":");
    AppendJsonString(&out, token.surface);
    out.append(",\"start\":");
    absl::StrAppend(&out, CharAt(chars, token.orig_byte_begin));
    out.append(",\"end\":");
    absl::StrAppend(&out, CharAt(chars, token.orig_byte_end));
    out.append(",\"pron\":");
    std::string pron;
    for (const PronPart& part : token.pron_parts) {
      if (!mecari::IsSpecialPron(part.pron)) pron.append(part.pron);
    }
    AppendJsonString(&out, pron);
    out.push_back('}');
  }
  out.push_back(']');
  return out;
}

absl::string_view PronTypeName(PronType t) {
  switch (t) {
    case PronType::kProns:
      return "prons";
    case PronType::kReadings:
      return "readings";
    case PronType::kTenji:
      return "tenji";
  }
  return "unknown";
}

}  // namespace

// ---------------------------------------------------------------------------
// Free functions.
// ---------------------------------------------------------------------------

absl::Status ValidateFeatureIndexerData(
    const subako_nlp::FeatureIndexerData* indexer) {
  return ValidateFeatureIndexerDataImpl(indexer);
}

bool IcuDataEmbedded() {
#ifdef PYMECARI_EMBED_ICU_DATA
  return true;
#else
  return false;
#endif
}

absl::Status EnsureLibraryInitialized() {
  static const LibraryInitState* const state =
      new LibraryInitState(InitLibraryOnce());
  return state->status;
}

absl::Status ValidateUtf8(absl::string_view text) {
  const auto* s = reinterpret_cast<const uint8_t*>(text.data());
  const size_t n = text.size();
  size_t i = 0;
  while (i < n) {
    const uint8_t c = s[i];
    if (c < 0x80) {
      ++i;
      continue;
    }
    size_t len;
    uint32_t cp;
    if (c >= 0xC2 && c <= 0xDF) {
      len = 2;
      cp = c & 0x1F;
    } else if (c >= 0xE0 && c <= 0xEF) {
      len = 3;
      cp = c & 0x0F;
    } else if (c >= 0xF0 && c <= 0xF4) {
      len = 4;
      cp = c & 0x07;
    } else {
      return absl::InvalidArgumentError(
          absl::StrCat("Invalid UTF-8 lead byte at byte offset ", i, "."));
    }
    if (n - i < len) {
      return absl::InvalidArgumentError(
          absl::StrCat("Truncated UTF-8 sequence at byte offset ", i, "."));
    }
    for (size_t k = 1; k < len; ++k) {
      const uint8_t cc = s[i + k];
      if ((cc & 0xC0) != 0x80) {
        return absl::InvalidArgumentError(absl::StrCat(
            "Invalid UTF-8 continuation byte at byte offset ", i + k, "."));
      }
      cp = (cp << 6) | (cc & 0x3F);
    }
    if ((len == 3 && cp < 0x800) || (len == 4 && cp < 0x10000) ||
        cp > 0x10FFFF || (cp >= 0xD800 && cp <= 0xDFFF)) {
      return absl::InvalidArgumentError(absl::StrCat(
          "Invalid UTF-8 (overlong, surrogate or out of range) at byte "
          "offset ",
          i, "."));
    }
    i += len;
  }
  return absl::OkStatus();
}

absl::StatusOr<std::string> XzDecompress(absl::string_view compressed,
                                         uint64_t max_decompressed_bytes) {
  lzma_stream strm = LZMA_STREAM_INIT;
  lzma_ret ret =
      lzma_stream_decoder(&strm, kXzDecoderMemLimitBytes, /*flags=*/0);
  if (ret != LZMA_OK) {
    lzma_end(&strm);
    return absl::InternalError(
        absl::StrCat("lzma_stream_decoder initialization failed: ", ret));
  }
  std::string out;
  std::vector<uint8_t> chunk(256 * 1024);
  strm.next_in = reinterpret_cast<const uint8_t*>(compressed.data());
  strm.avail_in = compressed.size();
  absl::Status status;
  while (true) {
    strm.next_out = chunk.data();
    strm.avail_out = chunk.size();
    ret = lzma_code(&strm, LZMA_FINISH);
    const size_t produced = chunk.size() - strm.avail_out;
    if (produced > 0) {
      if (produced > max_decompressed_bytes - out.size()) {
        status = absl::ResourceExhaustedError(absl::StrCat(
            "Decompressed XZ data exceeds the maximum allowed size (",
            max_decompressed_bytes, " bytes)."));
        break;
      }
      out.append(reinterpret_cast<const char*>(chunk.data()), produced);
    }
    if (ret == LZMA_STREAM_END) {
      if (strm.avail_in > 0) {
        status = absl::InvalidArgumentError(
            "Unexpected trailing bytes after the XZ stream end.");
      }
      break;
    }
    if (ret == LZMA_MEMLIMIT_ERROR) {
      status = absl::InvalidArgumentError(
          "XZ stream needs more decoder memory than the allowed limit.");
      break;
    }
    if (ret == LZMA_MEM_ERROR) {
      status = absl::ResourceExhaustedError("XZ decoder: out of memory.");
      break;
    }
    if (ret != LZMA_OK) {
      // LZMA_FORMAT_ERROR, LZMA_DATA_ERROR, LZMA_BUF_ERROR (truncated), ...
      status = absl::InvalidArgumentError(
          absl::StrCat("XZ decompression failed (lzma_ret ", ret,
                       "): corrupted or truncated data."));
      break;
    }
  }
  lzma_end(&strm);
  if (!status.ok()) return status;
  return out;
}

void AppendJsonString(std::string* out, absl::string_view s) {
  static constexpr char kHex[] = "0123456789abcdef";
  out->push_back('"');
  size_t run_start = 0;
  for (size_t i = 0; i < s.size(); ++i) {
    const unsigned char c = static_cast<unsigned char>(s[i]);
    if (c >= 0x20 && c != '"' && c != '\\') continue;
    out->append(s.data() + run_start, i - run_start);
    run_start = i + 1;
    if (c == '"') {
      out->append("\\\"");
    } else if (c == '\\') {
      out->append("\\\\");
    } else {
      const char esc[] = {'\\', 'u', '0', '0', kHex[c >> 4], kHex[c & 0xF]};
      out->append(esc, sizeof(esc));
    }
  }
  out->append(s.data() + run_start, s.size() - run_start);
  out->push_back('"');
}

absl::StatusOr<std::string> Normalize(absl::string_view text,
                                      bool for_braille) {
  ABSL_RETURN_IF_ERROR(EnsureLibraryInitialized());
  ABSL_RETURN_IF_ERROR(ValidateUtf8(text));
  return mecari::NormalizeAndRewrite(
      mecari::NormalizeTextOptions{.for_braille = for_braille}, text);
}

absl::StatusOr<std::string> SplitMorasJson(absl::string_view pron) {
  ABSL_RETURN_IF_ERROR(ValidateUtf8(pron));
  std::string out = "[";
  bool first = true;
  mecari::MoraIterator it(
      pron, mecari::MoraIterator::kYieldNonMoraAsIndividualCodePoints);
  for (; !it.AtEnd(); ++it) {
    if (!first) out.push_back(',');
    first = false;
    AppendJsonString(&out, *it);
  }
  out.push_back(']');
  return out;
}

// ---------------------------------------------------------------------------
// Engine.
// ---------------------------------------------------------------------------

struct Engine::Impl {
  // The analyzer keeps raw pointers into `buffer`; declare it first so it is
  // destroyed last.
  std::unique_ptr<AlignedByteBuffer> buffer;
  std::variant<std::monostate, LinearAnalyzer, PronOnlyAnalyzer> analyzer;
  // foreign_to_kana converter over the embedded model data, built on first use
  // by ForeignToKanaJson().
  mutable std::mutex foreign_to_kana_mutex;
  mutable std::optional<
      absl::StatusOr<mecari::foreign_to_kana::ForeignToKanaConverter>>
      foreign_to_kana;
};

Engine::Engine(Kind kind, PronType pron_type, std::unique_ptr<Impl> impl)
    : kind_(kind), pron_type_(pron_type), impl_(std::move(impl)) {}

bool Engine::borrows_model_bytes() const {
  return impl_ != nullptr && impl_->buffer != nullptr &&
         !impl_->buffer->owned();
}

Engine::~Engine() {
  if (impl_ != nullptr) {
    impl_->foreign_to_kana.reset();
    impl_->analyzer.emplace<std::monostate>();
    impl_->buffer.reset();
  }
}

absl::StatusOr<std::unique_ptr<Engine>> Engine::Create(
    absl::string_view model_bytes, uint64_t max_decompressed_bytes,
    CreateProfile* profile, bool borrow) {
  ABSL_RETURN_IF_ERROR(EnsureLibraryInitialized());
  if (max_decompressed_bytes == 0) {
    max_decompressed_bytes = kDefaultMaxDecompressedBytes;
  }
  if (model_bytes.empty()) {
    return absl::InvalidArgumentError("Model buffer is empty.");
  }

  std::string decompressed;
  absl::string_view raw = model_bytes;
  if (absl::StartsWith(model_bytes, kXzMagicHeader)) {
    ScopedStageTimer timer(Slot(profile, &CreateProfile::xz_ns));
    ABSL_ASSIGN_OR_RETURN(decompressed,
                          XzDecompress(model_bytes, max_decompressed_bytes));
    raw = decompressed;
  } else if (raw.size() > max_decompressed_bytes) {
    return absl::ResourceExhaustedError(
        "Model exceeds the maximum allowed size.");
  }
  if (raw.size() < flatbuffers::FlatBufferBuilder::kFileIdentifierLength + 4) {
    return absl::InvalidArgumentError("Model FlatBuffer is too small.");
  }

  if (profile != nullptr) profile->raw_bytes = raw.size();
  auto impl = std::make_unique<Impl>();
  {
    ScopedStageTimer timer(Slot(profile, &CreateProfile::copy_ns));
    if (borrow && decompressed.empty() &&
        reinterpret_cast<uintptr_t>(raw.data()) % 16 == 0) {
      impl->buffer = AlignedByteBuffer::Borrow(raw);
    } else {
      impl->buffer = std::make_unique<AlignedByteBuffer>(raw);
    }
    decompressed.clear();
    decompressed.shrink_to_fit();
  }
  const AlignedByteBuffer& buf = *impl->buffer;
  const absl::string_view identifier(
      flatbuffers::GetBufferIdentifier(buf.data()),
      flatbuffers::FlatBufferBuilder::kFileIdentifierLength);

  if (identifier ==
      mecari::JapaneseAnalyzerWithLinearNodeAndAccentScorerDataIdentifier()) {
    ScopedStageTimer verify_timer(Slot(profile, &CreateProfile::verify_ns));
    flatbuffers::Verifier verifier = MakeModelVerifier(buf);
    if (!mecari::VerifyJapaneseAnalyzerWithLinearNodeAndAccentScorerDataBuffer(
            verifier)) {
      return absl::InvalidArgumentError(
          "Corrupted or invalid Mecari linear+accent model FlatBuffer.");
    }
    const auto* model_data =
        mecari::GetJapaneseAnalyzerWithLinearNodeAndAccentScorerData(
            buf.data());
    ABSL_RETURN_IF_ERROR(ValidateLatticePopulatorData(
        model_data != nullptr ? model_data->lattice_populator_nested_root()
                              : nullptr));
    ABSL_RETURN_IF_ERROR(ValidateNodeScorerData(
        model_data != nullptr ? model_data->node_scorer_nested_root()
                              : nullptr));
    ABSL_RETURN_IF_ERROR(ValidateAccentScorerData(
        model_data != nullptr ? model_data->accent_scorer_nested_root()
                              : nullptr));
    verify_timer.Stop();
    ScopedStageTimer resources_timer(
        Slot(profile, &CreateProfile::resources_ns));
    absl::StatusOr<mecari::OwnedJapaneseAnalyzerLinearResources> resources =
        mecari::OwnedJapaneseAnalyzerLinearResources::BuildFromRoot(
            static_cast<const void*>(buf.data()), buf.size());
    ABSL_RETURN_IF_ERROR(AsModelError(resources.status()));
    // The sized upstream overload validates the outer FlatBuffer envelope.
    // Validate() then checks the remaining Elias--Fano tables and payloads
    // before any analyzer call can dereference them.
    ABSL_RETURN_IF_ERROR(AsModelError(resources->Validate()));
    resources_timer.Stop();
    ScopedStageTimer analyzer_timer(Slot(profile, &CreateProfile::analyzer_ns));
    LinearAnalyzer& analyzer =
        impl->analyzer.emplace<LinearAnalyzer>(*std::move(resources));
    ABSL_RETURN_IF_ERROR(AsModelError(analyzer.status()));
    analyzer_timer.Stop();
    const PronType pron_type = analyzer.pron_type();
    return std::unique_ptr<Engine>(
        new Engine(Kind::kLinearAccent, pron_type, std::move(impl)));
  }

  if (identifier ==
      mecari::JapaneseAnalyzerWithLinearNodeScorerDataIdentifier()) {
    ScopedStageTimer verify_timer(Slot(profile, &CreateProfile::verify_ns));
    flatbuffers::Verifier verifier = MakeModelVerifier(buf);
    if (!mecari::VerifyJapaneseAnalyzerWithLinearNodeScorerDataBuffer(
            verifier)) {
      return absl::InvalidArgumentError(
          "Corrupted or invalid Mecari linear model FlatBuffer.");
    }
    const auto* model_data =
        mecari::GetJapaneseAnalyzerWithLinearNodeScorerData(buf.data());
    ABSL_RETURN_IF_ERROR(ValidateLatticePopulatorData(
        model_data != nullptr ? model_data->lattice_populator_nested_root()
                              : nullptr));
    ABSL_RETURN_IF_ERROR(ValidateNodeScorerData(
        model_data != nullptr ? model_data->node_scorer_nested_root()
                              : nullptr));
    verify_timer.Stop();
    ScopedStageTimer resources_timer(
        Slot(profile, &CreateProfile::resources_ns));
    absl::StatusOr<mecari::OwnedJapaneseAnalyzerLinearPronOnlyResources>
        resources =
            mecari::OwnedJapaneseAnalyzerLinearPronOnlyResources::BuildFromRoot(
                static_cast<const void*>(buf.data()), buf.size());
    ABSL_RETURN_IF_ERROR(AsModelError(resources.status()));
    ABSL_RETURN_IF_ERROR(AsModelError(resources->Validate()));
    resources_timer.Stop();
    ScopedStageTimer analyzer_timer(Slot(profile, &CreateProfile::analyzer_ns));
    PronOnlyAnalyzer& analyzer =
        impl->analyzer.emplace<PronOnlyAnalyzer>(*std::move(resources));
    ABSL_RETURN_IF_ERROR(AsModelError(analyzer.status()));
    analyzer_timer.Stop();
    const PronType pron_type = analyzer.pron_type();
    return std::unique_ptr<Engine>(
        new Engine(Kind::kLinearPronOnly, pron_type, std::move(impl)));
  }

  return absl::InvalidArgumentError(
      absl::StrCat("Unsupported Mecari model FlatBuffer identifier: \"",
                   absl::CHexEscape(identifier), "\""));
}

std::string Engine::InfoJson() const {
  std::string out = "{\"has_pitch_accent\":";
  AppendBool(&out, has_pitch_accent());
  out.append(",\"pron_type\":");
  AppendJsonString(&out, PronTypeName(pron_type_));
  out.append(",\"model_kind\":");
  AppendJsonString(&out, kind_ == Kind::kLinearAccent ? "linear_accent"
                                                      : "linear_pron_only");
  out.push_back('}');
  return out;
}

absl::StatusOr<std::string> Engine::AnalyzeJson(
    absl::string_view raw_input, AnalyzeProfile* profile) const {
  return Analyze(raw_input, OutputKind::kJson, profile);
}

absl::StatusOr<std::string> Engine::AnalyzeDiagnostics(
    absl::string_view raw_input, uint64_t max_output_bytes) const {
  constexpr uint64_t kDefaultMaxOutputBytes = 1ULL << 20;
  constexpr uint64_t kMaxInputBytes = 4ULL << 20;
  const uint64_t output_limit = max_output_bytes == 0
                                    ? kDefaultMaxOutputBytes
                                    : max_output_bytes;
  if (output_limit == 0 || output_limit > (16ULL << 20)) {
    return absl::InvalidArgumentError(
        "diagnostics output limit must be between 1 and 16777216 bytes");
  }
  if (raw_input.size() > kMaxInputBytes) {
    return absl::ResourceExhaustedError(
        "diagnostics input exceeds the 4 MiB limit");
  }
  ABSL_RETURN_IF_ERROR(ValidateUtf8(raw_input));

  icu::Edits edits;
  ABSL_ASSIGN_OR_RETURN(
      std::string normalized,
      mecari::NormalizeAndRewrite(
          mecari::NormalizeTextOptions{.for_braille =
                                           (pron_type_ == PronType::kTenji)},
          raw_input, &edits));
  const absl::string_view lattice_input =
      ::mecari_util::StripTrailingWhitespace(normalized);
  mecari::AnalyzerDiagnostics diagnostics;
  if (!lattice_input.empty()) {
    ABSL_RETURN_IF_ERROR(std::visit(
        absl::Overload{
            [&](const std::monostate&) -> absl::Status {
              return absl::FailedPreconditionError("Engine is not loaded.");
            },
            [&](const LinearAnalyzer& analyzer) -> absl::Status {
              JapaneseLatticeMecari lattice;
              ABSL_ASSIGN_OR_RETURN(
                  std::vector<JapaneseNodeMecari*> best_path,
                  analyzer.Analyze(lattice_input, &lattice, &diagnostics));
              return analyzer.PredictAccents(&lattice, best_path, &diagnostics);
            },
            [&](const PronOnlyAnalyzer& analyzer) -> absl::Status {
              JapaneseLatticeMecariPronOnly lattice;
              ABSL_ASSIGN_OR_RETURN(
                  std::vector<JapaneseNodeMecariPronOnly*> best_path,
                  analyzer.Analyze(lattice_input, &lattice, &diagnostics));
              (void)best_path;
              return absl::OkStatus();
            },
        },
        impl_->analyzer));
  }

  // Keep this schema deliberately limited to upstream diagnostic messages.
  // It does not relabel model scores as probabilities or expose unstable
  // internal lattice node identities.
  std::string out = "{\"normalized_text\":";
  AppendJsonString(&out, normalized);
  out.append(",\"has_normalization_changes\":");
  AppendBool(&out, static_cast<bool>(edits.hasChanges()));
  out.append(",\"sections\":[");
  for (size_t section_index = 0; section_index < diagnostics.sections.size();
       ++section_index) {
    if (section_index != 0) out.push_back(',');
    const auto& section = diagnostics.sections[section_index];
    out.append("{\"title\":");
    AppendJsonString(&out, section.title);
    out.append(",\"messages\":[");
    for (size_t message_index = 0; message_index < section.messages.size();
         ++message_index) {
      if (message_index != 0) out.push_back(',');
      AppendJsonString(&out, section.messages[message_index].message);
    }
    out.append("]}");
  }
  out.append("]}");
  if (out.size() > output_limit) {
    return absl::ResourceExhaustedError(
        "diagnostics output exceeds the configured limit");
  }
  return out;
}

absl::StatusOr<std::string> Engine::AnalyzeNBestJson(
    absl::string_view raw_input, size_t nbest_size,
    uint64_t max_output_bytes) const {
  constexpr size_t kMaxNBest = 64;
  constexpr uint64_t kDefaultMaxOutputBytes = 1ULL << 20;
  constexpr uint64_t kMaxOutputBytes = 16ULL << 20;
  constexpr uint64_t kMaxInputBytes = 4ULL << 20;
  const uint64_t output_limit = max_output_bytes == 0
                                    ? kDefaultMaxOutputBytes
                                    : max_output_bytes;
  if (nbest_size == 0 || nbest_size > kMaxNBest) {
    return absl::InvalidArgumentError("nbest_size must be between 1 and 64");
  }
  if (output_limit == 0 || output_limit > kMaxOutputBytes) {
    return absl::InvalidArgumentError(
        "N-best output limit must be between 1 and 16777216 bytes");
  }
  if (raw_input.size() > kMaxInputBytes) {
    return absl::ResourceExhaustedError(
        "N-best input exceeds the 4 MiB limit");
  }
  ABSL_RETURN_IF_ERROR(ValidateUtf8(raw_input));

  icu::Edits edits;
  ABSL_ASSIGN_OR_RETURN(
      std::string normalized,
      mecari::NormalizeAndRewrite(
          mecari::NormalizeTextOptions{.for_braille =
                                           (pron_type_ == PronType::kTenji)},
          raw_input, &edits));
  const absl::string_view lattice_input =
      ::mecari_util::StripTrailingWhitespace(normalized);
  // A returned path is a vector of node pointers.  Bound the vector storage
  // before invoking the decoder, rather than collecting an unbounded number
  // of long paths and only then checking an output limit.  This is a
  // conservative estimate (one node per input byte) and does not affect the
  // ordinary top-1 API.
  constexpr uint64_t kMaxNBestPathBytes = 64ULL << 20;
  const uint64_t max_path_refs = kMaxNBestPathBytes / sizeof(void*);
  const uint64_t max_input_bytes_for_path =
      std::max<uint64_t>(1, lattice_input.size());
  if (nbest_size > max_path_refs / max_input_bytes_for_path) {
    return absl::ResourceExhaustedError(
        "N-best path storage estimate exceeds the 64 MiB limit");
  }
  std::vector<AnalysisOut> candidates;
  if (lattice_input.empty()) {
    AnalysisOut out;
    out.normalized_text = normalized;
    out.has_normalization_changes = static_cast<bool>(edits.hasChanges());
    out.trailing_whitespace = std::string(raw_input);
    out.score = 0.0;
    candidates.push_back(std::move(out));
  } else {
    ABSL_RETURN_IF_ERROR(std::visit(
        absl::Overload{
            [&](const std::monostate&) -> absl::Status {
              return absl::FailedPreconditionError("Engine is not loaded.");
            },
            [&](const LinearAnalyzer& analyzer) -> absl::Status {
              JapaneseLatticeMecari lattice;
              ABSL_ASSIGN_OR_RETURN(
                  std::vector<std::vector<JapaneseNodeMecari*>> paths,
                  analyzer.Analyze(lattice_input, &lattice, nbest_size,
                                   /*diagnostics=*/nullptr));
              for (const auto& path : paths) {
                ABSL_RETURN_IF_ERROR(
                    analyzer.PredictAccents(&lattice, path,
                                           /*diagnostics=*/nullptr));
                AnalysisOut out;
                out.normalized_text = normalized;
                out.has_normalization_changes =
                    static_cast<bool>(edits.hasChanges());
                ABSL_RETURN_IF_ERROR((ExtractTokens<
                    JapaneseNodeMecari, /*kIncludeAccents=*/true>(
                    raw_input, normalized, edits, lattice,
                    absl::MakeConstSpan(path), &out.tokens,
                    &out.trailing_whitespace)));
                ABSL_ASSIGN_OR_RETURN(
                    out.score,
                    PathScore<JapaneseNodeMecari>(absl::MakeConstSpan(path)));
                candidates.push_back(std::move(out));
              }
              return absl::OkStatus();
            },
            [&](const PronOnlyAnalyzer& analyzer) -> absl::Status {
              JapaneseLatticeMecariPronOnly lattice;
              ABSL_ASSIGN_OR_RETURN(
                  std::vector<std::vector<JapaneseNodeMecariPronOnly*>> paths,
                  analyzer.Analyze(lattice_input, &lattice, nbest_size,
                                   /*diagnostics=*/nullptr));
              for (const auto& path : paths) {
                AnalysisOut out;
                out.normalized_text = normalized;
                out.has_normalization_changes =
                    static_cast<bool>(edits.hasChanges());
                ABSL_RETURN_IF_ERROR((ExtractTokens<
                    JapaneseNodeMecariPronOnly, /*kIncludeAccents=*/false>(
                    raw_input, normalized, edits, lattice,
                    absl::MakeConstSpan(path), &out.tokens,
                    &out.trailing_whitespace)));
                ABSL_ASSIGN_OR_RETURN(
                    out.score, PathScore<JapaneseNodeMecariPronOnly>(
                                   absl::MakeConstSpan(path)));
                candidates.push_back(std::move(out));
              }
              return absl::OkStatus();
            },
        },
        impl_->analyzer));
  }
  if (candidates.empty()) {
    return absl::InternalError("N-best decoder returned no complete path.");
  }

  std::string out;
  out.reserve(256 + candidates.size() * 256);
  out.append("{\"normalized_text\":");
  AppendJsonString(&out, normalized);
  out.append(",\"has_normalization_changes\":");
  AppendBool(&out, static_cast<bool>(edits.hasChanges()));
  out.append(",\"has_pitch_accent\":");
  AppendBool(&out, has_pitch_accent());
  absl::StrAppend(&out, ",\"requested\":", nbest_size, ",\"returned\":",
                  candidates.size(),
                  ",\"candidate_completeness\":\"unknown\",\"candidates\":[");
  for (size_t i = 0; i < candidates.size(); ++i) {
    if (i != 0) out.push_back(',');
    out.append("{\"rank\":");
    absl::StrAppend(&out, i + 1, ",\"pron\":");
    AppendJsonString(&out, SerializePron(candidates[i]));
    out.append(",\"score\":");
    if (candidates[i].score.has_value() &&
        std::isfinite(*candidates[i].score)) {
      absl::StrAppend(&out, *candidates[i].score);
    } else {
      return absl::InternalError("N-best candidate score is unavailable");
    }
    out.append(",\"tokens\":");
    out.append(SerializeCandidateTokens(candidates[i], raw_input));
    out.append(",\"complete\":true,\"normalized_text\":");
    AppendJsonString(&out, candidates[i].normalized_text);
    out.append(",\"analysis\":");
    out.append(SerializeJson(candidates[i], has_pitch_accent(), raw_input.size()));
    out.push_back('}');
  }
  out.append("]}");
  if (out.size() > output_limit) {
    return absl::ResourceExhaustedError(
        "N-best output exceeds the configured limit");
  }
  return out;
}

absl::StatusOr<std::string> Engine::Analyze(absl::string_view raw_input,
                                            OutputKind kind,
                                            AnalyzeProfile* profile) const {
  if (kind != OutputKind::kJson && kind != OutputKind::kCompactJson &&
      kind != OutputKind::kPartsJson && kind != OutputKind::kPron) {
    return absl::InvalidArgumentError("Unknown output kind.");
  }
  if (profile != nullptr) ++profile->calls;
  {
    ScopedStageTimer timer(Slot(profile, &AnalyzeProfile::validate_ns));
    ABSL_RETURN_IF_ERROR(ValidateUtf8(raw_input));
  }

  // The plain pronunciation API needs only the ordered subnode readings.
  // Keep the token projection for diagnostics and all structured formats.
  const bool pron_only =
      kind == OutputKind::kPron &&
      std::holds_alternative<PronOnlyAnalyzer>(impl_->analyzer);
  std::string pronunciation;
  AnalysisOut a;
  icu::Edits edits;
  ScopedStageTimer normalize_timer(
      Slot(profile, &AnalyzeProfile::normalize_ns));
  ABSL_ASSIGN_OR_RETURN(
      a.normalized_text,
      mecari::NormalizeAndRewrite(
          mecari::NormalizeTextOptions{.for_braille =
                                           (pron_type_ == PronType::kTenji)},
          raw_input, pron_only ? nullptr : &edits));
  normalize_timer.Stop();

  const std::string& normalized_text = a.normalized_text;
  std::vector<TokenOut>& tokens = a.tokens;
  std::string& trailing_whitespace = a.trailing_whitespace;
  // NormalizeAndRewrite keeps trailing whitespace when for_braille is true,
  // whereas the lattice requires it to be stripped.
  const absl::string_view lattice_input =
      ::mecari_util::StripTrailingWhitespace(normalized_text);
  if (lattice_input.empty()) {
    trailing_whitespace = std::string(raw_input);
  } else {
    ABSL_RETURN_IF_ERROR(std::visit(
        absl::Overload{
            [&](const std::monostate&) -> absl::Status {
              return absl::FailedPreconditionError("Engine is not loaded.");
            },
            [&](const LinearAnalyzer& analyzer) -> absl::Status {
              JapaneseLatticeMecari lattice;
              ScopedStageTimer analyze_timer(
                  Slot(profile, &AnalyzeProfile::analyze_ns));
              ABSL_ASSIGN_OR_RETURN(
                  std::vector<JapaneseNodeMecari*> best_path,
                  analyzer.Analyze(lattice_input, &lattice,
                                   /*diagnostics=*/nullptr));
              analyze_timer.Stop();
              ScopedStageTimer accent_timer(
                  Slot(profile, &AnalyzeProfile::accent_ns));
              ABSL_RETURN_IF_ERROR(analyzer.PredictAccents(
                  &lattice, best_path, /*diagnostics=*/nullptr));
              accent_timer.Stop();
              ScopedStageTimer extract_timer(
                  Slot(profile, &AnalyzeProfile::extract_ns));
              return ExtractTokens<JapaneseNodeMecari,
                                   /*kIncludeAccents=*/true>(
                  raw_input, normalized_text, edits, lattice,
                  absl::MakeConstSpan(best_path), &tokens,
                  &trailing_whitespace);
            },
            [&](const PronOnlyAnalyzer& analyzer) -> absl::Status {
              JapaneseLatticeMecariPronOnly lattice;
              ScopedStageTimer analyze_timer(
                  Slot(profile, &AnalyzeProfile::analyze_ns));
              ABSL_ASSIGN_OR_RETURN(
                  std::vector<JapaneseNodeMecariPronOnly*> best_path,
                  analyzer.Analyze(lattice_input, &lattice,
                                   /*diagnostics=*/nullptr));
              analyze_timer.Stop();
              ScopedStageTimer extract_timer(
                  Slot(profile, &AnalyzeProfile::extract_ns));
              if (pron_only) {
                pronunciation.reserve(normalized_text.size());
                for (const auto* node : best_path) {
                  for (const auto& part : node->subnodes) {
                    if (!mecari::IsSpecialPron(part.pron()))
                      pronunciation.append(part.pron());
                  }
                }
                return absl::OkStatus();
              }
              return ExtractTokens<JapaneseNodeMecariPronOnly,
                                   /*kIncludeAccents=*/false>(
                  raw_input, normalized_text, edits, lattice,
                  absl::MakeConstSpan(best_path), &tokens,
                  &trailing_whitespace);
            },
        },
        impl_->analyzer));
  }

  a.has_normalization_changes = static_cast<bool>(edits.hasChanges());
  ScopedStageTimer serialize_timer(
      Slot(profile, &AnalyzeProfile::serialize_ns));
  switch (kind) {
    case OutputKind::kPartsJson:
      return SerializePartsJson(a, has_pitch_accent());
    case OutputKind::kCompactJson:
      return SerializeCompactJson(a, has_pitch_accent(), raw_input);
    case OutputKind::kPron:
      if (pron_only) return pronunciation;
      return SerializePron(a);
    case OutputKind::kJson:
      break;
    default:
      return absl::InvalidArgumentError("Unknown output kind.");
  }
  return SerializeJson(a, has_pitch_accent(), raw_input.size());
}

namespace {

// Same as WriteSentence() in mecari/mecari_analyze_main.cc.
absl::StatusOr<std::string> WriteCorpusSentence(
    const mecari::AnnotatedSentence& sentence, bool ltsv) {
  std::string out;
  if (ltsv) {
    for (const auto& token : sentence.tokens()) {
      ABSL_ASSIGN_OR_RETURN(
          std::string line_out,
          mecari::ToLTSV(token, mecari::kLTSVCorpusSentenceFlags));
      out.append(line_out);
      out.push_back('\n');
    }
    out.push_back('\n');
  } else {
    std::ostringstream os;
    ABSL_RETURN_IF_ERROR(mecari::SerializeMcorpusLine(sentence, &os));
    out = std::move(os).str();
  }
  return out;
}

}  // namespace

absl::StatusOr<std::string> Engine::AnalyzeEx(
    absl::string_view text, InputKind input_kind, OutputKind kind,
    uint32_t flags) const {
  constexpr uint32_t kKnownFlags = kNormalizeInput | kPredictAccents |
                                   kApplyMarkupConstraints |
                                   kIgnoreMarkupPitchAccent;
  if ((flags & ~kKnownFlags) != 0) {
    return absl::InvalidArgumentError("Unknown analyze flags.");
  }
  if (input_kind != InputKind::kPlain && input_kind != InputKind::kCorpus &&
      input_kind != InputKind::kLtsv) {
    return absl::InvalidArgumentError("Unknown input kind.");
  }
  if (input_kind == InputKind::kLtsv && kind != OutputKind::kMcorpus &&
      kind != OutputKind::kLtsv) {
    return absl::InvalidArgumentError(
        "LTSV input supports only mcorpus or ltsv output.");
  }
  if (kind != OutputKind::kJson && kind != OutputKind::kCompactJson &&
      kind != OutputKind::kPartsJson && kind != OutputKind::kPron &&
      kind != OutputKind::kMcorpus &&
      kind != OutputKind::kLtsv) {
    return absl::InvalidArgumentError("Unknown output kind.");
  }
  if (input_kind == InputKind::kPlain &&
      (flags & kIgnoreMarkupPitchAccent) != 0) {
    return absl::InvalidArgumentError(
        "ignore_markup_pitch_accent requires corpus input.");
  }
  if (input_kind == InputKind::kPlain &&
      (flags & kApplyMarkupConstraints) != 0) {
    return absl::InvalidArgumentError(
        "apply_markup_constraints requires corpus input.");
  }
  ABSL_RETURN_IF_ERROR(ValidateUtf8(text));

  const bool normalize = (flags & kNormalizeInput) != 0;
  const bool predict = (flags & kPredictAccents) != 0;
  const bool constraints = (flags & kApplyMarkupConstraints) != 0;
  const bool ignore_accent = (flags & kIgnoreMarkupPitchAccent) != 0;

  auto analyze_plain = [&](absl::string_view raw)
      -> absl::StatusOr<std::string> {
    AnalysisOut a;
    icu::Edits edits;
    if (normalize) {
      ABSL_ASSIGN_OR_RETURN(
          a.normalized_text,
          mecari::NormalizeAndRewrite(
              mecari::NormalizeTextOptions{.for_braille =
                                               (pron_type_ == PronType::kTenji)},
              raw, &edits));
    } else {
      a.normalized_text = std::string(raw);
    }
    const absl::string_view lattice_input =
        ::mecari_util::StripTrailingWhitespace(a.normalized_text);
    if (lattice_input.empty()) {
      a.trailing_whitespace = std::string(raw);
    } else {
      ABSL_RETURN_IF_ERROR(std::visit(
          absl::Overload{
              [&](const std::monostate&) -> absl::Status {
                return absl::FailedPreconditionError("Engine is not loaded.");
              },
              [&](const LinearAnalyzer& analyzer) -> absl::Status {
                JapaneseLatticeMecari lattice;
                ABSL_ASSIGN_OR_RETURN(
                    const auto nodes,
                    analyzer.Analyze(lattice_input, &lattice,
                                     /*diagnostics=*/nullptr));
                if (predict)
                  ABSL_RETURN_IF_ERROR(analyzer.PredictAccents(
                      &lattice, nodes, /*diagnostics=*/nullptr));
                return ExtractTokens<JapaneseNodeMecari,
                                     /*kIncludeAccents=*/true>(
                    raw, a.normalized_text, edits, lattice,
                    absl::MakeConstSpan(nodes), &a.tokens,
                    &a.trailing_whitespace);
              },
              [&](const PronOnlyAnalyzer& analyzer) -> absl::Status {
                JapaneseLatticeMecariPronOnly lattice;
                ABSL_ASSIGN_OR_RETURN(
                    const auto nodes,
                    analyzer.Analyze(lattice_input, &lattice,
                                     /*diagnostics=*/nullptr));
                return ExtractTokens<JapaneseNodeMecariPronOnly,
                                     /*kIncludeAccents=*/false>(
                    raw, a.normalized_text, edits, lattice,
                    absl::MakeConstSpan(nodes), &a.tokens,
                    &a.trailing_whitespace);
              },
          },
          impl_->analyzer));
    }
    a.has_normalization_changes = static_cast<bool>(edits.hasChanges());
    switch (kind) {
      case OutputKind::kPartsJson:
        return SerializePartsJson(a, has_pitch_accent());
      case OutputKind::kCompactJson:
        return SerializeCompactJson(a, has_pitch_accent(), raw);
      case OutputKind::kPron:
        return SerializePron(a);
      case OutputKind::kJson:
        return SerializeJson(a, has_pitch_accent(), raw.size());
      default:
        return absl::InvalidArgumentError("Unsupported plain output kind.");
    }
  };

  // The corpus serializers operate on AnnotatedSentence.  Keep this path
  // separate from the JSON serializers so their output remains byte-for-byte
  // compatible with the upstream CLI.
  if (kind == OutputKind::kMcorpus || kind == OutputKind::kLtsv) {
    mecari::AnnotatedSentence input;
    std::string line(text);
    if (input_kind == InputKind::kCorpus) {
      ABSL_RETURN_IF_ERROR(mecari::ParseMcorpusSentence(text, &input));
    } else if (input_kind == InputKind::kLtsv) {
      mecari::TrainingCorpus corpus;
      // Parser diagnostics can contain entire input lines.
      if (!mecari::io::LoadTrainingCorpusFromLTSVString(text, &corpus).ok()) {
        return absl::InvalidArgumentError("Invalid LTSV corpus input.");
      }
      if (corpus.sentences_size() != 1) {
        return absl::InvalidArgumentError(
            "LTSV input must contain exactly one complete sentence block.");
      }
      input = corpus.sentences(0);
    }
    if (input_kind == InputKind::kCorpus || input_kind == InputKind::kLtsv) {
      if (constraints) {
        // ProcessLineWithMarkupConstraints normalizes before removing accents.
        if (normalize || ignore_accent) {
          for (auto& token : *input.mutable_tokens()) {
            ABSL_ASSIGN_OR_RETURN(std::string normalized,
                                  mecari::NormalizeAndRewrite(token.surface()));
            token.set_surface(std::move(normalized));
          }
        }
        if (ignore_accent) {
          for (auto& token : *input.mutable_tokens())
            for (auto& part : *token.mutable_pron_parts()) part.clear_accent();
        }
      } else {
        line = mecari::Detokenize(input);
      }
    }
    mecari::AnnotatedSentence output;
    ABSL_RETURN_IF_ERROR(std::visit(
        absl::Overload{
            [&](const std::monostate&) -> absl::Status {
              return absl::FailedPreconditionError("Engine is not loaded.");
            },
            [&](const auto& analyzer) -> absl::Status {
              typename std::decay_t<decltype(analyzer)>::lattice_type lattice;
              if ((input_kind == InputKind::kCorpus ||
                   input_kind == InputKind::kLtsv) &&
                  constraints) {
                ABSL_ASSIGN_OR_RETURN(
                    const auto nodes,
                    analyzer.Analyze(input, &lattice, /*diagnostics=*/nullptr));
                if (predict)
                  ABSL_RETURN_IF_ERROR(analyzer.PredictAccents(
                      &lattice, nodes, /*diagnostics=*/nullptr));
                return mecari::PopulateAnalyzerResult(
                    lattice.text(), nodes, &output,
                    /*use_oracle_accent=*/!ignore_accent);
              }
              // ProcessLine uses ordinary normalization even for the Tenji
              // model. Braille normalization belongs to the JSON/API path.
              if (normalize) {
                ABSL_ASSIGN_OR_RETURN(line, mecari::NormalizeAndRewrite(line));
              }
              ABSL_ASSIGN_OR_RETURN(
                  const auto nodes,
                  analyzer.Analyze(line, &lattice, /*diagnostics=*/nullptr));
              if (predict)
                ABSL_RETURN_IF_ERROR(analyzer.PredictAccents(
                    &lattice, nodes, /*diagnostics=*/nullptr));
              return mecari::PopulateAnalyzerResult(lattice.text(), nodes,
                                                    &output);
            },
        },
        impl_->analyzer));
    return WriteCorpusSentence(output, kind == OutputKind::kLtsv);
  }

  // For JSON/compact/pron, retain the established serializer and support the
  // option combinations that affect plain input. Corpus constraints use the
  // same constrained analyzer path as the dedicated markup API.
  if (input_kind == InputKind::kCorpus) {
    mecari::AnnotatedSentence input;
    ABSL_RETURN_IF_ERROR(mecari::ParseMcorpusSentence(text, &input));
    if (constraints) {
      const std::string raw = mecari::Detokenize(input);
      if (normalize) {
        for (auto& token : *input.mutable_tokens()) {
          ABSL_ASSIGN_OR_RETURN(std::string normalized,
                                mecari::NormalizeAndRewrite(token.surface()));
          token.set_surface(std::move(normalized));
        }
      }
      if (ignore_accent) {
        for (auto& token : *input.mutable_tokens())
          for (auto& part : *token.mutable_pron_parts()) part.clear_accent();
      }
      AnalysisOut a;
      icu::Edits edits;
      if (normalize) {
        ABSL_ASSIGN_OR_RETURN(
            a.normalized_text,
            mecari::NormalizeAndRewrite(
                mecari::NormalizeTextOptions{.for_braille =
                                                 (pron_type_ == PronType::kTenji)},
                raw, &edits));
        if (mecari::Detokenize(input) != a.normalized_text) {
          return absl::InvalidArgumentError(
              "The annotated spans normalize differently from the whole text.");
        }
      } else {
        a.normalized_text = raw;
      }
      ABSL_RETURN_IF_ERROR(std::visit(
          absl::Overload{
              [&](const std::monostate&) -> absl::Status {
                return absl::FailedPreconditionError("Engine is not loaded.");
              },
              [&](const LinearAnalyzer& analyzer) -> absl::Status {
                JapaneseLatticeMecari lattice;
                ABSL_ASSIGN_OR_RETURN(
                    const auto nodes,
                    analyzer.Analyze(input, &lattice, /*diagnostics=*/nullptr));
                if (predict)
                  ABSL_RETURN_IF_ERROR(analyzer.PredictAccents(
                      &lattice, nodes, /*diagnostics=*/nullptr));
                return ExtractTokens<JapaneseNodeMecari,
                                     /*kIncludeAccents=*/true>(
                    raw, a.normalized_text, edits, lattice,
                    absl::MakeConstSpan(nodes), &a.tokens,
                    &a.trailing_whitespace);
              },
              [&](const PronOnlyAnalyzer& analyzer) -> absl::Status {
                JapaneseLatticeMecariPronOnly lattice;
                ABSL_ASSIGN_OR_RETURN(
                    const auto nodes,
                    analyzer.Analyze(input, &lattice, /*diagnostics=*/nullptr));
                return ExtractTokens<JapaneseNodeMecariPronOnly,
                                     /*kIncludeAccents=*/false>(
                    raw, a.normalized_text, edits, lattice,
                    absl::MakeConstSpan(nodes), &a.tokens,
                    &a.trailing_whitespace);
              },
          },
          impl_->analyzer));
      a.has_normalization_changes = static_cast<bool>(edits.hasChanges());
      switch (kind) {
        case OutputKind::kPartsJson:
          return SerializePartsJson(a, has_pitch_accent());
        case OutputKind::kCompactJson:
          return SerializeCompactJson(a, has_pitch_accent(), raw);
        case OutputKind::kPron:
          return SerializePron(a);
        case OutputKind::kJson:
          return SerializeJson(a, has_pitch_accent(), raw.size());
        default:
          return absl::InvalidArgumentError("Unsupported corpus output kind.");
      }
    }
    return analyze_plain(mecari::Detokenize(input));
  }

  return analyze_plain(text);
}

absl::StatusOr<std::string> Engine::AnalyzeCorpus(
    absl::string_view text, absl::string_view format) const {
  const bool ltsv = format == "ltsv";
  if (!ltsv && format != "mcorpus") {
    return absl::InvalidArgumentError(
        absl::StrCat("Unsupported output_format \"", absl::CHexEscape(format),
                     "\" (expected \"mcorpus\" or \"ltsv\")."));
  }
  ABSL_RETURN_IF_ERROR(ValidateUtf8(text));

  // Same as ProcessLine() in mecari/mecari_analyze_main.cc with the default
  // flags (--normalize_input --predict_accents).
  ABSL_ASSIGN_OR_RETURN(std::string line, mecari::NormalizeAndRewrite(text));
  mecari::AnnotatedSentence sentence;
  ABSL_RETURN_IF_ERROR(std::visit(
      absl::Overload{
          [&](const std::monostate&) -> absl::Status {
            return absl::FailedPreconditionError("Engine is not loaded.");
          },
          [&](const auto& analyzer) -> absl::Status {
            typename std::decay_t<decltype(analyzer)>::lattice_type lattice;
            ABSL_ASSIGN_OR_RETURN(
                const auto nodes,
                analyzer.Analyze(line, &lattice, /*diagnostics=*/nullptr));
            ABSL_RETURN_IF_ERROR(analyzer.PredictAccents(
                &lattice, nodes, /*diagnostics=*/nullptr));
            return mecari::PopulateAnalyzerResult(lattice.text(), nodes,
                                                  &sentence);
          },
      },
      impl_->analyzer));

  return WriteCorpusSentence(sentence, ltsv);
}

namespace {

// Parses one mcorpus line and applies NormalizeSentence() (and, if requested,
// RemoveAccentMarkup()) of mecari/mecari_analyze_main.cc, returning errors
// instead of aborting. `raw` receives the text of the markup.
absl::Status PrepareMarkup(absl::string_view markup, bool ignore_markup_accent,
                           mecari::AnnotatedSentence* sentence,
                           std::string* raw) {
  ABSL_RETURN_IF_ERROR(ValidateUtf8(markup));
  if (markup.find_first_of("\r\n") != absl::string_view::npos) {
    return absl::InvalidArgumentError(
        "Markup must be a single line (no CR or LF).");
  }
  mecari::AnnotatedSentence input;
  if (absl::Status s = mecari::ParseMcorpusSentence(markup, &input); !s.ok()) {
    return absl::InvalidArgumentError(
        absl::StrCat("Invalid markup: ", s.message()));
  }
  *raw = mecari::Detokenize(input);
  for (auto& token : *input.mutable_tokens()) {
    ABSL_ASSIGN_OR_RETURN(std::string normalized,
                          mecari::NormalizeAndRewrite(token.surface()));
    if (normalized.empty()) {
      // The lattice cannot hold an empty token (upstream RET_CHECKs; the
      // CLI aborts). E.g. "[ ]{sil}": whitespace normalizes to nothing.
      return absl::InvalidArgumentError(absl::StrCat(
          "Invalid markup: the span \"", absl::CHexEscape(token.surface()),
          "\" is empty after normalization."));
    }
    token.set_surface(std::move(normalized));
    if (ignore_markup_accent) {
      for (auto& pron_part : *token.mutable_pron_parts()) {
        pron_part.clear_accent();
      }
    }
  }
  *sentence = std::move(input);
  return absl::OkStatus();
}

}  // namespace

absl::StatusOr<std::string> Engine::AnalyzeMarkupCorpus(
    absl::string_view markup, absl::string_view format,
    bool ignore_markup_accent) const {
  const bool ltsv = format == "ltsv";
  if (!ltsv && format != "mcorpus") {
    return absl::InvalidArgumentError(
        absl::StrCat("Unsupported output_format \"", absl::CHexEscape(format),
                     "\" (expected \"mcorpus\" or \"ltsv\")."));
  }
  mecari::AnnotatedSentence input;
  std::string raw;
  ABSL_RETURN_IF_ERROR(
      PrepareMarkup(markup, ignore_markup_accent, &input, &raw));
  if (input.tokens_size() == 0) return WriteCorpusSentence({}, ltsv);

  // Same as ProcessLineWithMarkupConstraints() in mecari/mecari_analyze_main.cc
  // with --normalize_input --predict_accents --apply_markup_constraints.
  mecari::AnnotatedSentence sentence;
  ABSL_RETURN_IF_ERROR(std::visit(
      absl::Overload{
          [&](const std::monostate&) -> absl::Status {
            return absl::FailedPreconditionError("Engine is not loaded.");
          },
          [&](const auto& analyzer) -> absl::Status {
            typename std::decay_t<decltype(analyzer)>::lattice_type lattice;
            ABSL_ASSIGN_OR_RETURN(
                const auto nodes,
                analyzer.Analyze(input, &lattice, /*diagnostics=*/nullptr));
            ABSL_RETURN_IF_ERROR(analyzer.PredictAccents(
                &lattice, nodes, /*diagnostics=*/nullptr));
            return mecari::PopulateAnalyzerResult(
                lattice.text(), nodes, &sentence,
                /*use_oracle_accent=*/!ignore_markup_accent);
          },
      },
      impl_->analyzer));
  return WriteCorpusSentence(sentence, ltsv);
}

absl::StatusOr<std::string> Engine::AnalyzeMarkup(
    absl::string_view markup, OutputKind kind,
    bool ignore_markup_accent) const {
  if (kind != OutputKind::kJson && kind != OutputKind::kCompactJson &&
      kind != OutputKind::kPartsJson && kind != OutputKind::kPron) {
    return absl::InvalidArgumentError("Unknown output kind.");
  }
  mecari::AnnotatedSentence input;
  std::string raw;
  ABSL_RETURN_IF_ERROR(
      PrepareMarkup(markup, ignore_markup_accent, &input, &raw));

  AnalysisOut a;
  icu::Edits edits;
  ABSL_ASSIGN_OR_RETURN(a.normalized_text,
                        mecari::NormalizeAndRewrite(
                            mecari::NormalizeTextOptions{}, raw, &edits));
  const std::string lattice_text = mecari::Detokenize(input);
  if (lattice_text != a.normalized_text) {
    // Offsets are mapped through the normalization of the whole text, which
    // must then be what the lattice (normalized span by span) contains.
    return absl::InvalidArgumentError(
        "The annotated spans of the markup normalize differently from the "
        "whole text (e.g. a character sequence that normalization combines "
        "is split by an annotation); annotate a larger span.");
  }
  if (lattice_text.empty()) {
    a.trailing_whitespace = raw;
  } else {
    ABSL_RETURN_IF_ERROR(std::visit(
        absl::Overload{
            [&](const std::monostate&) -> absl::Status {
              return absl::FailedPreconditionError("Engine is not loaded.");
            },
            [&](const LinearAnalyzer& analyzer) -> absl::Status {
              JapaneseLatticeMecari lattice;
              ABSL_ASSIGN_OR_RETURN(
                  std::vector<JapaneseNodeMecari*> best_path,
                  analyzer.Analyze(input, &lattice, /*diagnostics=*/nullptr));
              ABSL_RETURN_IF_ERROR(analyzer.PredictAccents(
                  &lattice, best_path, /*diagnostics=*/nullptr));
              return ExtractTokens<JapaneseNodeMecari,
                                   /*kIncludeAccents=*/true>(
                  raw, a.normalized_text, edits, lattice,
                  absl::MakeConstSpan(best_path), &a.tokens,
                  &a.trailing_whitespace);
            },
            [&](const PronOnlyAnalyzer& analyzer) -> absl::Status {
              JapaneseLatticeMecariPronOnly lattice;
              ABSL_ASSIGN_OR_RETURN(
                  std::vector<JapaneseNodeMecariPronOnly*> best_path,
                  analyzer.Analyze(input, &lattice, /*diagnostics=*/nullptr));
              return ExtractTokens<JapaneseNodeMecariPronOnly,
                                   /*kIncludeAccents=*/false>(
                  raw, a.normalized_text, edits, lattice,
                  absl::MakeConstSpan(best_path), &a.tokens,
                  &a.trailing_whitespace);
            },
        },
        impl_->analyzer));
  }
  a.has_normalization_changes = static_cast<bool>(edits.hasChanges());
  switch (kind) {
    case OutputKind::kPartsJson:
      return SerializePartsJson(a, has_pitch_accent());
    case OutputKind::kCompactJson:
      return SerializeCompactJson(a, has_pitch_accent(), raw);
    case OutputKind::kPron:
      return SerializePron(a);
    case OutputKind::kJson:
      break;
    default:
      return absl::InvalidArgumentError("Unknown output kind.");
  }
  return SerializeJson(a, has_pitch_accent(), raw.size());
}

// ------------------------------------------------------------------------
// Auxiliary models (C ABI v1 minor 4).

namespace {

// The ForeignToKanaModelData embedded in the analysis model, or nullptr.
const mecari::foreign_to_kana::ForeignToKanaModelData* EmbeddedForeignToKana(
    Engine::Kind kind, const uint8_t* buf) {
  const mecari::JapaneseLatticePopulatorData* populator = nullptr;
  if (kind == Engine::Kind::kLinearAccent) {
    const auto* model =
        mecari::GetJapaneseAnalyzerWithLinearNodeAndAccentScorerData(buf);
    if (model != nullptr) populator = model->lattice_populator_nested_root();
  } else {
    const auto* model = mecari::GetJapaneseAnalyzerWithLinearNodeScorerData(buf);
    if (model != nullptr) populator = model->lattice_populator_nested_root();
  }
  if (populator == nullptr) return nullptr;
  return populator->foreign_to_kana_model_data_nested_root();
}

}  // namespace

absl::StatusOr<std::string> Engine::ForeignToKanaJson(
    absl::string_view text) const {
  ABSL_RETURN_IF_ERROR(ValidateUtf8(text));
  // Publish both success and failure under the same lock. The cached
  // result is immutable for the rest of the engine lifetime, so Convert
  // itself can still run concurrently.
  const auto& converter = [this]() -> const auto& {
    std::lock_guard<std::mutex> lock(impl_->foreign_to_kana_mutex);
    auto& cached = impl_->foreign_to_kana;
    if (!cached) {
      const auto* data = EmbeddedForeignToKana(kind_, impl_->buffer->data());
      if (data == nullptr) {
        cached.emplace(absl::NotFoundError(
            "This model has no embedded foreign_to_kana data."));
      } else {
        cached.emplace(
            mecari::foreign_to_kana::ForeignToKanaConverter::Create(data));
      }
    }
    return *cached;
  }();
  if (!converter.ok()) return converter.status();
  ABSL_ASSIGN_OR_RETURN(std::vector<mecari::foreign_to_kana::WordResult> words,
                        converter->Convert(text));
  std::string out = "[";
  for (size_t i = 0; i < words.size(); ++i) {
    if (i > 0) out.push_back(',');
    out.append("{\"surface\":");
    AppendJsonString(&out, words[i].surface);
    out.append(",\"pron\":");
    if (words[i].hiragana.ok()) {
      AppendJsonString(&out, *words[i].hiragana);
    } else {
      out.append("null");
    }
    out.push_back('}');
  }
  out.push_back(']');
  return out;
}

struct PronAligner::Impl {
  std::unique_ptr<AlignedByteBuffer> buffer;  // destroyed after `data`
  std::optional<mecari::japanese_pron_aligner::PronAlignerData> data;
};

PronAligner::PronAligner(std::unique_ptr<Impl> impl) : impl_(std::move(impl)) {}

PronAligner::~PronAligner() {
  if (impl_ != nullptr) {
    impl_->data.reset();
    impl_->buffer.reset();
  }
}

bool PronAligner::borrows_model_bytes() const {
  return impl_ != nullptr && impl_->buffer != nullptr &&
         !impl_->buffer->owned();
}

absl::StatusOr<std::unique_ptr<PronAligner>> PronAligner::Create(
    absl::string_view bytes, uint64_t max_decompressed_bytes, bool borrow) {
  ABSL_RETURN_IF_ERROR(EnsureLibraryInitialized());
  if (max_decompressed_bytes == 0) {
    max_decompressed_bytes = kDefaultMaxDecompressedBytes;
  }
  if (bytes.empty()) {
    return absl::InvalidArgumentError("Model buffer is empty.");
  }
  std::string decompressed;
  absl::string_view raw = bytes;
  if (absl::StartsWith(bytes, kXzMagicHeader)) {
    ABSL_ASSIGN_OR_RETURN(decompressed,
                          XzDecompress(bytes, max_decompressed_bytes));
    raw = decompressed;
  } else if (raw.size() > max_decompressed_bytes) {
    return absl::ResourceExhaustedError(
        "Model exceeds the maximum allowed size.");
  }
  auto impl = std::make_unique<Impl>();
  if (borrow && decompressed.empty() &&
      reinterpret_cast<uintptr_t>(raw.data()) % 16 == 0) {
    impl->buffer = AlignedByteBuffer::Borrow(raw);
  } else {
    impl->buffer = std::make_unique<AlignedByteBuffer>(raw);
  }
  decompressed.clear();
  decompressed.shrink_to_fit();
  // FromFlatBuffer runs the FlatBuffers Verifier on the whole buffer.
  absl::StatusOr<mecari::japanese_pron_aligner::PronAlignerData> data =
      mecari::japanese_pron_aligner::PronAlignerData::FromFlatBuffer(
          absl::MakeConstSpan(impl->buffer->data(), impl->buffer->size()));
  if (!data.ok()) {
    return absl::InvalidArgumentError(absl::StrCat(
        "Not a valid Mecari pronunciation aligner model: ",
        data.status().message()));
  }
  impl->data.emplace(*std::move(data));
  return std::unique_ptr<PronAligner>(new PronAligner(std::move(impl)));
}

absl::StatusOr<std::string> PronAligner::AlignJson(absl::string_view surface,
                                                   absl::string_view pron,
                                                   bool robust) const {
  // Upstream counts code points with .value() (aborts on invalid UTF-8).
  ABSL_RETURN_IF_ERROR(ValidateUtf8(surface));
  ABSL_RETURN_IF_ERROR(ValidateUtf8(pron));
  uint32_t cost = mecari::japanese_pron_aligner::kUnalignedCost;
  const mecari::japanese_pron_aligner::PronAlignment alignment =
      robust ? mecari::japanese_pron_aligner::GetRobustPronAlignment(
                   surface, pron, *impl_->data, &cost)
             : mecari::japanese_pron_aligner::GetPronAlignment(
                   surface, pron, *impl_->data, &cost);
  std::string out = "{\"cost\":";
  if (cost == mecari::japanese_pron_aligner::kUnalignedCost) {
    out.append("null");
  } else {
    absl::StrAppend(&out, cost);
  }
  out.append(",\"alignment\":[");
  for (size_t i = 0; i < alignment.size(); ++i) {
    if (i > 0) out.push_back(',');
    out.push_back('[');
    AppendJsonString(&out, alignment[i].first);
    out.push_back(',');
    AppendJsonString(&out, alignment[i].second);
    out.push_back(']');
  }
  out.append("]}");
  return out;
}

absl::StatusOr<std::string> PronAligner::ToPron(absl::string_view surface,
                                                absl::string_view reading,
                                                bool for_tenji) const {
  ABSL_RETURN_IF_ERROR(ValidateUtf8(surface));
  ABSL_RETURN_IF_ERROR(ValidateUtf8(reading));
  mecari::japanese_pron_converter::ToPronConversionOptions options;
  options.mode =
      for_tenji
          ? mecari::japanese_pron_converter::ToPronConversionOptions::kForTenji
          : mecari::japanese_pron_converter::ToPronConversionOptions::
                kForHyojungoTts;
  return mecari::japanese_pron_converter::ToPron(*impl_->data, surface,
                                                 reading, options);
}

}  // namespace pymecari
