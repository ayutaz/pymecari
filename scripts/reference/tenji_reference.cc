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

// Small, independent reference executable for google/tenji.
//
// This program deliberately calls the upstream C++ APIs directly.  It does
// not load pymecari's native library, and it does not duplicate the conversion
// rules.  One UTF-8 input line is read from stdin and one JSON result is
// written to stdout.  ICU Edits are serialized in the same byte-coordinate
// form used by the official implementation.

#include <cstdint>
#include <fstream>
#include <iostream>
#include <limits>
#include <sstream>
#include <string>
#include <string_view>
#include <optional>
#include <vector>

#include "absl/strings/string_view.h"
#include "tenji/japanese_to_tenji_converter.h"
#include "tenji/kana_to_tenji.h"
#include "tenji/tenji_to_kana.h"
#include "mecari/web_demo/mecari_web_demo_core.h"
#include "unicode/edits.h"
#include "unicode/utypes.h"

namespace {

enum class Stage {
  kKanaToTenji,
  kTenjiToHiragana,
  kJapaneseToKana,
  kJapaneseToTenji,
  kAnalyzer,
};

struct Options {
  Stage stage = Stage::kKanaToTenji;
  std::string mecari_model;
  std::string whitespace_model;
  std::string aligner_model;
  std::string analyzer_model;
};

std::string JsonEscape(std::string_view value) {
  std::string escaped;
  escaped.reserve(value.size() + 8);
  constexpr char kHex[] = "0123456789abcdef";
  for (unsigned char byte : value) {
    switch (byte) {
      case '"':
        escaped += "\\\"";
        break;
      case '\\':
        escaped += "\\\\";
        break;
      case '\b':
        escaped += "\\b";
        break;
      case '\f':
        escaped += "\\f";
        break;
      case '\n':
        escaped += "\\n";
        break;
      case '\r':
        escaped += "\\r";
        break;
      case '\t':
        escaped += "\\t";
        break;
      default:
        if (byte < 0x20) {
          escaped += "\\u00";
          escaped.push_back(kHex[(byte >> 4) & 0xf]);
          escaped.push_back(kHex[byte & 0xf]);
        } else {
          escaped.push_back(static_cast<char>(byte));
        }
    }
  }
  return escaped;
}

bool ReadBytes(const std::string& path, std::vector<uint8_t>* bytes,
               std::string* error) {
  std::ifstream input(path, std::ios::binary);
  if (!input) {
    *error = "cannot open model: " + path;
    return false;
  }
  input.seekg(0, std::ios::end);
  const std::streamoff size = input.tellg();
  if (size < 0 || static_cast<uint64_t>(size) >
                      static_cast<uint64_t>(std::numeric_limits<size_t>::max())) {
    *error = "cannot determine model size: " + path;
    return false;
  }
  input.seekg(0, std::ios::beg);
  bytes->resize(static_cast<size_t>(size));
  if (!bytes->empty()) {
    input.read(reinterpret_cast<char*>(bytes->data()),
               static_cast<std::streamsize>(bytes->size()));
    if (!input) {
      *error = "short model read: " + path;
      return false;
    }
  }
  return true;
}

std::string SerializeEdits(const icu::Edits& edits) {
  UErrorCode error = U_ZERO_ERROR;
  auto iterator = edits.getFineIterator();
  std::ostringstream output;
  output << '[';
  bool first = true;
  while (iterator.next(error)) {
    if (!first) output << ',';
    first = false;
    output << "{\"has_change\":" << (iterator.hasChange() ? "true" : "false")
           << ",\"source_index\":" << iterator.sourceIndex()
           << ",\"old_length\":" << iterator.oldLength()
           << ",\"destination_index\":" << iterator.destinationIndex()
           << ",\"new_length\":" << iterator.newLength() << '}';
  }
  output << ']';
  if (U_FAILURE(error)) return "null";
  return output.str();
}

std::string ErrorJson(std::string_view message) {
  return "{\"error\":\"" + JsonEscape(message) + "\"}";
}

std::string ResultJson(std::string_view output, const icu::Edits& edits,
                       int32_t supported_prefix_bytes,
                       std::string_view diagnostics = {}) {
  std::string json = "{\"output\":\"" + JsonEscape(output) +
                     "\",\"edits\":" + SerializeEdits(edits) +
                     ",\"supported_prefix_bytes\":" +
                     std::to_string(supported_prefix_bytes) +
                     ",\"diagnostics\":";
  if (diagnostics.empty()) {
    json += "null";
  } else {
    json += "\"" + JsonEscape(diagnostics) + "\"";
  }
  json += '}';
  return json;
}

std::string AnalyzerResultJson(
    const mecari::web_demo::WebDemoAnalysisResult& result) {
  std::string json = "{\"normalized_text\":\"" +
                     JsonEscape(result.normalized_text) + "\",\"tokens\":[";
  bool first_token = true;
  for (const auto& token : result.tokens) {
    if (!first_token) json += ',';
    first_token = false;
    json += "{\"surface\":\"" + JsonEscape(token.surface) +
            "\",\"normalized_surface\":\"" +
            JsonEscape(token.normalized_surface) +
            "\",\"orig_byte_begin\":" +
            std::to_string(token.orig_byte_begin) +
            ",\"orig_byte_end\":" + std::to_string(token.orig_byte_end) +
            ",\"norm_byte_begin\":" +
            std::to_string(token.norm_byte_begin) +
            ",\"norm_byte_end\":" + std::to_string(token.norm_byte_end) +
            ",\"pron_parts\":[";
    bool first_part = true;
    for (const auto& part : token.pron_parts) {
      if (!first_part) json += ',';
      first_part = false;
      json += "{\"pronunciation\":\"" + JsonEscape(part.pronunciation) +
              "\",\"has_accent\":" +
              std::string(part.has_accent ? "true" : "false") + "}";
    }
    json += "]}";
  }
  json += "]}";
  return json;
}

bool ParseOptions(int argc, char** argv, Options* options, std::string* error) {
  for (int i = 1; i < argc; ++i) {
    const std::string_view argument(argv[i]);
    auto value = [&](std::string* destination) -> bool {
      if (++i >= argc) {
        *error = "missing value for " + std::string(argument);
        return false;
      }
      *destination = argv[i];
      return true;
    };
    if (argument == "--stage") {
      std::string stage;
      if (!value(&stage)) return false;
      if (stage == "kana_to_tenji") {
        options->stage = Stage::kKanaToTenji;
      } else if (stage == "tenji_to_hiragana") {
        options->stage = Stage::kTenjiToHiragana;
      } else if (stage == "japanese_to_kana") {
        options->stage = Stage::kJapaneseToKana;
      } else if (stage == "japanese_to_tenji") {
        options->stage = Stage::kJapaneseToTenji;
      } else if (stage == "analyzer") {
        options->stage = Stage::kAnalyzer;
      } else {
        *error = "unknown stage: " + stage;
        return false;
      }
    } else if (argument == "--mecari-model") {
      if (!value(&options->mecari_model)) return false;
    } else if (argument == "--whitespace-model") {
      if (!value(&options->whitespace_model)) return false;
    } else if (argument == "--aligner-model") {
      if (!value(&options->aligner_model)) return false;
    } else if (argument == "--analyzer-model") {
      if (!value(&options->analyzer_model)) return false;
    } else if (argument == "--help" || argument == "-h") {
      *error =
          "usage: tenji_reference --stage STAGE [--mecari-model PATH "
          "--whitespace-model PATH [--aligner-model PATH] "
          "[--analyzer-model PATH]] < input.txt";
      return false;
    } else {
      *error = "unknown argument: " + std::string(argument);
      return false;
    }
  }
  if ((options->stage == Stage::kJapaneseToKana ||
       options->stage == Stage::kJapaneseToTenji) &&
      (options->mecari_model.empty() || options->whitespace_model.empty())) {
    *error = "model-backed stages require --mecari-model and --whitespace-model";
    return false;
  }
  if (options->stage == Stage::kAnalyzer && options->analyzer_model.empty()) {
    *error = "analyzer stage requires --analyzer-model";
    return false;
  }
  return true;
}

int Main(int argc, char** argv) {
  Options options;
  std::string error;
  if (!ParseOptions(argc, argv, &options, &error)) {
    std::cerr << error << '\n';
    return 2;
  }

  std::vector<uint8_t> mecari_model;
  std::vector<uint8_t> whitespace_model;
  std::vector<uint8_t> aligner_model;
  std::optional<tenji::JapaneseToTenjiConverter<>> converter;
  std::optional<mecari::web_demo::MecariWebDemoEngine> analyzer;
  if (options.stage == Stage::kJapaneseToKana ||
      options.stage == Stage::kJapaneseToTenji) {
    if (!ReadBytes(options.mecari_model, &mecari_model, &error) ||
        !ReadBytes(options.whitespace_model, &whitespace_model, &error) ||
        (!options.aligner_model.empty() &&
         !ReadBytes(options.aligner_model, &aligner_model, &error))) {
      std::cerr << error << '\n';
      return 2;
    }
    const void* aligner = aligner_model.empty() ? nullptr : aligner_model.data();
    auto created = tenji::JapaneseToTenjiConverter<>::Create(
        mecari_model.data(), whitespace_model.data(), aligner);
    if (!created.ok()) {
      std::cerr << "converter creation failed: " << created.status() << '\n';
      return 2;
    }
    converter.emplace(std::move(*created));
  }
  if (options.stage == Stage::kAnalyzer) {
    std::vector<uint8_t> analyzer_model;
    if (!ReadBytes(options.analyzer_model, &analyzer_model, &error)) {
      std::cerr << error << '\n';
      return 2;
    }
    analyzer.emplace();
    const absl::string_view model_bytes(
        reinterpret_cast<const char*>(analyzer_model.data()),
        analyzer_model.size());
    const absl::Status status = analyzer->LoadModelBytes("model", model_bytes);
    if (!status.ok()) {
      std::cerr << "analyzer model load failed: " << status << '\n';
      return 2;
    }
  }

  std::string line;
  while (std::getline(std::cin, line)) {
    icu::Edits edits;
    if (line.size() > static_cast<size_t>(std::numeric_limits<int32_t>::max())) {
      std::cout << ErrorJson("input line is too large for ICU Edits") << '\n';
      continue;
    }
    if (options.stage == Stage::kAnalyzer) {
      const auto analyzed = analyzer->Analyze("model", line);
      if (!analyzed.ok()) {
        std::cout << ErrorJson(analyzed.status().ToString()) << '\n';
      } else {
        std::cout << AnalyzerResultJson(*analyzed) << '\n';
      }
      continue;
    }
    edits.addUnchanged(static_cast<int32_t>(line.size()));
    std::string diagnostics;
    absl::StatusOr<std::string> result = absl::InvalidArgumentError("uninitialized");
    switch (options.stage) {
      case Stage::kKanaToTenji:
        result = tenji::KanaToTenji(line, &edits);
        break;
      case Stage::kTenjiToHiragana:
        result = tenji::TenjiToHiragana(line, &edits);
        break;
      case Stage::kJapaneseToKana:
        result = converter->ToKanaForTenji(line, &edits, &diagnostics);
        break;
      case Stage::kJapaneseToTenji:
        result = converter->ToTenji(line, &edits, &diagnostics);
        break;
    }
    if (!result.ok()) {
      std::cout << ErrorJson(result.status().ToString()) << '\n';
      continue;
    }
    int32_t supported_prefix_bytes = static_cast<int32_t>(line.size());
    if (options.stage == Stage::kKanaToTenji) {
      supported_prefix_bytes = tenji::KanaToTenjiSupportedPrefixLen(line);
    }
    std::cout << ResultJson(*result, edits, supported_prefix_bytes, diagnostics)
              << '\n';
  }
  return 0;
}

}  // namespace

int main(int argc, char** argv) { return Main(argc, argv); }
