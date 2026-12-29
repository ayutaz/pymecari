// Copyright 2026 pymecari authors.
//
// Licensed under the Apache License, Version 2.0 (the "License");
// you may not use this file except in compliance with the License.

#include <algorithm>
#include <cstddef>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <fstream>
#include <string>

#include "pymecari/mecari_capi.h"

namespace {

// Model mutation mode accepts the largest current official model plus a
// bounded amount of growth. Text-only mode (PYMECARI_FUZZ_MODEL) keeps the
// model fixed and reaches the complete analysis pipeline for every input.
constexpr size_t kMaxInputBytes = 64 << 20;
constexpr uint64_t kMaxDecompressedBytes = 64 << 20;
constexpr size_t kMaxTextBytes = 16 << 10;

MecariEngine* g_seed_engine = nullptr;
std::string g_seed_model;

void FreeBuffer(char* buffer) {
  if (buffer != nullptr) mecari_free(buffer);
}

void LoadFixedModelOnce() {
  const char* path = std::getenv("PYMECARI_FUZZ_MODEL");
  if (path == nullptr || *path == '\0') return;

  std::ifstream input(path, std::ios::binary | std::ios::ate);
  if (!input) return;
  const std::streamoff size = input.tellg();
  if (size <= 0 || static_cast<uint64_t>(size) > kMaxInputBytes) return;
  g_seed_model.resize(static_cast<size_t>(size));
  input.seekg(0, std::ios::beg);
  if (!input.read(g_seed_model.data(), size)) {
    g_seed_model.clear();
    return;
  }

  char* error = nullptr;
  (void)mecari_engine_create(
      reinterpret_cast<const uint8_t*>(g_seed_model.data()), g_seed_model.size(),
      kMaxDecompressedBytes, &g_seed_engine, &error);
  FreeBuffer(error);
  if (g_seed_engine == nullptr) g_seed_model.clear();
}

void ExerciseTextApi(const MecariEngine* engine, const uint8_t* data,
                     size_t size) {
  const size_t text_size = std::min(size, kMaxTextBytes);
  const char* text = reinterpret_cast<const char*>(data);
  char* output = nullptr;
  char* error = nullptr;
  size_t output_size = 0;

  // Invalid UTF-8 and embedded NULs are expected inputs for this harness.
  (void)mecari_engine_analyze_json(engine, text, text_size, &output,
                                   &output_size, &error);
  FreeBuffer(output);
  FreeBuffer(error);

  for (int input_format : {MECARI_INPUT_PLAIN, MECARI_INPUT_CORPUS,
                           MECARI_INPUT_DETECT}) {
    for (int output_format : {MECARI_OUTPUT_JSON, MECARI_OUTPUT_COMPACT_JSON,
                              MECARI_OUTPUT_PARTS_JSON, MECARI_OUTPUT_PRON,
                              MECARI_OUTPUT_MCORPUS,
                              MECARI_OUTPUT_LTSV}) {
      output = nullptr;
      error = nullptr;
      output_size = 0;
      (void)mecari_engine_analyze_ex(
          engine, text, text_size, input_format, output_format,
          MECARI_ANALYZE_NORMALIZE_INPUT | MECARI_ANALYZE_PREDICT_ACCENTS,
          &output, &output_size, &error);
      FreeBuffer(output);
      FreeBuffer(error);
    }
  }
}

}  // namespace

// A broken fixed-model setup must not pass by silently switching to the
// unrelated model-mutation mode. Run this check even with an empty corpus.
extern "C" int LLVMFuzzerInitialize(int*, char***) {
  const char* path = std::getenv("PYMECARI_FUZZ_MODEL");
  if (path != nullptr && *path != '\0') {
    LoadFixedModelOnce();
    if (g_seed_engine == nullptr) {
      std::fputs("could not load fixed fuzz model\n", stderr);
      std::exit(EXIT_FAILURE);
    }
  }
  return 0;
}

// This target intentionally exercises the public C ABI rather than internal
// C++ objects. It is safe to run with arbitrary bytes and is useful for both
// malformed FlatBuffers and invalid UTF-8/option combinations.
extern "C" int LLVMFuzzerTestOneInput(const uint8_t* data, size_t size) {
  if (data == nullptr || size == 0 || size > kMaxInputBytes) return 0;

  if (g_seed_engine != nullptr) {
    // Fixed-model mode fuzzes the complete text/option pipeline. This is the
    // recommended mode for coverage of valid model internals.
    ExerciseTextApi(g_seed_engine, data, size);
    return 0;
  }

  MecariEngine* engine = nullptr;
  char* error = nullptr;
  const int status = mecari_engine_create(
      data, size, kMaxDecompressedBytes, &engine, &error);
  FreeBuffer(error);
  if (status != MECARI_OK || engine == nullptr) return 0;

  ExerciseTextApi(engine, data, size);
  mecari_engine_destroy(engine);
  return 0;
}

extern "C" int LLVMFuzzerFinalize() {
  mecari_engine_destroy(g_seed_engine);
  g_seed_engine = nullptr;
  return 0;
}
