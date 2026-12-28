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

#include <cstdlib>
#include <fstream>
#include <future>
#include <iterator>
#include <optional>
#include <string>
#include <thread>
#include <vector>

#include "flatbuffers/flatbuffer_builder.h"
#include "gtest/gtest.h"
#include "mecari/japanese_model_linear_pron_only.lite.fbs.h"
#include "pymecari_native/src/tenji.h"
#include "subako_nlp/maxent/maxent_classifier_data.lite.fbs.h"
#include "tenji/whitespace/tenji_whitespace_model_data.lite.fbs.h"

namespace {

using pymecari::TenjiAdapter;

std::optional<std::string> ReadFile(const std::string& path) {
  std::ifstream stream(path, std::ios::binary);
  if (!stream) return std::nullopt;
  return std::string(std::istreambuf_iterator<char>(stream), {});
}

std::optional<std::string> ReadModel(const std::string& name) {
  const char* directory = std::getenv("MECARI_TEST_MODEL_DIR");
  if (directory == nullptr || directory[0] == '\0') return std::nullopt;
  const std::string prefix = std::string(directory) + "/";
  for (const std::string& suffix : {".bin", ".bin.xz"}) {
    if (auto data = ReadFile(prefix + name + suffix); data.has_value()) {
      return data;
    }
  }
  return std::nullopt;
}

struct TenjiModels {
  std::string mecari;
  std::string whitespace;
  std::optional<std::string> aligner;
};

std::optional<TenjiModels> LoadTenjiModels() {
  auto mecari = ReadModel("mecari_tenji");
  auto whitespace = ReadModel("ja_tenji_whitespace");
  if (!mecari.has_value() || !whitespace.has_value()) return std::nullopt;
  return TenjiModels{std::move(*mecari), std::move(*whitespace),
                     ReadModel("mecari_pron_aligner")};
}

TEST(TenjiRuleTest, JapaneseExampleAndReverseConversion) {
  auto kana = TenjiAdapter::KanaToTenji("とーきょーの 23く");
  ASSERT_TRUE(kana.ok()) << kana.status();
  EXPECT_EQ(kana->output, "⠞⠒⠈⠪⠒⠎⠀⠼⠃⠉⠩");
  EXPECT_FALSE(kana->edits_json.empty());

  auto hiragana = TenjiAdapter::TenjiToHiragana(kana->output);
  ASSERT_TRUE(hiragana.ok()) << hiragana.status();
  EXPECT_EQ(hiragana->output, "とーきょーの　23く");
}

TEST(TenjiRuleTest, RejectsMalformedUtf8) {
  const std::string malformed("\xc0\xaf", 2);
  EXPECT_FALSE(TenjiAdapter::KanaToTenji(malformed).ok());
  EXPECT_FALSE(TenjiAdapter::TenjiToHiragana(malformed).ok());
}

TEST(TenjiRuleTest, ConcurrentRuleConversionIsDeterministic) {
  constexpr int kCalls = 16;
  std::vector<std::future<std::string>> calls;
  calls.reserve(kCalls);
  for (int i = 0; i < kCalls; ++i) {
    calls.push_back(std::async(std::launch::async, [] {
      auto result = TenjiAdapter::KanaToTenji("がっこうとABC");
      return result.ok() ? result->output : result.status().ToString();
    }));
  }
  const std::string expected = calls.front().get();
  ASSERT_FALSE(expected.empty());
  for (size_t i = 1; i < calls.size(); ++i) EXPECT_EQ(calls[i].get(), expected);
}

TEST(TenjiModelTest, RejectsMalformedModelBuffers) {
  EXPECT_FALSE(TenjiAdapter::Create("bad", "bad").ok());
  EXPECT_FALSE(TenjiAdapter::Create(std::string(4096, '\0'),
                                    std::string(4096, '\0'))
                   .ok());

  // A verifier-valid root with missing nested Mecari tables must be rejected
  // by the shared Engine validator, before the official converter is built.
  flatbuffers::FlatBufferBuilder mecari_builder;
  const auto mecari_root =
      mecari::CreateJapaneseAnalyzerWithLinearNodeScorerData(mecari_builder);
  mecari::FinishJapaneseAnalyzerWithLinearNodeScorerDataBuffer(
      mecari_builder, mecari_root);
  const std::string incomplete_mecari(
      reinterpret_cast<const char*>(mecari_builder.GetBufferPointer()),
      mecari_builder.GetSize());
  EXPECT_FALSE(TenjiAdapter::Create(incomplete_mecari, "bad").ok());

  // A verifier-valid outer whitespace table with an incomplete nested MaxEnt
  // table must be rejected by the semantic classifier checks.
  flatbuffers::FlatBufferBuilder nested_builder;
  const auto nested_root =
      subako_nlp::CreateMaxEntClassifierData(nested_builder);
  subako_nlp::FinishMaxEntClassifierDataBuffer(nested_builder, nested_root);
  flatbuffers::FlatBufferBuilder whitespace_builder;
  const auto nested_vector = whitespace_builder.CreateVector(
      nested_builder.GetBufferPointer(), nested_builder.GetSize());
  const auto whitespace_root = tenji::CreateTenjiWhitespaceModelDataFb(
      whitespace_builder, 1, nested_vector);
  tenji::FinishTenjiWhitespaceModelDataFbBuffer(whitespace_builder,
                                                whitespace_root);
  const std::string incomplete_whitespace(
      reinterpret_cast<const char*>(whitespace_builder.GetBufferPointer()),
      whitespace_builder.GetSize());
  EXPECT_FALSE(TenjiAdapter::Create("bad", incomplete_whitespace).ok());

  // A compressed input with a tiny decompressed limit must fail before any
  // FlatBuffer dereference.  This exercises the bounded XZ path without
  // requiring a model fixture.
  const std::string tiny_xz("\xfd" "7zXZ\0", 6);
  EXPECT_FALSE(TenjiAdapter::Create(tiny_xz, "bad", {}, 1).ok());
}

TEST(TenjiModelTest, ConvertsOfficialAcceptanceExample) {
  auto models = LoadTenjiModels();
  if (!models.has_value()) {
    GTEST_SKIP() << "MECARI_TEST_MODEL_DIR or Tenji model files are missing";
  }
  {
    flatbuffers::FlatBufferBuilder nested_builder;
    const auto nested_root =
        subako_nlp::CreateMaxEntClassifierData(nested_builder);
    subako_nlp::FinishMaxEntClassifierDataBuffer(nested_builder, nested_root);
    flatbuffers::FlatBufferBuilder whitespace_builder;
    const auto nested_vector = whitespace_builder.CreateVector(
        nested_builder.GetBufferPointer(), nested_builder.GetSize());
    const auto whitespace_root = tenji::CreateTenjiWhitespaceModelDataFb(
        whitespace_builder, 1, nested_vector);
    tenji::FinishTenjiWhitespaceModelDataFbBuffer(whitespace_builder,
                                                  whitespace_root);
    const std::string incomplete_whitespace(
        reinterpret_cast<const char*>(whitespace_builder.GetBufferPointer()),
        whitespace_builder.GetSize());
    EXPECT_FALSE(
        TenjiAdapter::Create(models->mecari, incomplete_whitespace).ok());
  }
  auto adapter = TenjiAdapter::Create(models->mecari, models->whitespace,
                                      models->aligner.value_or(""));
  ASSERT_TRUE(adapter.ok()) << adapter.status();

  auto kana = (*adapter)->JapaneseToKanaForTenji("東京の23区");
  ASSERT_TRUE(kana.ok()) << kana.status();
  EXPECT_EQ(kana->output, "とーきょーの 23く");
  auto braille = (*adapter)->JapaneseToTenji("東京の23区");
  ASSERT_TRUE(braille.ok()) << braille.status();
  EXPECT_EQ(braille->output, "⠞⠒⠈⠪⠒⠎⠀⠼⠃⠉⠩");
}

TEST(TenjiModelTest, ConcurrentModelConversionIsDeterministic) {
  auto models = LoadTenjiModels();
  if (!models.has_value()) {
    GTEST_SKIP() << "MECARI_TEST_MODEL_DIR or Tenji model files are missing";
  }
  auto adapter = TenjiAdapter::Create(models->mecari, models->whitespace,
                                      models->aligner.value_or(""));
  ASSERT_TRUE(adapter.ok()) << adapter.status();

  constexpr int kCalls = 8;
  std::vector<std::future<std::string>> calls;
  calls.reserve(kCalls);
  for (int i = 0; i < kCalls; ++i) {
    calls.push_back(std::async(std::launch::async, [&adapter] {
      auto result = (*adapter)->JapaneseToTenji("東京の23区");
      return result.ok() ? result->output : result.status().ToString();
    }));
  }
  const std::string expected = calls.front().get();
  ASSERT_EQ(expected, "⠞⠒⠈⠪⠒⠎⠀⠼⠃⠉⠩");
  for (size_t i = 1; i < calls.size(); ++i) EXPECT_EQ(calls[i].get(), expected);
}

}  // namespace
