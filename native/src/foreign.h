// Copyright 2026 pymecari authors.
// Licensed under the Apache License, Version 2.0.

#ifndef PYMECARI_NATIVE_FOREIGN_H_
#define PYMECARI_NATIVE_FOREIGN_H_

#include <cstdint>
#include <memory>
#include <string>

#include "absl/status/statusor.h"
#include "absl/strings/string_view.h"

namespace pymecari {

// Standalone wrapper for Mecari's ForeignToKanaModelData. The model is kept in
// an owned, 16-byte aligned buffer for the lifetime of the converter. This is
// deliberately separate from Engine: the auxiliary model is not implicitly
// loaded by normal analysis and can be released independently.
class ForeignToKanaAdapter {
 public:
  static absl::StatusOr<std::unique_ptr<ForeignToKanaAdapter>> Create(
      absl::string_view model_bytes, uint64_t max_decompressed_bytes);
  ~ForeignToKanaAdapter();

  ForeignToKanaAdapter(const ForeignToKanaAdapter&) = delete;
  ForeignToKanaAdapter& operator=(const ForeignToKanaAdapter&) = delete;

  absl::StatusOr<std::string> ConvertJson(absl::string_view text) const;

 private:
  struct Impl;
  explicit ForeignToKanaAdapter(std::unique_ptr<Impl> impl);
  std::unique_ptr<Impl> impl_;
};

}  // namespace pymecari

#endif  // PYMECARI_NATIVE_FOREIGN_H_
