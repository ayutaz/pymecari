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

#include "pymecari/mecari_capi.h"

#include <algorithm>
#include <atomic>
#include <cstddef>
#include <cstdint>
#include <cstdlib>
#include <cstring>
#include <limits>
#include <memory>
#include <new>
#include <string>
#include <vector>

#include "absl/status/status.h"
#include "absl/status/statusor.h"
#include "absl/strings/str_cat.h"
#include "absl/strings/string_view.h"
#include "mecari/japanese_moras.h"
#include "mecari/special_prons.h"
#include "pymecari_native/src/batch.h"
#include "pymecari_native/src/build_info.h"
#include "pymecari_native/src/engine.h"
#include "pymecari_native/src/foreign.h"
#include "pymecari_native/src/tenji.h"

struct MecariEngine {
  std::unique_ptr<pymecari::Engine> engine;
};

struct MecariBatch {
  pymecari::BatchResult result;
};

struct MecariPronAligner {
  std::unique_ptr<pymecari::PronAligner> aligner;
};

struct MecariTenjiAdapter {
  std::unique_ptr<pymecari::TenjiAdapter> adapter;
};

struct MecariForeignToKanaAdapter {
  std::unique_ptr<pymecari::ForeignToKanaAdapter> adapter;
};

namespace {

// Returns a malloc'ed NUL-terminated copy (released with mecari_free), or
// nullptr on allocation failure.
char* DupBytes(absl::string_view s) {
  char* p = static_cast<char*>(std::malloc(s.size() + 1));
  if (p == nullptr) return nullptr;
  if (!s.empty()) std::memcpy(p, s.data(), s.size());
  p[s.size()] = '\0';
  return p;
}

void ClearErr(char** err_msg) {
  if (err_msg != nullptr) *err_msg = nullptr;
}

int Fail(const absl::Status& status, char** err_msg) {
  if (err_msg != nullptr) {
    *err_msg = DupBytes(status.message());
  }
  const int code = static_cast<int>(status.code());
  return code == MECARI_OK ? MECARI_UNKNOWN : code;
}

int Fail(int code, absl::string_view msg, char** err_msg) {
  if (err_msg != nullptr) *err_msg = DupBytes(msg);
  return code;
}

// Hands `s` to the caller as (*out, *out_len).
int Emit(const std::string& s, char** out, size_t* out_len, char** err_msg) {
  char* p = DupBytes(s);
  if (p == nullptr) {
    return Fail(MECARI_RESOURCE_EXHAUSTED, "Out of memory.", err_msg);
  }
  *out = p;
  if (out_len != nullptr) *out_len = s.size();
  return MECARI_OK;
}

int EmitTenjiResult(const pymecari::TenjiTextConversion& result, char** out,
                    size_t* out_len, char** err_msg) {
  if (out == nullptr) {
    return Fail(MECARI_INVALID_ARGUMENT, "out_json must not be NULL.",
                err_msg);
  }
  std::string json;
  json.reserve(result.output.size() + result.edits_json.size() +
               result.diagnostics.size() + 96);
  json.append("{\"output\":");
  pymecari::AppendJsonString(&json, result.output);
  json.append(",\"edits\":");
  json.append(result.edits_json.empty() ? "[]" : result.edits_json);
  absl::StrAppend(&json, ",\"supported_prefix_bytes\":",
                  result.supported_prefix_bytes, ",\"diagnostics\":");
  if (result.diagnostics.empty()) {
    json.append("null");
  } else {
    pymecari::AppendJsonString(&json, result.diagnostics);
  }
  json.push_back('}');
  return Emit(json, out, out_len, err_msg);
}

absl::string_view View(const char* text, size_t len) {
  return len == 0 ? absl::string_view() : absl::string_view(text, len);
}

bool BadText(const char* text, size_t len) {
  return len > static_cast<size_t>(std::numeric_limits<int32_t>::max()) ||
         (text == nullptr && len != 0);
}

bool ParseOutputKind(int output_format, pymecari::Engine::OutputKind* kind) {
  switch (output_format) {
    case MECARI_OUTPUT_JSON:
      *kind = pymecari::Engine::OutputKind::kJson;
      return true;
    case MECARI_OUTPUT_COMPACT_JSON:
      *kind = pymecari::Engine::OutputKind::kCompactJson;
      return true;
    case MECARI_OUTPUT_PARTS_JSON:
      *kind = pymecari::Engine::OutputKind::kPartsJson;
      return true;
    case MECARI_OUTPUT_PRON:
      *kind = pymecari::Engine::OutputKind::kPron;
      return true;
    default:
      return false;
  }
}

std::string MakeBuildInfo() {
  std::string compiler;
#if defined(__clang__)
  compiler = absl::StrCat("clang ", __clang_major__, ".", __clang_minor__, ".",
                          __clang_patchlevel__);
#elif defined(_MSC_VER)
  compiler = absl::StrCat("msvc ", _MSC_VER);
#elif defined(__GNUC__)
  compiler = absl::StrCat("gcc ", __GNUC__, ".", __GNUC_MINOR__, ".",
                          __GNUC_PATCHLEVEL__);
#else
  compiler = "unknown";
#endif
#if defined(_LIBCPP_VERSION)
  const std::string stdlib = absl::StrCat("libc++ ", _LIBCPP_VERSION);
#elif defined(__GLIBCXX__)
  const std::string stdlib = absl::StrCat("libstdc++ ", __GLIBCXX__);
#elif defined(_MSVC_STL_VERSION)
  const std::string stdlib = absl::StrCat("msvc-stl ", _MSVC_STL_VERSION);
#else
  const std::string stdlib = "unknown";
#endif
  std::string out = absl::StrCat("{\"abi_version\":", MECARI_CAPI_ABI_VERSION,
                                 ",\"pymecari_native_version\":");
  pymecari::AppendJsonString(&out, PYMECARI_NATIVE_VERSION);
  out.append(",\"upstream_commit\":");
  pymecari::AppendJsonString(&out, PYMECARI_UPSTREAM_COMMIT);
  out.append(",\"compiler\":");
  pymecari::AppendJsonString(&out, compiler);
  out.append(",\"cxx_stdlib\":");
  pymecari::AppendJsonString(&out, stdlib);
  out.append(pymecari::IcuDataEmbedded() ? ",\"icu_data\":\"embedded\""
                                         : ",\"icu_data\":\"external\"");
  out.append("}");
  return out;
}

}  // namespace

