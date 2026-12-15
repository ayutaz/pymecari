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

#include <cstddef>
#include <cstdint>
#include <cstdlib>
#include <cstring>
#include <memory>
#include <new>
#include <string>

#include "absl/status/status.h"
#include "absl/status/statusor.h"
#include "absl/strings/str_cat.h"
#include "absl/strings/string_view.h"
#include "mecari/japanese_moras.h"
#include "mecari/special_prons.h"
#include "pymecari_native/src/build_info.h"
#include "pymecari_native/src/engine.h"

struct MecariEngine {
  std::unique_ptr<pymecari::Engine> engine;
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

absl::string_view View(const char* text, size_t len) {
  return len == 0 ? absl::string_view() : absl::string_view(text, len);
}

bool BadText(const char* text, size_t len) {
  return text == nullptr && len != 0;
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
  ClearErr(err_msg);
  if (out_engine == nullptr) {
    return Fail(MECARI_INVALID_ARGUMENT, "out_engine must not be NULL.",
                err_msg);
  }
  *out_engine = nullptr;
  if (data == nullptr || len == 0) {
    return Fail(MECARI_INVALID_ARGUMENT, "Model buffer is empty.", err_msg);
  }
  absl::StatusOr<std::unique_ptr<pymecari::Engine>> engine =
      pymecari::Engine::Create(
          absl::string_view(reinterpret_cast<const char*>(data), len),
          max_decompressed_bytes);
  if (!engine.ok()) return Fail(engine.status(), err_msg);
  auto* handle = new (std::nothrow) MecariEngine{*std::move(engine)};
  if (handle == nullptr) {
    return Fail(MECARI_RESOURCE_EXHAUSTED, "Out of memory.", err_msg);
  }
  *out_engine = handle;
  return MECARI_OK;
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
