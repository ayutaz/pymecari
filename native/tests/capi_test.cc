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
// Tests of the mecari_capi C ABI. Model-dependent tests read
// $MECARI_TEST_MODEL_DIR/mecari_<name>.bin or .bin.xz and are skipped without it.

#include <atomic>
#include <cstddef>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <fstream>
#include <iterator>
#include <limits>
#include <optional>
#include <random>
#include <string>
#include <thread>
#include <utility>
#include <vector>

#include "absl/types/span.h"
#include "gtest/gtest.h"
#include "lzma.h"
#include "mecari/japanese_model_linear.lite.fbs.h"
#include "mecari/japanese_model_linear_pron_only.lite.fbs.h"
#include "pymecari/mecari_capi.h"
#include "pymecari_native/src/batch.h"
#include "pymecari_native/src/engine.h"
#include "subako_nlp/structured_perceptron/feature_indexer.h"

#if defined(__APPLE__)
#include <mach/mach.h>
#elif defined(__linux__)
#include <unistd.h>
#endif

// Clang's ASan allocator has an explicit purge hook.  Keep the RSS assertion
// at the same 40 MiB threshold on ordinary builds, but remove allocator
// quarantine retained before each measurement when sanitizer instrumentation
// is active.  The workload itself still runs with the default quarantine, so
// this does not reduce ASan's use-after-free detection during the test.
#if defined(__has_feature)
#if __has_feature(address_sanitizer)
#define PYMECARI_ADDRESS_SANITIZER 1
#endif
#endif
#if defined(__SANITIZE_ADDRESS__)
#define PYMECARI_ADDRESS_SANITIZER 1
#endif
#ifndef PYMECARI_ADDRESS_SANITIZER
#define PYMECARI_ADDRESS_SANITIZER 0
#endif
#if PYMECARI_ADDRESS_SANITIZER
#include <sanitizer/allocator_interface.h>
#endif