extern "C" {

uint32_t mecari_capi_abi_version(void) { return MECARI_CAPI_ABI_VERSION; }

const char* mecari_build_info(void) {
  static const std::string* const info = new std::string(MakeBuildInfo());
  return info->c_str();
}

int mecari_engine_create(const uint8_t* data, size_t len,
                         uint64_t max_decompressed_bytes,
                         MecariEngine** out_engine, char** err_msg) {
  return mecari_engine_create_ex(data, len, max_decompressed_bytes, 0,
                                 out_engine, err_msg);
}

int mecari_engine_create_ex(const uint8_t* data, size_t len,
                            uint64_t max_decompressed_bytes, uint32_t flags,
                            MecariEngine** out_engine, char** err_msg) {
  ClearErr(err_msg);
  if (out_engine == nullptr) {
    return Fail(MECARI_INVALID_ARGUMENT, "out_engine must not be NULL.",
                err_msg);
  }
  *out_engine = nullptr;
  if (data == nullptr || len == 0) {
    return Fail(MECARI_INVALID_ARGUMENT, "Model buffer is empty.", err_msg);
  }
  if ((flags & ~MECARI_CREATE_NO_COPY) != 0) {
    return Fail(MECARI_INVALID_ARGUMENT, "Unknown flags.", err_msg);
  }
  absl::StatusOr<std::unique_ptr<pymecari::Engine>> engine =
      pymecari::Engine::Create(
          absl::string_view(reinterpret_cast<const char*>(data), len),
          max_decompressed_bytes, /*profile=*/nullptr,
          /*borrow=*/(flags & MECARI_CREATE_NO_COPY) != 0);
  if (!engine.ok()) return Fail(engine.status(), err_msg);
  auto* handle = new (std::nothrow) MecariEngine{*std::move(engine)};
  if (handle == nullptr) {
    return Fail(MECARI_RESOURCE_EXHAUSTED, "Out of memory.", err_msg);
  }
  *out_engine = handle;
  return MECARI_OK;
}

int mecari_engine_validate_model(const uint8_t* data, size_t len,
                                 uint64_t max_decompressed_bytes,
                                 uint32_t flags, char** out_json,
                                 size_t* out_len, char** err_msg) {
  ClearErr(err_msg);
  if (out_json == nullptr) {
    return Fail(MECARI_INVALID_ARGUMENT, "out_json must not be NULL.",
                err_msg);
  }
  *out_json = nullptr;
  if (data == nullptr || len == 0) {
    return Fail(MECARI_INVALID_ARGUMENT, "Model buffer is empty.", err_msg);
  }
  if (flags != 0) {
    return Fail(MECARI_INVALID_ARGUMENT, "Unknown validation flags.", err_msg);
  }
  // Engine::Create owns the complete validation path.  Do not use the
  // no-copy option here: validation must finish before the caller can release
  // or mutate its input buffer.
  absl::StatusOr<std::unique_ptr<pymecari::Engine>> engine =
      pymecari::Engine::Create(
          absl::string_view(reinterpret_cast<const char*>(data), len),
          max_decompressed_bytes, /*profile=*/nullptr, /*borrow=*/false);
  if (!engine.ok()) return Fail(engine.status(), err_msg);
  return Emit((*engine)->InfoJson(), out_json, out_len, err_msg);
}

int mecari_engine_analyze_nbest_json(const MecariEngine* engine,
                                     const char* text, size_t text_len,
                                     size_t nbest_size,
                                     uint64_t max_output_bytes,
                                     char** out_json, size_t* out_len,
                                     char** err_msg) {
  ClearErr(err_msg);
  if (engine == nullptr || engine->engine == nullptr || out_json == nullptr) {
    return Fail(MECARI_INVALID_ARGUMENT, "engine/out_json must not be NULL.",
                err_msg);
  }
  *out_json = nullptr;
  if (BadText(text, text_len)) {
    return Fail(MECARI_INVALID_ARGUMENT, "text is NULL.", err_msg);
  }
  absl::StatusOr<std::string> result = engine->engine->AnalyzeNBestJson(
      View(text, text_len), nbest_size, max_output_bytes);
  if (!result.ok()) return Fail(result.status(), err_msg);
  return Emit(*result, out_json, out_len, err_msg);
}

void mecari_engine_destroy(MecariEngine* engine) { delete engine; }

int mecari_engine_info_json(const MecariEngine* engine, char** out_json,
                            size_t* out_len, char** err_msg) {
  ClearErr(err_msg);
  if (engine == nullptr || engine->engine == nullptr || out_json == nullptr) {
    return Fail(MECARI_INVALID_ARGUMENT, "engine/out_json must not be NULL.",
                err_msg);
  }
  *out_json = nullptr;
  return Emit(engine->engine->InfoJson(), out_json, out_len, err_msg);
}

int mecari_engine_analyze_json(const MecariEngine* engine, const char* text,
                               size_t text_len, char** out_json,
                               size_t* out_len, char** err_msg) {
  ClearErr(err_msg);
  if (engine == nullptr || engine->engine == nullptr || out_json == nullptr) {
    return Fail(MECARI_INVALID_ARGUMENT, "engine/out_json must not be NULL.",
                err_msg);
  }
  *out_json = nullptr;
  if (BadText(text, text_len)) {
    return Fail(MECARI_INVALID_ARGUMENT, "text is NULL.", err_msg);
  }
  absl::StatusOr<std::string> json =
      engine->engine->AnalyzeJson(View(text, text_len));
  if (!json.ok()) return Fail(json.status(), err_msg);
  return Emit(*json, out_json, out_len, err_msg);
}

uint32_t mecari_capi_abi_minor_version(void) {
  return MECARI_CAPI_ABI_MINOR_VERSION;
}

int mecari_engine_analyze(const MecariEngine* engine, const char* text,
                          size_t text_len, int output_format, char** out,
                          size_t* out_len, char** err_msg) {
  ClearErr(err_msg);
  if (engine == nullptr || engine->engine == nullptr || out == nullptr) {
    return Fail(MECARI_INVALID_ARGUMENT, "engine/out must not be NULL.",
                err_msg);
  }
  *out = nullptr;
  if (BadText(text, text_len)) {
    return Fail(MECARI_INVALID_ARGUMENT, "text is NULL.", err_msg);
  }
  pymecari::Engine::OutputKind kind;
  if (!ParseOutputKind(output_format, &kind)) {
    return Fail(MECARI_INVALID_ARGUMENT, "Unknown output_format.", err_msg);
  }
  absl::StatusOr<std::string> result =
      engine->engine->Analyze(View(text, text_len), kind);
  if (!result.ok()) return Fail(result.status(), err_msg);
  return Emit(*result, out, out_len, err_msg);
}

int mecari_engine_analyze_ex(const MecariEngine* engine, const char* text,
                             size_t text_len, int input_format,
                             int output_format, uint32_t flags, char** out,
                             size_t* out_len, char** err_msg) {
  ClearErr(err_msg);
  if (engine == nullptr || engine->engine == nullptr || out == nullptr) {
    return Fail(MECARI_INVALID_ARGUMENT, "engine/out must not be NULL.",
                err_msg);
  }
  *out = nullptr;
  if (BadText(text, text_len)) {
    return Fail(MECARI_INVALID_ARGUMENT, "text is NULL.", err_msg);
  }
  if (input_format == MECARI_INPUT_DETECT) {
    return Fail(MECARI_INVALID_ARGUMENT,
                "input_format=detect requires a filename and is not supported "
                "by the in-memory C ABI.",
                err_msg);
  }
  pymecari::Engine::InputKind input_kind;
  if (input_format == MECARI_INPUT_PLAIN) {
    input_kind = pymecari::Engine::InputKind::kPlain;
  } else if (input_format == MECARI_INPUT_CORPUS) {
    input_kind = pymecari::Engine::InputKind::kCorpus;
  } else if (input_format == MECARI_INPUT_LTSV) {
    input_kind = pymecari::Engine::InputKind::kLtsv;
  } else {
    return Fail(MECARI_INVALID_ARGUMENT, "Unknown input_format.", err_msg);
  }
  pymecari::Engine::OutputKind kind;
  switch (output_format) {
    case MECARI_OUTPUT_JSON:
      kind = pymecari::Engine::OutputKind::kJson;
      break;
    case MECARI_OUTPUT_COMPACT_JSON:
      kind = pymecari::Engine::OutputKind::kCompactJson;
      break;
    case MECARI_OUTPUT_PARTS_JSON:
      kind = pymecari::Engine::OutputKind::kPartsJson;
      break;
    case MECARI_OUTPUT_PRON:
      kind = pymecari::Engine::OutputKind::kPron;
      break;
    case MECARI_OUTPUT_MCORPUS:
      kind = pymecari::Engine::OutputKind::kMcorpus;
      break;
    case MECARI_OUTPUT_LTSV:
      kind = pymecari::Engine::OutputKind::kLtsv;
      break;
    default:
      return Fail(MECARI_INVALID_ARGUMENT, "Unknown output_format.", err_msg);
  }
  if ((flags & ~(MECARI_ANALYZE_NORMALIZE_INPUT |
                 MECARI_ANALYZE_PREDICT_ACCENTS |
                 MECARI_ANALYZE_APPLY_MARKUP_CONSTRAINTS |
                 MECARI_ANALYZE_IGNORE_MARKUP_PITCH_ACCENT)) != 0) {
    return Fail(MECARI_INVALID_ARGUMENT, "Unknown analyze flags.", err_msg);
  }
  absl::StatusOr<std::string> result = engine->engine->AnalyzeEx(
      View(text, text_len), input_kind, kind, flags);
  if (!result.ok()) return Fail(result.status(), err_msg);
  return Emit(*result, out, out_len, err_msg);
}

int mecari_engine_analyze_diagnostics(const MecariEngine* engine,
                                      const char* text, size_t text_len,
                                      uint64_t max_output_bytes,
                                      char** out_json, size_t* out_len,
                                      char** err_msg) {
  ClearErr(err_msg);
  if (engine == nullptr || engine->engine == nullptr || out_json == nullptr) {
    return Fail(MECARI_INVALID_ARGUMENT, "engine/out_json must not be NULL.",
                err_msg);
  }
  *out_json = nullptr;
  if (BadText(text, text_len)) {
    return Fail(MECARI_INVALID_ARGUMENT, "text is NULL.", err_msg);
  }
  absl::StatusOr<std::string> result = engine->engine->AnalyzeDiagnostics(
      View(text, text_len), max_output_bytes);
  if (!result.ok()) return Fail(result.status(), err_msg);
  return Emit(*result, out_json, out_len, err_msg);
}

void mecari_cancel_flag_store(int32_t* cancel_flag, int32_t value) {
  if (cancel_flag == nullptr) return;
  std::atomic_ref<int32_t> flag(*cancel_flag);
  flag.store(value, std::memory_order_release);
}

int mecari_engine_analyze_batch(const MecariEngine* engine,
                                const char* const* texts,
                                const size_t* text_lens, size_t n,
                                int output_format, uint32_t num_threads,
                                const int32_t* cancel_flag,
                                MecariBatch** out_batch, char** err_msg) {
  ClearErr(err_msg);
  if (engine == nullptr || engine->engine == nullptr || out_batch == nullptr) {
    return Fail(MECARI_INVALID_ARGUMENT, "engine/out_batch must not be NULL.",
                err_msg);
  }
  *out_batch = nullptr;
  if (n > 0 && (texts == nullptr || text_lens == nullptr)) {
    return Fail(MECARI_INVALID_ARGUMENT, "texts/text_lens must not be NULL.",
                err_msg);
  }
  if (n > pymecari::kMaxBatchItems) {
    return Fail(MECARI_RESOURCE_EXHAUSTED,
                "batch item count exceeds the native batch limit.", err_msg);
  }
  pymecari::Engine::OutputKind kind;
  if (!ParseOutputKind(output_format, &kind)) {
    return Fail(MECARI_INVALID_ARGUMENT, "Unknown output_format.", err_msg);
  }
  std::vector<absl::string_view> views(n);
  for (size_t i = 0; i < n; ++i) {
    if (BadText(texts[i], text_lens[i])) {
      return Fail(MECARI_INVALID_ARGUMENT,
                  absl::StrCat("texts[", i, "] is NULL."), err_msg);
    }
    views[i] = View(texts[i], text_lens[i]);
  }
  auto* batch = new (std::nothrow) MecariBatch;
  if (batch == nullptr) {
    return Fail(MECARI_RESOURCE_EXHAUSTED, "Out of memory.", err_msg);
  }
  pymecari::AnalyzeBatch(*engine->engine, views, kind,
                         static_cast<int>(std::min<uint32_t>(
                             num_threads, pymecari::kMaxBatchThreads)),
                         cancel_flag, &batch->result);
  *out_batch = batch;
  return MECARI_OK;
}

size_t mecari_batch_view(const MecariBatch* batch, const int32_t** statuses,
                         const uint64_t** offsets, const char** data,
                         size_t* data_len) {
  if (batch == nullptr) {
    if (statuses != nullptr) *statuses = nullptr;
    if (offsets != nullptr) *offsets = nullptr;
    if (data != nullptr) *data = nullptr;
    if (data_len != nullptr) *data_len = 0;
    return 0;
  }
  const pymecari::BatchResult& r = batch->result;
  if (statuses != nullptr) *statuses = r.status.data();
  if (offsets != nullptr) *offsets = r.offsets.data();
  if (data != nullptr) *data = r.data.data();
  if (data_len != nullptr) *data_len = r.data.size();
  return r.status.size();
}

void mecari_batch_destroy(MecariBatch* batch) { delete batch; }

int mecari_engine_analyze_corpus(const MecariEngine* engine, const char* text,
                                 size_t text_len, const char* output_format,
                                 char** out, size_t* out_len, char** err_msg) {
  ClearErr(err_msg);
  if (engine == nullptr || engine->engine == nullptr || out == nullptr) {
    return Fail(MECARI_INVALID_ARGUMENT, "engine/out must not be NULL.",
                err_msg);
  }
  *out = nullptr;
  if (BadText(text, text_len)) {
    return Fail(MECARI_INVALID_ARGUMENT, "text is NULL.", err_msg);
  }
  const absl::string_view format =
      output_format == nullptr ? absl::string_view("mcorpus")
                               : absl::string_view(output_format);
  absl::StatusOr<std::string> result =
      engine->engine->AnalyzeCorpus(View(text, text_len), format);
  if (!result.ok()) return Fail(result.status(), err_msg);
  return Emit(*result, out, out_len, err_msg);
}

int mecari_engine_analyze_markup(const MecariEngine* engine,
                                 const char* markup, size_t markup_len,
                                 int output_format, uint32_t flags, char** out,
                                 size_t* out_len, char** err_msg) {
  ClearErr(err_msg);
  if (engine == nullptr || engine->engine == nullptr || out == nullptr) {
    return Fail(MECARI_INVALID_ARGUMENT, "engine/out must not be NULL.",
                err_msg);
  }
  *out = nullptr;
  if (BadText(markup, markup_len)) {
    return Fail(MECARI_INVALID_ARGUMENT, "markup is NULL.", err_msg);
  }
  if ((flags & ~MECARI_MARKUP_IGNORE_ACCENT) != 0) {
    return Fail(MECARI_INVALID_ARGUMENT, "Unknown flags.", err_msg);
  }
  pymecari::Engine::OutputKind kind;
  if (!ParseOutputKind(output_format, &kind)) {
    return Fail(MECARI_INVALID_ARGUMENT, "Unknown output_format.", err_msg);
  }
  absl::StatusOr<std::string> result = engine->engine->AnalyzeMarkup(
      View(markup, markup_len), kind,
      (flags & MECARI_MARKUP_IGNORE_ACCENT) != 0);
  if (!result.ok()) return Fail(result.status(), err_msg);
  return Emit(*result, out, out_len, err_msg);
}

int mecari_engine_analyze_markup_corpus(const MecariEngine* engine,
                                        const char* markup, size_t markup_len,
                                        const char* output_format,
                                        uint32_t flags, char** out,
                                        size_t* out_len, char** err_msg) {
  ClearErr(err_msg);
  if (engine == nullptr || engine->engine == nullptr || out == nullptr) {
    return Fail(MECARI_INVALID_ARGUMENT, "engine/out must not be NULL.",
                err_msg);
  }
  *out = nullptr;
  if (BadText(markup, markup_len)) {
    return Fail(MECARI_INVALID_ARGUMENT, "markup is NULL.", err_msg);
  }
  if ((flags & ~MECARI_MARKUP_IGNORE_ACCENT) != 0) {
    return Fail(MECARI_INVALID_ARGUMENT, "Unknown flags.", err_msg);
  }
  const absl::string_view format =
      output_format == nullptr ? absl::string_view("mcorpus")
                               : absl::string_view(output_format);
  absl::StatusOr<std::string> result = engine->engine->AnalyzeMarkupCorpus(
      View(markup, markup_len), format,
      (flags & MECARI_MARKUP_IGNORE_ACCENT) != 0);
  if (!result.ok()) return Fail(result.status(), err_msg);
  return Emit(*result, out, out_len, err_msg);
}

int mecari_engine_foreign_to_kana(const MecariEngine* engine,
                                  const char* text, size_t text_len,
                                  char** out_json, size_t* out_len,
                                  char** err_msg) {
  ClearErr(err_msg);
  if (engine == nullptr || engine->engine == nullptr || out_json == nullptr) {
    return Fail(MECARI_INVALID_ARGUMENT, "engine/out_json must not be NULL.",
                err_msg);
  }
  *out_json = nullptr;
  if (BadText(text, text_len)) {
    return Fail(MECARI_INVALID_ARGUMENT, "text is NULL.", err_msg);
  }
  absl::StatusOr<std::string> result =
      engine->engine->ForeignToKanaJson(View(text, text_len));
  if (!result.ok()) return Fail(result.status(), err_msg);
  return Emit(*result, out_json, out_len, err_msg);
}

int mecari_pron_aligner_create(const uint8_t* data, size_t len, uint32_t flags,
                               MecariPronAligner** out, char** err_msg) {
  ClearErr(err_msg);
  if (out == nullptr) {
    return Fail(MECARI_INVALID_ARGUMENT, "out must not be NULL.", err_msg);
  }
  *out = nullptr;
  if (data == nullptr || len == 0) {
    return Fail(MECARI_INVALID_ARGUMENT, "Model buffer is empty.", err_msg);
  }
  if ((flags & ~MECARI_CREATE_NO_COPY) != 0) {
    return Fail(MECARI_INVALID_ARGUMENT, "Unknown flags.", err_msg);
  }
  absl::StatusOr<std::unique_ptr<pymecari::PronAligner>> aligner =
      pymecari::PronAligner::Create(
          absl::string_view(reinterpret_cast<const char*>(data), len),
          /*max_decompressed_bytes=*/0,
          /*borrow=*/(flags & MECARI_CREATE_NO_COPY) != 0);
  if (!aligner.ok()) return Fail(aligner.status(), err_msg);
  auto* handle = new (std::nothrow) MecariPronAligner{*std::move(aligner)};
  if (handle == nullptr) {
    return Fail(MECARI_RESOURCE_EXHAUSTED, "Out of memory.", err_msg);
  }
  *out = handle;
  return MECARI_OK;
}

void mecari_pron_aligner_destroy(MecariPronAligner* aligner) {
  delete aligner;
}

int mecari_pron_aligner_align(const MecariPronAligner* aligner,
                              const char* surface, size_t surface_len,
                              const char* pron, size_t pron_len,
                              uint32_t flags, char** out_json, size_t* out_len,
                              char** err_msg) {
  ClearErr(err_msg);
  if (aligner == nullptr || aligner->aligner == nullptr ||
      out_json == nullptr) {
    return Fail(MECARI_INVALID_ARGUMENT, "aligner/out_json must not be NULL.",
                err_msg);
  }
  *out_json = nullptr;
  if (BadText(surface, surface_len) || BadText(pron, pron_len)) {
    return Fail(MECARI_INVALID_ARGUMENT, "surface/pron is NULL.", err_msg);
  }
  if ((flags & ~MECARI_ALIGN_ROBUST) != 0) {
    return Fail(MECARI_INVALID_ARGUMENT, "Unknown flags.", err_msg);
  }
  absl::StatusOr<std::string> result = aligner->aligner->AlignJson(
      View(surface, surface_len), View(pron, pron_len),
      (flags & MECARI_ALIGN_ROBUST) != 0);
  if (!result.ok()) return Fail(result.status(), err_msg);
  return Emit(*result, out_json, out_len, err_msg);
}

int mecari_pron_aligner_to_pron(const MecariPronAligner* aligner,
                                const char* surface, size_t surface_len,
                                const char* reading, size_t reading_len,
                                uint32_t flags, char** out, size_t* out_len,
                                char** err_msg) {
  ClearErr(err_msg);
  if (aligner == nullptr || aligner->aligner == nullptr || out == nullptr) {
    return Fail(MECARI_INVALID_ARGUMENT, "aligner/out must not be NULL.",
                err_msg);
  }
  *out = nullptr;
  if (BadText(surface, surface_len) || BadText(reading, reading_len)) {
    return Fail(MECARI_INVALID_ARGUMENT, "surface/reading is NULL.", err_msg);
  }
  if ((flags & ~MECARI_TO_PRON_TENJI) != 0) {
    return Fail(MECARI_INVALID_ARGUMENT, "Unknown flags.", err_msg);
  }
  absl::StatusOr<std::string> result = aligner->aligner->ToPron(
      View(surface, surface_len), View(reading, reading_len),
      (flags & MECARI_TO_PRON_TENJI) != 0);
  if (!result.ok()) return Fail(result.status(), err_msg);
  return Emit(*result, out, out_len, err_msg);
}

int mecari_tenji_create(const uint8_t* mecari_model_data,
                        size_t mecari_model_len,
                        const uint8_t* whitespace_model_data,
                        size_t whitespace_model_len,
                        const uint8_t* pron_aligner_data,
                        size_t pron_aligner_len,
                        uint64_t max_decompressed_bytes,
                        MecariTenjiAdapter** out, char** err_msg) {
  ClearErr(err_msg);
  if (out == nullptr) {
    return Fail(MECARI_INVALID_ARGUMENT, "out must not be NULL.", err_msg);
  }
  *out = nullptr;
  if (mecari_model_data == nullptr || mecari_model_len == 0 ||
      whitespace_model_data == nullptr || whitespace_model_len == 0) {
    return Fail(MECARI_INVALID_ARGUMENT,
                "mecari and whitespace model buffers must not be empty.",
                err_msg);
  }
  if (pron_aligner_data == nullptr && pron_aligner_len != 0) {
    return Fail(MECARI_INVALID_ARGUMENT,
                "pronunciation aligner data is NULL.", err_msg);
  }
  absl::StatusOr<std::unique_ptr<pymecari::TenjiAdapter>> adapter =
      pymecari::TenjiAdapter::Create(
          absl::string_view(reinterpret_cast<const char*>(mecari_model_data),
                            mecari_model_len),
          absl::string_view(
              reinterpret_cast<const char*>(whitespace_model_data),
              whitespace_model_len),
          View(reinterpret_cast<const char*>(pron_aligner_data),
               pron_aligner_len),
          max_decompressed_bytes);
  if (!adapter.ok()) return Fail(adapter.status(), err_msg);
  auto* handle =
      new (std::nothrow) MecariTenjiAdapter{*std::move(adapter)};
  if (handle == nullptr) {
    return Fail(MECARI_RESOURCE_EXHAUSTED, "Out of memory.", err_msg);
  }
  *out = handle;
  return MECARI_OK;
}

void mecari_tenji_destroy(MecariTenjiAdapter* adapter) { delete adapter; }

int mecari_foreign_to_kana_create(const uint8_t* model_data, size_t model_len,
                                  uint64_t max_decompressed_bytes,
                                  MecariForeignToKanaAdapter** out,
                                  char** err_msg) {
  ClearErr(err_msg);
  if (out == nullptr) {
    return Fail(MECARI_INVALID_ARGUMENT, "out must not be NULL.", err_msg);
  }
  *out = nullptr;
  if (model_data == nullptr || model_len == 0) {
    return Fail(MECARI_INVALID_ARGUMENT, "model buffer is empty.", err_msg);
  }
  absl::StatusOr<std::unique_ptr<pymecari::ForeignToKanaAdapter>> adapter =
      pymecari::ForeignToKanaAdapter::Create(
          absl::string_view(reinterpret_cast<const char*>(model_data),
                            model_len),
          max_decompressed_bytes);
  if (!adapter.ok()) return Fail(adapter.status(), err_msg);
  auto* handle = new (std::nothrow) MecariForeignToKanaAdapter{
      *std::move(adapter)};
  if (handle == nullptr) {
    return Fail(MECARI_RESOURCE_EXHAUSTED, "Out of memory.", err_msg);
  }
  *out = handle;
  return MECARI_OK;
}

void mecari_foreign_to_kana_destroy(MecariForeignToKanaAdapter* adapter) {
  delete adapter;
}

int mecari_foreign_to_kana_convert(
    const MecariForeignToKanaAdapter* adapter, const char* text, size_t text_len,
    char** out_json, size_t* out_len, char** err_msg) {
  ClearErr(err_msg);
  if (adapter == nullptr || adapter->adapter == nullptr || out_json == nullptr) {
    return Fail(MECARI_INVALID_ARGUMENT,
                "adapter/out_json must not be NULL.", err_msg);
  }
  *out_json = nullptr;
  if (BadText(text, text_len)) {
    return Fail(MECARI_INVALID_ARGUMENT, "text is NULL.", err_msg);
  }
  absl::StatusOr<std::string> result =
      adapter->adapter->ConvertJson(View(text, text_len));
  if (!result.ok()) return Fail(result.status(), err_msg);
  return Emit(*result, out_json, out_len, err_msg);
}

int mecari_tenji_kana_to_tenji(const char* kana, size_t kana_len,
                               char** out_json, size_t* out_len,
                               char** err_msg) {
  ClearErr(err_msg);
  if (out_json == nullptr) {
    return Fail(MECARI_INVALID_ARGUMENT, "out_json must not be NULL.",
                err_msg);
  }
  *out_json = nullptr;
  if (BadText(kana, kana_len)) {
    return Fail(MECARI_INVALID_ARGUMENT, "kana is NULL.", err_msg);
  }
  absl::StatusOr<pymecari::TenjiTextConversion> result =
      pymecari::TenjiAdapter::KanaToTenji(View(kana, kana_len));
  if (!result.ok()) return Fail(result.status(), err_msg);
  return EmitTenjiResult(*result, out_json, out_len, err_msg);
}

int mecari_tenji_to_hiragana(const char* tenji, size_t tenji_len,
                             char** out_json, size_t* out_len,
                             char** err_msg) {
  ClearErr(err_msg);
  if (out_json == nullptr) {
    return Fail(MECARI_INVALID_ARGUMENT, "out_json must not be NULL.",
                err_msg);
  }
  *out_json = nullptr;
  if (BadText(tenji, tenji_len)) {
    return Fail(MECARI_INVALID_ARGUMENT, "tenji is NULL.", err_msg);
  }
  absl::StatusOr<pymecari::TenjiTextConversion> result =
      pymecari::TenjiAdapter::TenjiToHiragana(View(tenji, tenji_len));
  if (!result.ok()) return Fail(result.status(), err_msg);
  return EmitTenjiResult(*result, out_json, out_len, err_msg);
}

int mecari_tenji_japanese_to_kana(const MecariTenjiAdapter* adapter,
                                  const char* text, size_t text_len,
                                  char** out_json, size_t* out_len,
                                  char** err_msg) {
  ClearErr(err_msg);
  if (adapter == nullptr || adapter->adapter == nullptr || out_json == nullptr) {
    return Fail(MECARI_INVALID_ARGUMENT, "adapter/out_json must not be NULL.",
                err_msg);
  }
  *out_json = nullptr;
  if (BadText(text, text_len)) {
    return Fail(MECARI_INVALID_ARGUMENT, "text is NULL.", err_msg);
  }
  absl::StatusOr<pymecari::TenjiTextConversion> result =
      adapter->adapter->JapaneseToKanaForTenji(View(text, text_len));
  if (!result.ok()) return Fail(result.status(), err_msg);
  return EmitTenjiResult(*result, out_json, out_len, err_msg);
}

int mecari_tenji_japanese_to_tenji(const MecariTenjiAdapter* adapter,
                                   const char* text, size_t text_len,
                                   char** out_json, size_t* out_len,
                                   char** err_msg) {
  ClearErr(err_msg);
  if (adapter == nullptr || adapter->adapter == nullptr || out_json == nullptr) {
    return Fail(MECARI_INVALID_ARGUMENT, "adapter/out_json must not be NULL.",
                err_msg);
  }
  *out_json = nullptr;
  if (BadText(text, text_len)) {
    return Fail(MECARI_INVALID_ARGUMENT, "text is NULL.", err_msg);
  }
  absl::StatusOr<pymecari::TenjiTextConversion> result =
      adapter->adapter->JapaneseToTenji(View(text, text_len));
  if (!result.ok()) return Fail(result.status(), err_msg);
  return EmitTenjiResult(*result, out_json, out_len, err_msg);
}

int mecari_normalize(const char* text, size_t text_len, int for_braille,
                     char** out, size_t* out_len, char** err_msg) {
  ClearErr(err_msg);
  if (out == nullptr) {
    return Fail(MECARI_INVALID_ARGUMENT, "out must not be NULL.", err_msg);
  }
  *out = nullptr;
  if (BadText(text, text_len)) {
    return Fail(MECARI_INVALID_ARGUMENT, "text is NULL.", err_msg);
  }
  absl::StatusOr<std::string> result =
      pymecari::Normalize(View(text, text_len), for_braille != 0);
  if (!result.ok()) return Fail(result.status(), err_msg);
  return Emit(*result, out, out_len, err_msg);
}

int mecari_split_moras_json(const char* pron, size_t pron_len,
                            char** out_json, size_t* out_len, char** err_msg) {
  ClearErr(err_msg);
  if (out_json == nullptr) {
    return Fail(MECARI_INVALID_ARGUMENT, "out_json must not be NULL.",
                err_msg);
  }
  *out_json = nullptr;
  if (BadText(pron, pron_len)) {
    return Fail(MECARI_INVALID_ARGUMENT, "pron is NULL.", err_msg);
  }
  absl::Status init = pymecari::EnsureLibraryInitialized();
  if (!init.ok()) return Fail(init, err_msg);
  absl::StatusOr<std::string> result =
      pymecari::SplitMorasJson(View(pron, pron_len));
  if (!result.ok()) return Fail(result.status(), err_msg);
  return Emit(*result, out_json, out_len, err_msg);
}

size_t mecari_count_moras(const char* pron, size_t pron_len) {
  if (BadText(pron, pron_len)) return 0;
  const absl::string_view s = View(pron, pron_len);
  if (!pymecari::ValidateUtf8(s).ok()) return 0;
  if (!pymecari::EnsureLibraryInitialized().ok()) return 0;
  return mecari::LengthInMora(s);
}

int mecari_is_special_pron(const char* pron, size_t pron_len) {
  if (BadText(pron, pron_len)) return 0;
  return mecari::IsSpecialPron(View(pron, pron_len)) ? 1 : 0;
}

void mecari_free(void* ptr) { std::free(ptr); }

}  // extern "C"
