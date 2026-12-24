// Copyright 2026 pymecari authors.
// Licensed under the Apache License, Version 2.0.

#include "pymecari_native/src/foreign.h"

#include <algorithm>
#include <cstring>
#include <limits>
#include <new>
#include <utility>
#include <vector>

#include "absl/status/status.h"
#include "absl/status/status_macros.h"
#include "absl/strings/string_view.h"
#include "flatbuffers/verifier.h"
#include "mecari/foreign_script/foreign_to_kana/foreign_to_kana.h"
#include "mecari/foreign_script/foreign_to_kana/foreign_to_kana_model_data.lite.fbs.h"
#include "pymecari_native/src/engine.h"

namespace pymecari {
namespace {

using Converter = mecari::foreign_to_kana::ForeignToKanaConverter;

void AlignedDelete(uint8_t* ptr) {
  ::operator delete(ptr, std::align_val_t{16});
}

std::unique_ptr<uint8_t, void (*)(uint8_t*)> CopyAligned(absl::string_view data) {
  auto* ptr = static_cast<uint8_t*>(
      ::operator new(std::max<size_t>(data.size(), 1), std::align_val_t{16},
                     std::nothrow));
  if (ptr == nullptr) return {nullptr, &AlignedDelete};
  std::memcpy(ptr, data.data(), data.size());
  return {ptr, &AlignedDelete};
}

void AppendForeignJsonString(std::string* out, absl::string_view value) {
  out->push_back('"');
  static constexpr char hex[] = "0123456789abcdef";
  for (unsigned char c : value) {
    switch (c) {
      case '"': out->append("\\\""); break;
      case '\\': out->append("\\\\"); break;
      case '\b': out->append("\\b"); break;
      case '\f': out->append("\\f"); break;
      case '\n': out->append("\\n"); break;
      case '\r': out->append("\\r"); break;
      case '\t': out->append("\\t"); break;
      default:
        if (c < 0x20) {
          out->append("\\u00");
          out->push_back(hex[c >> 4]);
          out->push_back(hex[c & 0xf]);
        } else {
          out->push_back(static_cast<char>(c));
        }
    }
  }
  out->push_back('"');
}

}  // namespace

struct ForeignToKanaAdapter::Impl {
  std::unique_ptr<uint8_t, void (*)(uint8_t*)> buffer{nullptr, &AlignedDelete};
  size_t size = 0;
  Converter converter;

  Impl(std::unique_ptr<uint8_t, void (*)(uint8_t*)> owned, size_t length,
       Converter&& value)
      : buffer(std::move(owned)), size(length), converter(std::move(value)) {}
};

ForeignToKanaAdapter::ForeignToKanaAdapter(std::unique_ptr<Impl> impl)
    : impl_(std::move(impl)) {}

ForeignToKanaAdapter::~ForeignToKanaAdapter() = default;

absl::StatusOr<std::unique_ptr<ForeignToKanaAdapter>>
ForeignToKanaAdapter::Create(absl::string_view model_bytes,
                             uint64_t max_decompressed_bytes) {
  ABSL_RETURN_IF_ERROR(EnsureLibraryInitialized());
  if (model_bytes.empty()) {
    return absl::InvalidArgumentError("foreign_to_kana model is empty");
  }
  const uint64_t limit = max_decompressed_bytes == 0
                             ? kDefaultMaxDecompressedBytes
                             : max_decompressed_bytes;
  constexpr absl::string_view kXzMagic("\xfd" "7zXZ\x00", 6);
  std::string raw;
  if (model_bytes.size() >= kXzMagic.size() &&
      model_bytes.substr(0, kXzMagic.size()) == kXzMagic) {
    ABSL_ASSIGN_OR_RETURN(raw, XzDecompress(model_bytes, limit));
  } else {
    raw.assign(model_bytes.data(), model_bytes.size());
  }
  if (raw.empty()) return absl::InvalidArgumentError("foreign model is empty");
  if (raw.size() > limit) {
    return absl::ResourceExhaustedError("foreign model exceeds the size limit");
  }
  auto buffer = CopyAligned(raw);
  if (!buffer) {
    return absl::ResourceExhaustedError(
        "Out of memory allocating foreign model buffer");
  }
  flatbuffers::Verifier verifier(buffer.get(), raw.size());
  if (!mecari::foreign_to_kana::VerifyForeignToKanaModelDataBuffer(verifier)) {
    return absl::InvalidArgumentError("invalid foreign_to_kana FlatBuffer");
  }
  if (!mecari::foreign_to_kana::ForeignToKanaModelDataBufferHasIdentifier(
          buffer.get())) {
    return absl::InvalidArgumentError("foreign model has an invalid identifier");
  }
  const auto* root = mecari::foreign_to_kana::GetForeignToKanaModelData(
      buffer.get());
  ABSL_ASSIGN_OR_RETURN(Converter converter, Converter::Create(root));
  auto* impl_ptr = new (std::nothrow)
      Impl(std::move(buffer), raw.size(), std::move(converter));
  if (impl_ptr == nullptr) {
    return absl::ResourceExhaustedError("Out of memory creating foreign model");
  }
  auto impl = std::unique_ptr<Impl>(impl_ptr);
  auto* adapter = new (std::nothrow) ForeignToKanaAdapter(std::move(impl));
  if (adapter == nullptr) {
    return absl::ResourceExhaustedError("Out of memory creating foreign adapter");
  }
  return std::unique_ptr<ForeignToKanaAdapter>(adapter);
}

absl::StatusOr<std::string> ForeignToKanaAdapter::ConvertJson(
    absl::string_view text) const {
  if (text.size() > std::numeric_limits<int32_t>::max()) {
    return absl::ResourceExhaustedError("foreign input is too large");
  }
  ABSL_RETURN_IF_ERROR(ValidateUtf8(text));
  ABSL_ASSIGN_OR_RETURN(auto words, impl_->converter.Convert(text));
  std::string out = "[";
  for (size_t i = 0; i < words.size(); ++i) {
    if (i != 0) out.push_back(',');
    out.append("{\"surface\":");
    AppendForeignJsonString(&out, words[i].surface);
    out.append(",\"pron\":");
    if (words[i].hiragana.ok()) {
      AppendForeignJsonString(&out, *words[i].hiragana);
    } else {
      out.append("null");
    }
    out.push_back('}');
  }
  out.push_back(']');
  return out;
}

}  // namespace pymecari