namespace {

// FlatBuffers models with a static Subako lookup cache require a 16-byte
// aligned base.  This storage makes the alignment requirement explicit in the
// no-copy tests instead of relying on the allocator's incidental alignment.
struct alignas(16) AlignedModelStorage {
  std::byte bytes[16];
};

std::optional<std::string> ReadFile(const std::string& path) {
  std::ifstream f(path, std::ios::binary);
  if (!f) return std::nullopt;
  return std::string(std::istreambuf_iterator<char>(f), {});
}

std::string ModelDir() {
  const char* d = std::getenv("MECARI_TEST_MODEL_DIR");
  return d == nullptr ? "" : d;
}

std::optional<std::string> ReadModel(const std::string& name) {
  const std::string dir = ModelDir();
  if (dir.empty()) return std::nullopt;
  // Current releases publish raw `.bin` models; older test caches contain
  // `.bin.xz`. Prefer the compressed fixture when both are present so the
  // corruption tests retain their CRC path, while accepting either format.
  if (auto compressed = ReadFile(dir + "/mecari_" + name + ".bin.xz")) {
    return compressed;
  }
  return ReadFile(dir + "/mecari_" + name + ".bin");
}

#define REQUIRE_MODEL(var, name)                                      \
  std::optional<std::string> var = ReadModel(name);                   \
  if (!var.has_value()) {                                             \
    GTEST_SKIP() << "MECARI_TEST_MODEL_DIR not set or model missing"; \
  }

size_t CurrentRssBytes() {
#if defined(__APPLE__)
  mach_task_basic_info info;
  mach_msg_type_number_t count = MACH_TASK_BASIC_INFO_COUNT;
  if (task_info(mach_task_self(), MACH_TASK_BASIC_INFO,
                reinterpret_cast<task_info_t>(&info), &count) != KERN_SUCCESS) {
    return 0;
  }
  return info.resident_size;
#elif defined(__linux__)
  std::ifstream f("/proc/self/statm");
  size_t pages = 0, resident = 0;
  f >> pages >> resident;
  return resident * static_cast<size_t>(sysconf(_SC_PAGESIZE));
#else
  return 0;
#endif
}

void PurgeSanitizerAllocator() {
#if PYMECARI_ADDRESS_SANITIZER
  __sanitizer_purge_allocator();
#endif
}

struct CallResult {
  int rc = -1;
  std::string out;
  std::string err;
};

CallResult Take(int rc, char* out, size_t len, char* err) {
  CallResult r;
  r.rc = rc;
  if (out != nullptr) r.out.assign(out, len);
  if (err != nullptr) r.err = err;
  mecari_free(out);
  mecari_free(err);
  return r;
}

CallResult Create(const std::string& data, MecariEngine** engine,
                  uint64_t max_bytes = 0) {
  char* err = nullptr;
  const int rc = mecari_engine_create(
      reinterpret_cast<const uint8_t*>(data.data()), data.size(), max_bytes,
      engine, &err);
  return Take(rc, nullptr, 0, err);
}

CallResult ValidateModel(const std::string& data, uint64_t max_bytes = 0) {
  char* out = nullptr;
  char* err = nullptr;
  size_t len = 0;
  const int rc = mecari_engine_validate_model(
      reinterpret_cast<const uint8_t*>(data.data()), data.size(), max_bytes, 0,
      &out, &len, &err);
  return Take(rc, out, len, err);
}

CallResult Analyze(const MecariEngine* engine, const std::string& text) {
  char* out = nullptr;
  char* err = nullptr;
  size_t len = 0;
  const int rc = mecari_engine_analyze_json(engine, text.data(), text.size(),
                                            &out, &len, &err);
  if (rc == MECARI_OK) EXPECT_EQ(err, nullptr);
  return Take(rc, out, len, err);
}

CallResult AnalyzeNBest(const MecariEngine* engine, const std::string& text,
                        size_t nbest_size, uint64_t max_output_bytes = 0) {
  char* out = nullptr;
  char* err = nullptr;
  size_t len = 0;
  const int rc = mecari_engine_analyze_nbest_json(
      engine, text.data(), text.size(), nbest_size, max_output_bytes, &out,
      &len, &err);
  return Take(rc, out, len, err);
}

CallResult Corpus(const MecariEngine* engine, const std::string& text,
                  const char* fmt) {
  char* out = nullptr;
  char* err = nullptr;
  size_t len = 0;
  const int rc = mecari_engine_analyze_corpus(engine, text.data(), text.size(),
                                              fmt, &out, &len, &err);
  return Take(rc, out, len, err);
}

std::string XzCompress(const std::string& in) {
  std::string out(lzma_stream_buffer_bound(in.size()), '\0');
  size_t pos = 0;
  const lzma_ret ret = lzma_easy_buffer_encode(
      6, LZMA_CHECK_CRC64, nullptr, reinterpret_cast<const uint8_t*>(in.data()),
      in.size(), reinterpret_cast<uint8_t*>(out.data()), &pos, out.size());
  EXPECT_EQ(ret, LZMA_OK);
  out.resize(pos);
  return out;
}

std::string XzDecompressForTest(const std::string& in);

std::string RandomBytes(size_t n, uint32_t seed) {
  std::mt19937 rng(seed);
  std::string s(n, '\0');
  for (char& c : s) c = static_cast<char>(rng() & 0xFF);
  return s;
}

void ExpectModelRejected(const std::string& data, const char* what,
                         int expected = MECARI_INVALID_ARGUMENT,
                         uint64_t max_bytes = 0) {
  MecariEngine* engine = reinterpret_cast<MecariEngine*>(0x1);
  const CallResult r = Create(data, &engine, max_bytes);
  EXPECT_EQ(r.rc, expected) << what << ": " << r.err;
  EXPECT_FALSE(r.err.empty()) << what;
  EXPECT_EQ(engine, nullptr) << what;
  mecari_engine_destroy(engine);
}

const std::vector<std::string>& Sentences() {
  static const auto* const kSentences = new std::vector<std::string>{
      "今日はいい天気です。",
      "東京都庁は新宿区にあります。",
      "2026年12月15日 10:30に3.14kgの荷物が届いた。",
      "彼は「明日行く」と言った。",
      "Pythonでmecariを使う。",
      "㈱テスト ½ ①",
      "雨ニモマケズ風ニモマケズ",
      "👍🏽 絵文字",
      "  前後に空白  ",
      "ｶﾞｷﾞｸﾞ",
      "",
      "あいうえおかきくけこさしすせそ",
  };
  return *kSentences;
}

// ---------------------------------------------------------------------------
// No model required.
// ---------------------------------------------------------------------------

TEST(CapiTest, AbiAndBuildInfo) {
  EXPECT_EQ(mecari_capi_abi_version(), MECARI_CAPI_ABI_VERSION);
  const std::string info = mecari_build_info();
  EXPECT_NE(info.find("\"abi_version\":1"), std::string::npos) << info;
  EXPECT_NE(info.find("\"upstream_commit\":"), std::string::npos) << info;
  EXPECT_NE(info.find("\"icu_data\":\"embedded\""), std::string::npos) << info;
}

TEST(CapiTest, Utf8Validation) {
  EXPECT_TRUE(pymecari::ValidateUtf8("").ok());
  EXPECT_TRUE(pymecari::ValidateUtf8(std::string("a\0b", 3)).ok());
  EXPECT_TRUE(pymecari::ValidateUtf8("今日👍🏽\xF4\x8F\xBF\xBF").ok());
  for (const char* bad :
       {"\xFF", "\xC0\xAF", "\xC1\xBF", "\xE0\x80\xAF", "\xED\xA0\x80",
        "\xED\xBF\xBF", "\xF0\x80\x80\xAF", "\xF4\x90\x80\x80", "\xF5\x80\x80\x80",
        "\xE3\x81", "ab\xE3", "\x80", "\xC3\x28"}) {
    EXPECT_FALSE(pymecari::ValidateUtf8(bad).ok()) << bad;
  }
}

TEST(CapiTest, JsonEscape) {
  std::string out;
  pymecari::AppendJsonString(&out, std::string("a\"\\\n\x01\0z日", 10));
  EXPECT_EQ(out, std::string("\"a\\\"\\\\\\u000a\\u0001\\u0000z日\""));
}

TEST(CapiTest, NormalizeAndMoras) {
  char* out = nullptr;
  char* err = nullptr;
  size_t len = 0;
  const std::string in = "ｶﾞｷﾞｸﾞ  ＡＢＣ  ";
  // Function arguments may be evaluated in either order. Fill the output
  // parameters before passing their values and ownership to Take.
  int rc = mecari_normalize(in.data(), in.size(), 0, &out, &len, &err);
  CallResult r = Take(rc, out, len, err);
  ASSERT_EQ(r.rc, MECARI_OK) << r.err;
  EXPECT_EQ(r.out, "ガギグ ABC");

  const std::string bad = "\xFF";
  out = err = nullptr;
  rc = mecari_normalize(bad.data(), bad.size(), 0, &out, &len, &err);
  r = Take(rc, out, len, err);
  EXPECT_EQ(r.rc, MECARI_INVALID_ARGUMENT);
  EXPECT_FALSE(r.err.empty());

  const std::string pron = "きょーわ";
  out = err = nullptr;
  rc = mecari_split_moras_json(pron.data(), pron.size(), &out, &len, &err);
  r = Take(rc, out, len, err);
  ASSERT_EQ(r.rc, MECARI_OK) << r.err;
  EXPECT_EQ(r.out, "[\"きょ\",\"ー\",\"わ\"]");
  EXPECT_EQ(mecari_count_moras(pron.data(), pron.size()), 3u);
  EXPECT_EQ(mecari_count_moras(bad.data(), bad.size()), 0u);
  EXPECT_EQ(mecari_is_special_pron("∅", strlen("∅")), 1);
  EXPECT_EQ(mecari_is_special_pron("*", 1), 1);
  EXPECT_EQ(mecari_is_special_pron("sil", 3), 1);
  EXPECT_EQ(mecari_is_special_pron("きょー", strlen("きょー")), 0);
}

TEST(CapiTest, NullArguments) {
  char* err = nullptr;
  EXPECT_EQ(mecari_engine_create(nullptr, 0, 0, nullptr, &err),
            MECARI_INVALID_ARGUMENT);
  mecari_free(err);
  MecariEngine* engine = nullptr;
  err = nullptr;
  EXPECT_EQ(mecari_engine_create(nullptr, 10, 0, &engine, &err),
            MECARI_INVALID_ARGUMENT);
  EXPECT_EQ(engine, nullptr);
  mecari_free(err);
  char* out = nullptr;
  size_t len = 0;
  err = nullptr;
  EXPECT_EQ(mecari_engine_analyze_json(nullptr, "a", 1, &out, &len, &err),
            MECARI_INVALID_ARGUMENT);
  mecari_free(err);
  err = nullptr;
  EXPECT_EQ(mecari_engine_analyze_nbest_json(nullptr, "a", 1, 1, 0, &out,
                                             &len, &err),
            MECARI_INVALID_ARGUMENT);
  mecari_free(err);
  err = nullptr;
  EXPECT_EQ(mecari_normalize(nullptr, 5, 0, &out, &len, &err),
            MECARI_INVALID_ARGUMENT);
  mecari_free(err);
  // err_msg may be NULL.
  EXPECT_EQ(mecari_normalize(nullptr, 5, 0, &out, &len, nullptr),
            MECARI_INVALID_ARGUMENT);
  mecari_engine_destroy(nullptr);
  mecari_free(nullptr);
}

TEST(CapiTest, CorruptModelsWithoutRealModel) {
  ExpectModelRejected(std::string(), "empty");
  ExpectModelRejected("x", "one byte");
  ExpectModelRejected(RandomBytes(1 << 20, 1), "random 1 MiB");
  ExpectModelRejected(std::string("\xFD" "7zXZ\x00", 6), "xz magic only");
  ExpectModelRejected(std::string("\xFD" "7zXZ\x00", 6) + RandomBytes(4096, 2),
                      "xz magic + garbage");
  ExpectModelRejected(XzCompress(RandomBytes(1 << 16, 3)),
                      "valid xz of garbage");
  ExpectModelRejected(XzCompress(""), "valid xz of nothing");
  // Over the output cap -> RESOURCE_EXHAUSTED (bounded decompression).
  ExpectModelRejected(XzCompress(std::string(4 << 20, 'A')), "xz bomb",
                      MECARI_RESOURCE_EXHAUSTED, /*max_bytes=*/1 << 20);
  // Valid xz stream followed by trailing bytes.
  ExpectModelRejected(XzCompress(RandomBytes(100, 4)) + "junk",
                      "xz trailing junk");
}

// ---------------------------------------------------------------------------
// With models.
// ---------------------------------------------------------------------------

TEST(CapiModelTest, CorruptRealModels) {
  REQUIRE_MODEL(xz, "readings");
  const bool compressed =
      xz->size() >= 6 && std::memcmp(xz->data(), "\xFD" "7zXZ\x00", 6) == 0;
  std::string raw = XzDecompressForTest(*xz);
  ASSERT_FALSE(raw.empty());

  // Always exercise the XZ integrity path.  When the fixture comes from a
  // current raw `.bin` release, create one temporary compressed copy for this
  // test only; no generated model is committed or used by other tests.
  const std::string compressed_fixture = compressed ? *xz : XzCompress(raw);
  for (const double frac : {0.0001, 0.1, 0.5, 0.99}) {
    ExpectModelRejected(
        compressed_fixture.substr(
            0, static_cast<size_t>(compressed_fixture.size() * frac)),
        "truncated xz");
  }
  std::string flipped = compressed_fixture;
  flipped[flipped.size() / 2] ^= 0x55;
  ExpectModelRejected(flipped, "flipped xz");
  // Raw FlatBuffer truncated at various points.
  for (const double frac : {0.0, 0.01, 0.5, 0.999}) {
    ExpectModelRejected(raw.substr(0, 8 + static_cast<size_t>(
                                             (raw.size() - 8) * frac)),
                        "truncated raw");
  }
  // Only the root offset + file identifier are right; the rest is garbage.
  ExpectModelRejected(raw.substr(0, 8) + RandomBytes(1 << 20, 5),
                      "identifier + garbage");
  ExpectModelRejected(XzCompress(raw.substr(0, 8) + RandomBytes(1 << 16, 6)),
                      "xz(identifier + garbage)");
  // Random identifier with the real payload.
  std::string wrong_id = raw;
  std::memcpy(wrong_id.data() + 4, "ZZZZ", 4);
  ExpectModelRejected(wrong_id, "unknown identifier");
  // Bounded decompression of the generated compressed fixture.
  ExpectModelRejected(compressed_fixture, "max_decompressed_bytes",
                      MECARI_RESOURCE_EXHAUSTED, /*max_bytes=*/1 << 20);

  // The raw (uncompressed) model is accepted too.
  MecariEngine* engine = nullptr;
  const CallResult ok = Create(raw, &engine);
  ASSERT_EQ(ok.rc, MECARI_OK) << ok.err;
  EXPECT_EQ(Analyze(engine, "今日").rc, MECARI_OK);
  mecari_engine_destroy(engine);
}

TEST(CapiModelTest, ValidateModelRejectsCorruptionAndReportsMetadata) {
  REQUIRE_MODEL(xz, "readings");
  const std::string raw = XzDecompressForTest(*xz);
  ASSERT_FALSE(raw.empty());

  const CallResult valid = ValidateModel(raw);
  ASSERT_EQ(valid.rc, MECARI_OK) << valid.err;
  EXPECT_FALSE(valid.out.empty());
  EXPECT_NE(valid.out.find("model_kind"), std::string::npos);

  const std::string truncated = raw.substr(0, raw.size() / 2);
  const CallResult bad_truncated = ValidateModel(truncated);
  EXPECT_EQ(bad_truncated.rc, MECARI_INVALID_ARGUMENT) << bad_truncated.err;
  EXPECT_TRUE(bad_truncated.out.empty());
  EXPECT_FALSE(bad_truncated.err.empty());

  std::string wrong_id = raw;
  ASSERT_GE(wrong_id.size(), 8u);
  std::memcpy(wrong_id.data() + 4, "ZZZZ", 4);
  const CallResult bad_header = ValidateModel(wrong_id);
  EXPECT_EQ(bad_header.rc, MECARI_INVALID_ARGUMENT) << bad_header.err;
  EXPECT_TRUE(bad_header.out.empty());
  EXPECT_FALSE(bad_header.err.empty());

  const CallResult over_limit = ValidateModel(raw, raw.size() - 1);
  EXPECT_EQ(over_limit.rc, MECARI_RESOURCE_EXHAUSTED) << over_limit.err;
  EXPECT_TRUE(over_limit.out.empty());
}

class PerModelTest : public ::testing::TestWithParam<const char*> {};

TEST_P(PerModelTest, AnalyzeEdgeInputs) {
  REQUIRE_MODEL(xz, GetParam());
  MecariEngine* engine = nullptr;
  ASSERT_EQ(Create(*xz, &engine).rc, MECARI_OK);

  const std::vector<std::string> inputs = {
      "",
      " ",
      " \t\n\r　",
      "\n",
      std::string("\0", 1),
      std::string("今日\0は", 10),
      "\x01\x02\x7F",
      "👍🏽👨‍👩‍👧🇯🇵",
      "が́",
      "́あ",
      "葛\U000E0100城市",
      "﻿￿￾\U0010FFFF",
      "㈱①½㍻ⅷ",
      "2026年12月15日 10:30に3.14kgと1/2を$300で",
      "https://example.com/a?b=1",
      "Hello世界Привет안녕하세요مرحبا",
      std::string(30000, '9'),
      [] {
        std::string s;
        for (int i = 0; i < 20000; ++i) s += "あ ";
        return s;
      }(),
  };
  for (const std::string& in : inputs) {
    const CallResult r = Analyze(engine, in);
    EXPECT_EQ(r.rc, MECARI_OK) << "[" << in.substr(0, 40) << "] " << r.err;
    EXPECT_EQ(r.out.front(), '{');
    EXPECT_EQ(r.out.back(), '}');
    EXPECT_EQ(r.out.size(), strlen(r.out.c_str()));  // no raw NUL in JSON
    for (const char* fmt : {"mcorpus", "ltsv"}) {
      const CallResult c = Corpus(engine, in, fmt);
      EXPECT_EQ(c.rc, MECARI_OK) << fmt << " " << c.err;
    }
  }
  for (const std::string& bad :
       {std::string("\xFF"), std::string("\xED\xA0\x80"),
        std::string("ab\xE3\x81"), std::string("\xC0\xAF")}) {
    const CallResult r = Analyze(engine, bad);
    EXPECT_EQ(r.rc, MECARI_INVALID_ARGUMENT);
    EXPECT_FALSE(r.err.empty());
    EXPECT_TRUE(r.out.empty());
    EXPECT_EQ(Corpus(engine, bad, "mcorpus").rc, MECARI_INVALID_ARGUMENT);
  }
  EXPECT_EQ(Corpus(engine, "abc", "xml").rc, MECARI_INVALID_ARGUMENT);
  mecari_engine_destroy(engine);
}

TEST_P(PerModelTest, RejectsOversizedTextBeforePointerDereference) {
  REQUIRE_MODEL(xz, GetParam());
  MecariEngine* engine = nullptr;
  ASSERT_EQ(Create(*xz, &engine).rc, MECARI_OK);

  // The pointer is deliberately invalid.  The length check must reject it
  // before constructing a string_view or touching the pointed-to memory.
  const char* poison = reinterpret_cast<const char*>(uintptr_t{1});
  const size_t too_large =
      static_cast<size_t>(std::numeric_limits<int32_t>::max()) + 1;
  char* out = nullptr;
  char* err = nullptr;
  size_t out_len = 0;
  EXPECT_EQ(mecari_engine_analyze_json(engine, poison, too_large, &out,
                                       &out_len, &err),
            MECARI_INVALID_ARGUMENT);
  EXPECT_EQ(out, nullptr);
  EXPECT_NE(err, nullptr);
  mecari_free(err);

  const char* texts[] = {poison};
  const size_t lengths[] = {too_large};
  MecariBatch* batch = nullptr;
  err = nullptr;
  EXPECT_EQ(mecari_engine_analyze_batch(
                engine, texts, lengths, 1, MECARI_OUTPUT_JSON, 1, nullptr,
                &batch, &err),
            MECARI_INVALID_ARGUMENT);
  EXPECT_EQ(batch, nullptr);
  mecari_free(err);

  // An oversized count is rejected before the caller-owned arrays are
  // traversed or the result vectors are allocated.
  const char* one_text = "x";
  const size_t one_length = 1;
  err = nullptr;
  EXPECT_EQ(mecari_engine_analyze_batch(
                engine, &one_text, &one_length,
                pymecari::kMaxBatchItems + 1, MECARI_OUTPUT_JSON, 1, nullptr,
                &batch, &err),
            MECARI_RESOURCE_EXHAUSTED);
  EXPECT_EQ(batch, nullptr);
  mecari_free(err);
  mecari_engine_destroy(engine);
}

TEST_P(PerModelTest, ConcurrentAnalyze16Threads) {
  REQUIRE_MODEL(xz, GetParam());
  MecariEngine* engine = nullptr;
  ASSERT_EQ(Create(*xz, &engine).rc, MECARI_OK);
  const auto& sentences = Sentences();
  std::vector<std::string> expected;
  for (const auto& s : sentences) {
    const CallResult r = Analyze(engine, s);
    ASSERT_EQ(r.rc, MECARI_OK);
    expected.push_back(r.out);
  }
  constexpr int kThreads = 16;
  constexpr int kIters = 300;
  std::atomic<int> mismatches{0};
  std::vector<std::thread> threads;
  for (int t = 0; t < kThreads; ++t) {
    threads.emplace_back([&, t] {
      for (int i = 0; i < kIters; ++i) {
        const size_t k = (t * 7 + i) % sentences.size();
        const CallResult r = Analyze(engine, sentences[k]);
        if (r.rc != MECARI_OK || r.out != expected[k]) ++mismatches;
        if (i % 50 == 0) {
          const CallResult c = Corpus(engine, sentences[k], "mcorpus");
          if (c.rc != MECARI_OK) ++mismatches;
        }
      }
    });
  }
  for (auto& th : threads) th.join();
  EXPECT_EQ(mismatches.load(), 0);
  mecari_engine_destroy(engine);
}

TEST_P(PerModelTest, InfoReportsExactPronTypeAndPitchCapability) {
  REQUIRE_MODEL(xz, GetParam());
  MecariEngine* engine = nullptr;
  ASSERT_EQ(Create(*xz, &engine).rc, MECARI_OK);
  char* out = nullptr;
  char* err = nullptr;
  size_t len = 0;
  ASSERT_EQ(mecari_engine_info_json(engine, &out, &len, &err), MECARI_OK)
      << (err == nullptr ? "" : err);
  const std::string info(out, len);
  mecari_free(out);
  mecari_free(err);
  const std::string model = GetParam();
  const std::string expected_type =
      model == "tenji" ? "tenji"
                       : (model.find("readings") != std::string::npos
                              ? "readings"
                              : "prons");
  EXPECT_NE(info.find("\"pron_type\":\"" + expected_type + "\""),
            std::string::npos)
      << info;
  const bool has_pitch = model.ends_with("_pitch");
  EXPECT_NE(info.find(std::string("\"has_pitch_accent\":") +
                      (has_pitch ? "true" : "false")),
            std::string::npos)
      << info;
  mecari_engine_destroy(engine);
}

TEST_P(PerModelTest, NBestIsBoundedAndCarriesCandidateMetadata) {
  REQUIRE_MODEL(xz, GetParam());
  MecariEngine* engine = nullptr;
  ASSERT_EQ(Create(*xz, &engine).rc, MECARI_OK);
  const CallResult result = AnalyzeNBest(engine, "今日はいい天気です。", 2);
  ASSERT_EQ(result.rc, MECARI_OK) << result.err;
  EXPECT_NE(result.out.find("\"requested\":2"), std::string::npos);
  EXPECT_NE(result.out.find("\"returned\":"), std::string::npos);
  EXPECT_NE(result.out.find("\"candidate_completeness\":\"unknown\""),
            std::string::npos);
  EXPECT_NE(result.out.find("\"rank\":1"), std::string::npos);
  EXPECT_NE(result.out.find("\"pron\":"), std::string::npos);
  EXPECT_NE(result.out.find("\"score\":"), std::string::npos);
  EXPECT_NE(result.out.find("\"tokens\":["), std::string::npos);
  EXPECT_NE(result.out.find("\"normalized_text\":"), std::string::npos);
  EXPECT_EQ(AnalyzeNBest(engine, "a", 0).rc, MECARI_INVALID_ARGUMENT);
  EXPECT_EQ(AnalyzeNBest(engine, "a", 65).rc, MECARI_INVALID_ARGUMENT);
  mecari_engine_destroy(engine);
}

INSTANTIATE_TEST_SUITE_P(Models, PerModelTest,
                         ::testing::Values("readings", "readings_pitch",
                                           "prons", "prons_pitch", "tenji"));

TEST(CapiModelTest, CreateDestroyRepeatedlyDoesNotGrow) {
  REQUIRE_MODEL(xz, "prons_pitch");
  auto cycle = [&] {
    MecariEngine* engine = nullptr;
    ASSERT_EQ(Create(*xz, &engine).rc, MECARI_OK);
    for (const auto& s : Sentences()) ASSERT_EQ(Analyze(engine, s).rc, MECARI_OK);
    mecari_engine_destroy(engine);
  };
  for (int i = 0; i < 3; ++i) cycle();  // warm up allocator caches
  // Keep the ordinary 40 MiB acceptance threshold.  ASan's quarantine is
  // intentionally enabled during the cycles; only measurement noise retained
  // before the baseline and after the workload is purged.
  PurgeSanitizerAllocator();
  const size_t before = CurrentRssBytes();
  constexpr int kCycles = 15;
  for (int i = 0; i < kCycles; ++i) cycle();
  PurgeSanitizerAllocator();
  const size_t after = CurrentRssBytes();
  const double growth_mb =
      (static_cast<double>(after) - static_cast<double>(before)) / 1e6;
  std::printf("RSS before=%.1f MB after=%.1f MB growth=%.1f MB over %d cycles\n",
              before / 1e6, after / 1e6, growth_mb, kCycles);
  // One engine holds ~30 MB of model data; a leak of the model per cycle
  // would show up as hundreds of MB.
  EXPECT_LT(growth_mb, 40.0);
}

// ---------------------------------------------------------------------------
// ABI v1 minor 1: mecari_engine_analyze / mecari_engine_analyze_batch.
// ---------------------------------------------------------------------------

CallResult AnalyzeAs(const MecariEngine* engine, const std::string& text,
                     int format) {
  char* out = nullptr;
  char* err = nullptr;
  size_t len = 0;
  const int rc = mecari_engine_analyze(engine, text.data(), text.size(),
                                       format, &out, &len, &err);
  return Take(rc, out, len, err);
}

TEST(CapiTest, MinorVersionAndBatchArguments) {
  EXPECT_EQ(mecari_capi_abi_minor_version(), MECARI_CAPI_ABI_MINOR_VERSION);
  EXPECT_GE(mecari_capi_abi_minor_version(), 1u);
  MecariBatch* batch = nullptr;
  char* err = nullptr;
  EXPECT_EQ(mecari_engine_analyze_batch(nullptr, nullptr, nullptr, 0,
                                        MECARI_OUTPUT_JSON, 1, nullptr, &batch,
                                        &err),
            MECARI_INVALID_ARGUMENT);
  EXPECT_EQ(batch, nullptr);
  mecari_free(err);
  EXPECT_EQ(mecari_batch_view(nullptr, nullptr, nullptr, nullptr, nullptr), 0u);
  mecari_batch_destroy(nullptr);  // no-op
}

TEST(CapiTest, CancelFlagStoreIsNullSafeAndAtomic) {
  int32_t flag = 0;
  mecari_cancel_flag_store(&flag, 1);
  EXPECT_EQ(flag, 1);
  mecari_cancel_flag_store(&flag, 0);
  EXPECT_EQ(flag, 0);
  mecari_cancel_flag_store(nullptr, 1);
}

TEST_P(PerModelTest, AnalyzeFormatsAndBatchMatchJson) {
  REQUIRE_MODEL(xz, GetParam());
  MecariEngine* engine = nullptr;
  ASSERT_EQ(Create(*xz, &engine).rc, MECARI_OK);
  const auto& sentences = Sentences();

  // MECARI_OUTPUT_JSON is byte-identical to mecari_engine_analyze_json.
  std::vector<std::string> json, compact, pron, parts;
  for (const auto& s : sentences) {
    const CallResult a = Analyze(engine, s);
    const CallResult b = AnalyzeAs(engine, s, MECARI_OUTPUT_JSON);
    const CallResult c = AnalyzeAs(engine, s, MECARI_OUTPUT_COMPACT_JSON);
    const CallResult d = AnalyzeAs(engine, s, MECARI_OUTPUT_PRON);
    ASSERT_EQ(a.rc, MECARI_OK);
    ASSERT_EQ(b.rc, MECARI_OK);
    ASSERT_EQ(c.rc, MECARI_OK);
    ASSERT_EQ(d.rc, MECARI_OK);
    EXPECT_EQ(a.out, b.out);
    ASSERT_FALSE(c.out.empty());
    EXPECT_EQ(c.out.front(), '[');
    json.push_back(a.out);
    compact.push_back(c.out);
    pron.push_back(d.out);
    const CallResult e = AnalyzeAs(engine, s, MECARI_OUTPUT_PARTS_JSON);
    ASSERT_EQ(e.rc, MECARI_OK);
    parts.push_back(e.out);
  }
  EXPECT_EQ(AnalyzeAs(engine, "x", 99).rc, MECARI_INVALID_ARGUMENT);

  // Batch: same bytes as the single calls, in input order, for any thread
  // count; one invalid UTF-8 item fails alone.
  std::vector<std::string> inputs = sentences;
  inputs.insert(inputs.begin() + inputs.size() / 2, std::string("\xFF\xFE"));
  std::vector<const char*> ptrs;
  std::vector<size_t> lens;
  for (const auto& s : inputs) {
    ptrs.push_back(s.data());
    lens.push_back(s.size());
  }
  const size_t bad = inputs.size() / 2;
  for (int format : {MECARI_OUTPUT_JSON, MECARI_OUTPUT_COMPACT_JSON,
                     MECARI_OUTPUT_PRON, MECARI_OUTPUT_PARTS_JSON}) {
    const std::vector<std::string>& want =
        format == MECARI_OUTPUT_JSON
            ? json
            : (format == MECARI_OUTPUT_COMPACT_JSON
                   ? compact
                   : (format == MECARI_OUTPUT_PRON ? pron : parts));
    for (uint32_t threads : {1u, 3u, 16u}) {
      MecariBatch* batch = nullptr;
      char* err = nullptr;
      ASSERT_EQ(mecari_engine_analyze_batch(engine, ptrs.data(), lens.data(),
                                            inputs.size(), format, threads,
                                            nullptr, &batch, &err),
                MECARI_OK);
      EXPECT_EQ(err, nullptr);
      const int32_t* st = nullptr;
      const uint64_t* off = nullptr;
      const char* data = nullptr;
      size_t data_len = 0;
      ASSERT_EQ(mecari_batch_view(batch, &st, &off, &data, &data_len),
                inputs.size());
      EXPECT_EQ(off[inputs.size()], data_len);
      for (size_t i = 0, k = 0; i < inputs.size(); ++i) {
        const std::string item(data + off[i], off[i + 1] - off[i]);
        if (i == bad) {
          EXPECT_EQ(st[i], MECARI_INVALID_ARGUMENT);
          EXPECT_FALSE(item.empty());
          continue;
        }
        EXPECT_EQ(st[i], MECARI_OK) << i;
        EXPECT_EQ(item, want[k]) << "format " << format << " item " << i;
        ++k;
      }
      mecari_batch_destroy(batch);
    }
  }

  // A pre-set cancel flag cancels every item.
  int32_t cancel = 1;
  MecariBatch* batch = nullptr;
  ASSERT_EQ(mecari_engine_analyze_batch(engine, ptrs.data(), lens.data(),
                                        inputs.size(), MECARI_OUTPUT_PRON, 4,
                                        &cancel, &batch, nullptr),
            MECARI_OK);
  const int32_t* st = nullptr;
  ASSERT_EQ(mecari_batch_view(batch, &st, nullptr, nullptr, nullptr),
            inputs.size());
  for (size_t i = 0; i < inputs.size(); ++i) EXPECT_EQ(st[i], MECARI_CANCELLED);
  mecari_batch_destroy(batch);

  // Empty batch.
  batch = nullptr;
  ASSERT_EQ(mecari_engine_analyze_batch(engine, nullptr, nullptr, 0,
                                        MECARI_OUTPUT_PRON, 0, nullptr, &batch,
                                        nullptr),
            MECARI_OK);
  EXPECT_EQ(mecari_batch_view(batch, nullptr, nullptr, nullptr, nullptr), 0u);
  mecari_batch_destroy(batch);
  mecari_engine_destroy(engine);
}

// ---------------------------------------------------------------------------
// ABI v1 minor 2: mecari_engine_create_ex(MECARI_CREATE_NO_COPY).
// ---------------------------------------------------------------------------

std::string XzDecompressForTest(const std::string& in) {
  static constexpr char kXzMagic[] = "\xFD" "7zXZ\x00";
  if (in.size() < 6 || std::memcmp(in.data(), kXzMagic, 6) != 0) {
    return in;
  }
  std::string out(256u << 20, '\0');
  uint64_t memlimit = UINT64_MAX;
  size_t in_pos = 0, out_pos = 0;
  const lzma_ret rc = lzma_stream_buffer_decode(
      &memlimit, 0, nullptr, reinterpret_cast<const uint8_t*>(in.data()),
      &in_pos, in.size(), reinterpret_cast<uint8_t*>(out.data()), &out_pos,
      out.size());
  EXPECT_EQ(rc, LZMA_OK);
  out.resize(out_pos);
  return out;
}

// The static cache is part of the released model FlatBuffer, so exercise the
// validation against a real model rather than a hand-written byte sequence.
// Older model releases may not contain a cache; those releases are skipped.
const subako_nlp::FeatureLookupCache* NodeLookupCache(
    std::string* raw, subako_nlp::FeatureIndexerData** indexer_out) {
  const auto* root = mecari::GetJapaneseAnalyzerWithLinearNodeScorerData(
      reinterpret_cast<const uint8_t*>(raw->data()));
  if (root == nullptr || root->node_scorer_nested_root() == nullptr ||
      root->node_scorer_nested_root()->indexer() == nullptr) {
    return nullptr;
  }
  auto* indexer = const_cast<subako_nlp::FeatureIndexerData*>(
      root->node_scorer_nested_root()->indexer());
  if (indexer_out != nullptr) *indexer_out = indexer;
  return indexer->lookup_cache();
}

TEST(CapiModelTest, GroupedLookupPreservesFeatureOrderAndDuplicates) {
  if (ModelDir().empty()) GTEST_SKIP() << "MECARI_TEST_MODEL_DIR not set";
  auto bytes = ReadModel("prons");
  if (!bytes) GTEST_SKIP() << "prons not available";
  std::string raw = XzDecompressForTest(*bytes);
  subako_nlp::FeatureIndexerData* data = nullptr;
  NodeLookupCache(&raw, &data);
  ASSERT_NE(data, nullptr);
  auto grouped = subako_nlp::FeatureIndexer::New(data);
  ASSERT_TRUE(grouped->Validate().ok());
  // Same validated bytes, independent scalar decoder without the filter.
  auto scalar = subako_nlp::FeatureIndexer::New(data);
  ASSERT_TRUE(scalar->status().ok());
  using Feature = subako_nlp::IndexedFloatFeature;
  std::vector<Feature> entries;
  EXPECT_EQ(grouped->ResolveFingerprints(absl::MakeSpan(entries)), 0u);
  entries.push_back({0, 1.0f});
  entries.push_back({UINT32_MAX, -1.0f});
  std::mt19937 random(43);
  for (int i = 0; i < 65536; ++i) {
    const auto fp = static_cast<uint32_t>(random());
    entries.push_back({fp, 0.5f});
    entries.push_back({fp, 1.0f});
  }
  std::vector<Feature> expected;
  for (const auto& entry : entries) {
    const auto id = scalar->idFromFingerprint(entry.index);
    if (id != Feature::kInvalidIndex) expected.push_back({id, entry.value});
  }
  ASSERT_FALSE(expected.empty());
  ASSERT_LT(expected.size(), entries.size());
  ASSERT_EQ(grouped->ResolveFingerprints(absl::MakeSpan(entries)),
            expected.size());
  for (size_t i = 0; i < expected.size(); ++i) {
    EXPECT_EQ(entries[i].index, expected[i].index);
    EXPECT_EQ(entries[i].value, expected[i].value);
  }
}

TEST(CapiModelTest, RejectsMalformedStaticLookupCache) {
  const std::string dir = ModelDir();
  if (dir.empty()) GTEST_SKIP() << "MECARI_TEST_MODEL_DIR not set";
  std::string raw;
  bool have_cache = false;
  for (const char* name : {"readings", "readings_pitch", "prons",
                           "prons_pitch", "tenji"}) {
    const auto model = ReadModel(name);
    if (!model.has_value()) continue;
    std::string candidate = XzDecompressForTest(*model);
    subako_nlp::FeatureIndexerData* indexer = nullptr;
    const auto* cache = NodeLookupCache(&candidate, &indexer);
    if (cache != nullptr && cache->entries() != nullptr) {
      raw = std::move(candidate);
      have_cache = true;
      break;
    }
  }
  if (!have_cache) GTEST_SKIP() << "models have no static lookup cache";
  subako_nlp::FeatureIndexerData* indexer = nullptr;
  const auto* cache = NodeLookupCache(&raw, &indexer);
  ASSERT_NE(indexer, nullptr);
  ASSERT_NE(cache, nullptr);
  ASSERT_NE(cache->entries(), nullptr);

  // A zero hash multiplier violates the cache header invariant.  FlatBuffers
  // omits fields equal to their schema default, so only run this subcase when
  // a released fixture stores the scalar explicitly; do not mistake an
  // omitted-field default for coverage of the zero-value check.
  bool zero_hash_multiplier_tested = false;
  {
    std::string malformed = raw;
    subako_nlp::FeatureIndexerData* malformed_indexer = nullptr;
    const auto* malformed_cache = NodeLookupCache(&malformed, &malformed_indexer);
    ASSERT_NE(malformed_cache, nullptr);
    auto* mutable_cache = const_cast<subako_nlp::FeatureLookupCache*>(
        malformed_cache);
    auto* cache_table = reinterpret_cast<flatbuffers::Table*>(mutable_cache);
    if (cache_table->SetField<uint32_t>(
            subako_nlp::FeatureLookupCache::VT_HASH_MULTIPLIER, 0u)) {
      zero_hash_multiplier_tested = true;
      auto engine = pymecari::Engine::Create(malformed, 0);
      EXPECT_FALSE(engine.ok());
    }
  }

  // A non-empty slot with an out-of-range id must be rejected before the
  // upstream fast path can use it as a weight index.
  {
    std::string malformed = raw;
    subako_nlp::FeatureIndexerData* malformed_indexer = nullptr;
    const auto* malformed_cache = NodeLookupCache(&malformed, &malformed_indexer);
    ASSERT_NE(malformed_cache, nullptr);
    auto* mutable_cache = const_cast<subako_nlp::FeatureLookupCache*>(
        malformed_cache);
    bool changed = false;
    for (uint32_t i = 0; i < mutable_cache->entries()->size(); ++i) {
      auto* entry = const_cast<subako_nlp::FeatureLookupCacheEntry*>(
          mutable_cache->entries()->Get(i));
      if (entry->fingerprint() != 0) {
        const auto replacement = subako_nlp::FeatureLookupCacheEntry(
            entry->fingerprint(), 0xFFFFFFFEu);
        std::memcpy(entry, &replacement, sizeof(replacement));
        changed = true;
        break;
      }
    }
    if (!changed) GTEST_SKIP() << "model cache has no non-empty slot";
    auto engine = pymecari::Engine::Create(malformed, 0);
    EXPECT_FALSE(engine.ok());
  }

  // A fingerprint/id pair that does not agree with the Elias--Fano key list
  // must not be accepted merely because the id is in range.  Otherwise a
  // stale or transplanted cache could silently return the wrong feature
  // weight while all FlatBuffer structural checks still pass.
  {
    std::string malformed = raw;
    subako_nlp::FeatureIndexerData* malformed_indexer = nullptr;
    const auto* malformed_cache = NodeLookupCache(&malformed, &malformed_indexer);
    ASSERT_NE(malformed_cache, nullptr);
    bool changed = false;
    for (uint32_t i = 0; i < malformed_cache->entries()->size(); ++i) {
      auto* entry = const_cast<subako_nlp::FeatureLookupCacheEntry*>(
          malformed_cache->entries()->Get(i));
      if (entry->fingerprint() == 0) continue;
      const uint32_t id = entry->id();
      const auto replacement = subako_nlp::FeatureLookupCacheEntry(
          entry->fingerprint(), id == std::numeric_limits<uint32_t>::max()
                                     ? 0u
                                     : (id ^ 1u));
      std::memcpy(entry, &replacement, sizeof(replacement));
      changed = true;
      break;
    }
    if (!changed) GTEST_SKIP() << "model cache has no non-empty slot";
    auto engine = pymecari::Engine::Create(malformed, 0);
    EXPECT_FALSE(engine.ok());
  }
  RecordProperty("zero_hash_multiplier_subcase",
                 zero_hash_multiplier_tested ? "tested"
                                              : "omitted_default_fixture");
}

TEST(CapiModelTest, RejectsMalformedWeights) {
  const std::string dir = ModelDir();
  if (dir.empty()) GTEST_SKIP() << "MECARI_TEST_MODEL_DIR not set";

  // Current releases use quantized models. Mutate the actual float payload
  // (a direct weight or a codebook entry) without breaking the FlatBuffer.
  // The shared linear node scorer is present in both model layouts.
  for (const char* name : {"readings", "prons", "readings_pitch",
                           "prons_pitch", "tenji"}) {
    SCOPED_TRACE(name);
    REQUIRE_MODEL(model, name);
    std::string raw = XzDecompressForTest(*model);
    subako_nlp::FeatureIndexerData* indexer = nullptr;
    NodeLookupCache(&raw, &indexer);
    ASSERT_NE(indexer, nullptr);
    const flatbuffers::Vector<float>* values = nullptr;
    if (const auto* plain = indexer->weights_as_FeatureWeightsFloats()) {
      values = plain->weights();
    } else if (const auto* fixed8 =
                   indexer->weights_as_FeatureWeightsQuantizedFixed8()) {
      values = fixed8->codebook();
    } else if (const auto* fixed16 =
                   indexer->weights_as_FeatureWeightsQuantizedFixed16()) {
      values = fixed16->codebook();
    }
    ASSERT_NE(values, nullptr);
    ASSERT_GT(values->size(), 0u);
    flatbuffers::WriteScalar(const_cast<uint8_t*>(values->Data()),
                             std::numeric_limits<float>::quiet_NaN());
    auto engine = pymecari::Engine::Create(raw, 0);
    ASSERT_FALSE(engine.ok());
    EXPECT_NE(engine.status().message().find("non-finite"), std::string::npos)
        << engine.status();
  }
}

TEST(CapiTest, CreateExRejectsUnknownFlags) {
  MecariEngine* engine = nullptr;
  char* err = nullptr;
  const uint8_t junk[16] = {1};
  EXPECT_EQ(mecari_engine_create_ex(junk, sizeof(junk), 0, 0x80u, &engine, &err),
            MECARI_INVALID_ARGUMENT);
  EXPECT_EQ(engine, nullptr);
  mecari_free(err);
  EXPECT_GE(mecari_capi_abi_minor_version(), 2u);
}

TEST_P(PerModelTest, CreateNoCopyMatchesXz) {
  REQUIRE_MODEL(xz, GetParam());
  const bool compressed =
      xz->size() >= 6 && std::memcmp(xz->data(), "\xFD" "7zXZ\x00", 6) == 0;
  const std::string raw = XzDecompressForTest(*xz);
  ASSERT_FALSE(raw.empty());
  const std::string compressed_fixture = compressed ? *xz : XzCompress(raw);
  MecariEngine* from_xz = nullptr;
  ASSERT_EQ(Create(compressed_fixture, &from_xz).rc, MECARI_OK);

  // A 16-byte aligned copy, an 8-byte-but-not-16-byte aligned copy, and a
  // deliberately misaligned copy.  The latter two must safely fall back to a
  // private aligned copy even when borrow/no-copy was requested.
  std::vector<AlignedModelStorage> aligned(
      (raw.size() + sizeof(AlignedModelStorage) - 1) /
          sizeof(AlignedModelStorage) +
      1);
  std::memcpy(aligned.data(), raw.data(), raw.size());
  const auto* aligned_bytes = reinterpret_cast<const uint8_t*>(aligned.data());
  ASSERT_EQ(reinterpret_cast<uintptr_t>(aligned_bytes) % 16, 0u);
  std::vector<AlignedModelStorage> eight_aligned(
      (raw.size() + 8 + sizeof(AlignedModelStorage) - 1) /
          sizeof(AlignedModelStorage) +
      1);
  auto* eight_aligned_bytes =
      reinterpret_cast<uint8_t*>(eight_aligned.data()) + 8;
  std::memcpy(eight_aligned_bytes, raw.data(), raw.size());
  ASSERT_EQ(reinterpret_cast<uintptr_t>(eight_aligned_bytes) % 16, 8u);
  std::vector<uint8_t> misaligned_store(raw.size() + 1);
  std::memcpy(misaligned_store.data() + 1, raw.data(), raw.size());

  // Engine level: borrowed only when aligned.
  {
    auto borrowed = pymecari::Engine::Create(
        absl::string_view(reinterpret_cast<const char*>(aligned_bytes),
                          raw.size()),
        0, nullptr, /*borrow=*/true);
    ASSERT_TRUE(borrowed.ok()) << borrowed.status();
    EXPECT_TRUE((*borrowed)->borrows_model_bytes());
    auto copied_from_eight = pymecari::Engine::Create(
        absl::string_view(reinterpret_cast<const char*>(eight_aligned_bytes),
                          raw.size()),
        0, nullptr, /*borrow=*/true);
    ASSERT_TRUE(copied_from_eight.ok()) << copied_from_eight.status();
    EXPECT_FALSE((*copied_from_eight)->borrows_model_bytes());
    auto copied = pymecari::Engine::Create(
        absl::string_view(
            reinterpret_cast<const char*>(misaligned_store.data() + 1),
            raw.size()),
        0, nullptr, /*borrow=*/true);
    ASSERT_TRUE(copied.ok()) << copied.status();
    EXPECT_FALSE((*copied)->borrows_model_bytes());
    auto xz_engine =
        pymecari::Engine::Create(compressed_fixture, 0, nullptr, true);
    ASSERT_TRUE(xz_engine.ok());
    EXPECT_FALSE((*xz_engine)->borrows_model_bytes());
  }

  MecariEngine* no_copy = nullptr;
  char* err = nullptr;
  ASSERT_EQ(mecari_engine_create_ex(aligned_bytes, raw.size(), 0,
                                    MECARI_CREATE_NO_COPY, &no_copy, &err),
            MECARI_OK);
  mecari_free(err);
  MecariEngine* misaligned = nullptr;
  ASSERT_EQ(mecari_engine_create_ex(misaligned_store.data() + 1, raw.size(), 0,
                                    MECARI_CREATE_NO_COPY, &misaligned,
                                    nullptr),
            MECARI_OK);
  for (const auto& s : Sentences()) {
    const CallResult want = Analyze(from_xz, s);
    ASSERT_EQ(want.rc, MECARI_OK);
    EXPECT_EQ(Analyze(no_copy, s).out, want.out);
    EXPECT_EQ(Analyze(misaligned, s).out, want.out);
  }
  mecari_engine_destroy(misaligned);
  mecari_engine_destroy(no_copy);
  mecari_engine_destroy(from_xz);
}

// ---------------------------------------------------------------------------
// ABI v1 minor 3: mecari_engine_analyze_markup(_corpus).
// ---------------------------------------------------------------------------

CallResult Markup(const MecariEngine* engine, const std::string& markup,
                  int format, uint32_t flags = 0) {
  char* out = nullptr;
  char* err = nullptr;
  size_t len = 0;
  const int rc = mecari_engine_analyze_markup(
      engine, markup.data(), markup.size(), format, flags, &out, &len, &err);
  return Take(rc, out, len, err);
}

CallResult MarkupCorpus(const MecariEngine* engine, const std::string& markup,
                        const char* fmt, uint32_t flags = 0) {
  char* out = nullptr;
  char* err = nullptr;
  size_t len = 0;
  const int rc = mecari_engine_analyze_markup_corpus(
      engine, markup.data(), markup.size(), fmt, flags, &out, &len, &err);
  return Take(rc, out, len, err);
}

TEST(CapiTest, MarkupArguments) {
  EXPECT_GE(mecari_capi_abi_minor_version(), 3u);
  char* out = nullptr;
  char* err = nullptr;
  size_t len = 0;
  EXPECT_EQ(mecari_engine_analyze_markup(nullptr, "a", 1, MECARI_OUTPUT_JSON, 0,
                                         &out, &len, &err),
            MECARI_INVALID_ARGUMENT);
  EXPECT_EQ(out, nullptr);
  mecari_free(err);
  err = nullptr;
  EXPECT_EQ(mecari_engine_analyze_markup_corpus(nullptr, "a", 1, "mcorpus", 0,
                                                &out, &len, &err),
            MECARI_INVALID_ARGUMENT);
  mecari_free(err);
}

TEST(CapiTest, AnalyzeExArguments) {
  EXPECT_GE(mecari_capi_abi_minor_version(), 6u);
  char* out = nullptr;
  char* err = nullptr;
  size_t len = 0;
  EXPECT_EQ(mecari_engine_analyze_ex(
                nullptr, "a", 1, MECARI_INPUT_PLAIN, MECARI_OUTPUT_JSON, 0,
                &out, &len, &err),
            MECARI_INVALID_ARGUMENT);
  mecari_free(err);
  err = nullptr;
  EXPECT_EQ(mecari_engine_analyze_ex(
                nullptr, "a", 1, MECARI_INPUT_DETECT, MECARI_OUTPUT_JSON, 0,
                &out, &len, &err),
            MECARI_INVALID_ARGUMENT);
  mecari_free(err);
  err = nullptr;
  EXPECT_EQ(mecari_engine_analyze_ex(
                nullptr, "a", 1, MECARI_INPUT_PLAIN, MECARI_OUTPUT_JSON,
                0x80000000u, &out, &len, &err),
            MECARI_INVALID_ARGUMENT);
  mecari_free(err);
}

TEST_P(PerModelTest, MarkupConstraints) {
  // Pronunciation constraints also apply to the pitchless Tenji model.
  REQUIRE_MODEL(xz, GetParam());
  MecariEngine* engine = nullptr;
  ASSERT_EQ(Create(*xz, &engine).rc, MECARI_OK);

  // Every sentence re-analyzed with its own analysis as constraints gives the
  // same result (mcorpus round trip), in both output paths.
  for (const auto& s : Sentences()) {
    const CallResult corpus = Corpus(engine, s, "mcorpus");
    ASSERT_EQ(corpus.rc, MECARI_OK) << s;
    std::string line = corpus.out;
    while (!line.empty() && line.back() == '\n') line.pop_back();
    if (line.empty()) continue;
    const CallResult again = MarkupCorpus(engine, line, "mcorpus");
    ASSERT_EQ(again.rc, MECARI_OK) << line << ": " << again.err;
    EXPECT_EQ(again.out, corpus.out) << line;
    const CallResult pron = Markup(engine, line, MECARI_OUTPUT_PRON);
    EXPECT_EQ(pron.rc, MECARI_OK) << line << ": " << pron.err;
  }

  // A forced pronunciation is kept; the other annotated tokens are unchanged.
  const std::string forced = "今日{こんにち}は{わ}晴れ{はれ}です{です}。{sil-m}";
  const CallResult pron = Markup(engine, forced, MECARI_OUTPUT_PRON);
  ASSERT_EQ(pron.rc, MECARI_OK) << pron.err;
  EXPECT_EQ(pron.out.rfind("こんにち", 0), 0u) << pron.out;
  const CallResult json = Markup(engine, forced, MECARI_OUTPUT_JSON);
  ASSERT_EQ(json.rc, MECARI_OK) << json.err;
  EXPECT_NE(json.out.find("\"今日は晴れです。\""), std::string::npos)
      << json.out;
  EXPECT_EQ(Markup(engine, forced, MECARI_OUTPUT_COMPACT_JSON).rc, MECARI_OK);
  EXPECT_EQ(Markup(engine, forced, MECARI_OUTPUT_PRON,
                   MECARI_MARKUP_IGNORE_ACCENT)
                .rc,
            MECARI_OK);
  EXPECT_EQ(MarkupCorpus(engine, forced, "ltsv").rc, MECARI_OK);

  // Errors are reported, never aborted on.
  for (const std::string& bad :
       {std::string("今日{こんにち"), std::string("a\nb{え}"),
        std::string("\xff{a}"), std::string("[今日{きょう}")}) {
    const CallResult r = Markup(engine, bad, MECARI_OUTPUT_JSON);
    EXPECT_EQ(r.rc, MECARI_INVALID_ARGUMENT) << bad;
    EXPECT_FALSE(r.err.empty()) << bad;
    EXPECT_EQ(MarkupCorpus(engine, bad, "mcorpus").rc, MECARI_INVALID_ARGUMENT)
        << bad;
  }
  EXPECT_EQ(Markup(engine, forced, 99).rc, MECARI_INVALID_ARGUMENT);
  EXPECT_EQ(Markup(engine, forced, MECARI_OUTPUT_JSON, 0x80u).rc,
            MECARI_INVALID_ARGUMENT);
  EXPECT_EQ(MarkupCorpus(engine, forced, "xml").rc, MECARI_INVALID_ARGUMENT);
  // Inputs that are odd but valid must not crash.
  for (const std::string& odd :
       {std::string(""), std::string("今日"), std::string("{}"),
        std::string("[]{}"), std::string("今日{}"), std::string("{sil}"),
        std::string("[ ]{sil}"), std::string("ｶ[ﾞ]{が}"),
        std::string("今日(^きょ!ー)"), std::string("\\{\\}{かっこ}")}) {
    const CallResult r = Markup(engine, odd, MECARI_OUTPUT_JSON);
    EXPECT_TRUE(r.rc == MECARI_OK || r.rc == MECARI_INVALID_ARGUMENT)
        << odd << ": " << r.rc << " " << r.err;
    const CallResult c = MarkupCorpus(engine, odd, "mcorpus");
    EXPECT_TRUE(c.rc == MECARI_OK || c.rc == MECARI_INVALID_ARGUMENT)
        << odd << ": " << c.rc << " " << c.err;
  }
  mecari_engine_destroy(engine);
}

// ------------------------------------------------------------------------
// Auxiliary models (minor 4).

CallResult ForeignToKana(const MecariEngine* engine, const std::string& text) {
  char* out = nullptr;
  char* err = nullptr;
  size_t len = 0;
  const int rc = mecari_engine_foreign_to_kana(engine, text.data(), text.size(),
                                               &out, &len, &err);
  return Take(rc, out, len, err);
}

CallResult Align(const MecariPronAligner* a, const std::string& surface,
                 const std::string& pron, uint32_t flags = 0) {
  char* out = nullptr;
  char* err = nullptr;
  size_t len = 0;
  const int rc = mecari_pron_aligner_align(a, surface.data(), surface.size(),
                                           pron.data(), pron.size(), flags,
                                           &out, &len, &err);
  return Take(rc, out, len, err);
}

CallResult ToPron(const MecariPronAligner* a, const std::string& surface,
                  const std::string& reading, uint32_t flags = 0) {
  char* out = nullptr;
  char* err = nullptr;
  size_t len = 0;
  const int rc = mecari_pron_aligner_to_pron(a, surface.data(), surface.size(),
                                             reading.data(), reading.size(),
                                             flags, &out, &len, &err);
  return Take(rc, out, len, err);
}

TEST(CapiTest, AuxModelArguments) {
  EXPECT_GE(mecari_capi_abi_minor_version(), 4u);
  char* out = nullptr;
  char* err = nullptr;
  size_t len = 0;
  EXPECT_EQ(mecari_engine_foreign_to_kana(nullptr, "a", 1, &out, &len, &err),
            MECARI_INVALID_ARGUMENT);
  mecari_free(err);
  err = nullptr;
  MecariPronAligner* a = nullptr;
  EXPECT_EQ(mecari_pron_aligner_create(nullptr, 0, 0, &a, &err),
            MECARI_INVALID_ARGUMENT);
  EXPECT_EQ(a, nullptr);
  mecari_free(err);
  err = nullptr;
  const std::string junk(64, 'x');
  EXPECT_EQ(mecari_pron_aligner_create(
                reinterpret_cast<const uint8_t*>(junk.data()), junk.size(), 0,
                &a, &err),
            MECARI_INVALID_ARGUMENT);
  EXPECT_EQ(a, nullptr);
  mecari_free(err);
  err = nullptr;
  EXPECT_EQ(mecari_pron_aligner_create(
                reinterpret_cast<const uint8_t*>(junk.data()), junk.size(), 8u,
                &a, &err),
            MECARI_INVALID_ARGUMENT);  // unknown flag
  mecari_free(err);
  EXPECT_EQ(Align(nullptr, "a", "a").rc, MECARI_INVALID_ARGUMENT);
  EXPECT_EQ(ToPron(nullptr, "a", "a").rc, MECARI_INVALID_ARGUMENT);
  mecari_pron_aligner_destroy(nullptr);  // no-op
}

TEST_P(PerModelTest, ForeignToKana) {
  REQUIRE_MODEL(xz, GetParam());
  MecariEngine* engine = nullptr;
  ASSERT_EQ(Create(*xz, &engine).rc, MECARI_OK);
  CallResult r = ForeignToKana(engine, "emperor  world");
  if (std::string(GetParam()) == "tenji") {
    // No hidden fallback to the standalone converter, even on repeated use.
    EXPECT_EQ(r.rc, MECARI_NOT_FOUND) << r.err;
    EXPECT_TRUE(r.out.empty());
    EXPECT_FALSE(r.err.empty());
    EXPECT_EQ(ForeignToKana(engine, "world").rc, MECARI_NOT_FOUND);
    EXPECT_EQ(ForeignToKana(engine, std::string("\xff", 1)).rc,
              MECARI_INVALID_ARGUMENT);
    mecari_engine_destroy(engine);
    return;
  }
  ASSERT_EQ(r.rc, MECARI_OK) << r.err;
  EXPECT_NE(r.out.find("\"surface\":\"emperor\",\"pron\":\""),
            std::string::npos)
      << r.out;
  EXPECT_NE(r.out.find("\"surface\":\"world\""), std::string::npos) << r.out;
  EXPECT_EQ(r.out.find("\"pron\":null"), std::string::npos) << r.out;
  r = ForeignToKana(engine, "");
  ASSERT_EQ(r.rc, MECARI_OK) << r.err;
  EXPECT_EQ(r.out, "[]");
  EXPECT_EQ(ForeignToKana(engine, std::string("\xff", 1)).rc,
            MECARI_INVALID_ARGUMENT);
  // Odd inputs: OK (possibly with null prons) or an error, never a crash.
  for (const std::string& s :
       {std::string("今日は"), std::string("\t\t"), std::string("a\nb"),
        std::string("123 !!! ---"), std::string("x") + std::string(1, '\0'),
        std::string(300, 'a'), std::string("é́́́"), std::string("😀 ok")}) {
    r = ForeignToKana(engine, s);
    EXPECT_TRUE(r.rc == MECARI_OK || r.rc == MECARI_INVALID_ARGUMENT ||
                r.rc == MECARI_NOT_FOUND)
        << r.rc << " " << r.err;
  }
  // Concurrent first use builds the converter once.
  MecariEngine* fresh = nullptr;
  ASSERT_EQ(Create(*xz, &fresh).rc, MECARI_OK);
  std::vector<std::thread> threads;
  const auto expected = ForeignToKana(engine, "emperor");
  ASSERT_EQ(expected.rc, MECARI_OK);
  std::atomic<int> ready{0};
  for (int t = 0; t < 8; ++t) {
    threads.emplace_back([&] {
      ++ready;
      while (ready.load() < 8) std::this_thread::yield();
      const auto result = ForeignToKana(fresh, "emperor");
      EXPECT_EQ(result.rc, MECARI_OK);
      EXPECT_EQ(result.out, expected.out);
    });
  }
  for (auto& th : threads) th.join();
  mecari_engine_destroy(fresh);
  mecari_engine_destroy(engine);
}

TEST(CapiModelTest, PronAligner) {
  const std::string dir = ModelDir();
  std::optional<std::string> data =
      dir.empty() ? std::nullopt : ReadFile(dir + "/mecari_pron_aligner.bin");
  if (!data.has_value()) {
    GTEST_SKIP() << "MECARI_TEST_MODEL_DIR/mecari_pron_aligner.bin missing";
  }
  MecariPronAligner* a = nullptr;
  char* err = nullptr;
  ASSERT_EQ(mecari_pron_aligner_create(
                reinterpret_cast<const uint8_t*>(data->data()), data->size(),
                0, &a, &err),
            MECARI_OK)
      << (err ? err : "");
  CallResult r = Align(a, "東京", "とうきょう");
  ASSERT_EQ(r.rc, MECARI_OK) << r.err;
  EXPECT_NE(
      r.out.find("\"alignment\":[[\"東\",\"とう\"],[\"京\",\"きょう\"]]"),
      std::string::npos)
      << r.out;
  EXPECT_EQ(r.out.find("\"cost\":null"), std::string::npos) << r.out;
  r = Align(a, "千温の", "ちはるの", MECARI_ALIGN_ROBUST);
  ASSERT_EQ(r.rc, MECARI_OK) << r.err;
  EXPECT_NE(r.out.find("[\"温\",\"はる\"]"), std::string::npos) << r.out;
  r = Align(a, "東京", "xyz");
  ASSERT_EQ(r.rc, MECARI_OK) << r.err;
  EXPECT_NE(r.out.find("\"cost\":null"), std::string::npos) << r.out;
  r = ToPron(a, "武井", "たけい");
  ASSERT_EQ(r.rc, MECARI_OK) << r.err;
  EXPECT_EQ(r.out, "たけい");
  r = ToPron(a, "女王", "じょおう");
  ASSERT_EQ(r.rc, MECARI_OK) << r.err;
  EXPECT_EQ(r.out, "じょおー");
  EXPECT_EQ(ToPron(a, "女王", "じょおう", MECARI_TO_PRON_TENJI).rc, MECARI_OK);
  EXPECT_EQ(ToPron(a, "a", "b", 4u).rc, MECARI_INVALID_ARGUMENT);
  EXPECT_EQ(Align(a, std::string("\xff", 1), "a").rc, MECARI_INVALID_ARGUMENT);
  EXPECT_EQ(Align(a, "a", std::string("\xc3", 1)).rc, MECARI_INVALID_ARGUMENT);
  EXPECT_EQ(Align(a, "a", "b", 2u).rc, MECARI_INVALID_ARGUMENT);
  const std::vector<std::pair<std::string, std::string>> odd = {
      {"", ""},
      {"", "あ"},
      {"東", ""},
      {"ーーー", "ーーー"},
      {std::string(200, 'a'), std::string(200, 'b')},
      {"😀", "えもじ"},
      {"東京", "とうきょうとうきょう"}};
  for (const auto& [s, p] : odd) {
    for (uint32_t f : {0u, MECARI_ALIGN_ROBUST}) {
      r = Align(a, s, p, f);
      EXPECT_EQ(r.rc, MECARI_OK) << s << "/" << p << ": " << r.err;
    }
    r = ToPron(a, s, p);
    EXPECT_TRUE(r.rc == MECARI_OK || r.rc == MECARI_INVALID_ARGUMENT)
        << r.err;
  }
  // NO_COPY on an aligned copy gives the same results.  The engine-level test
  // above verifies that an 8-byte-only address takes the copy fallback.
  std::vector<uint64_t> aligned((data->size() + 7) / 8);
  std::memcpy(aligned.data(), data->data(), data->size());
  MecariPronAligner* b = nullptr;
  ASSERT_EQ(mecari_pron_aligner_create(
                reinterpret_cast<const uint8_t*>(aligned.data()),
                data->size(), MECARI_CREATE_NO_COPY, &b, &err),
            MECARI_OK);
  EXPECT_EQ(Align(b, "東京", "とうきょう").out,
            Align(a, "東京", "とうきょう").out);
  mecari_pron_aligner_destroy(b);
  b = nullptr;
  // A truncated file is rejected by the verifier.
  EXPECT_EQ(mecari_pron_aligner_create(
                reinterpret_cast<const uint8_t*>(data->data()),
                data->size() / 2, 0, &b, &err),
            MECARI_INVALID_ARGUMENT);
  EXPECT_EQ(b, nullptr);
  mecari_free(err);
  mecari_pron_aligner_destroy(a);
}

}  // namespace
