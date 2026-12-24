// Small independent reference for Mecari auxiliary models.
// It calls google/mecari directly and emits one JSON object per input line.

#include <cstdint>
#include <fstream>
#include <iostream>
#include <limits>
#include <memory>
#include <optional>
#include <string>
#include <string_view>
#include <vector>

#include "absl/strings/string_view.h"
#include "absl/types/span.h"
#include "flatbuffers/verifier.h"
#include "mecari/foreign_script/foreign_to_kana/foreign_to_kana.h"
#include "mecari/foreign_script/foreign_to_kana/foreign_to_kana_model_data.lite.fbs.h"
#include "mecari/pron_converter/pron_aligner.h"
#include "mecari/pron_converter/pron_aligner_data.h"
#include "mecari/pron_converter/pron_converter.h"
#include "unicode/utf8.h"

namespace {

enum class Stage { kForeign, kAlign, kToPron };

struct Options {
  Stage stage = Stage::kForeign;
  std::string foreign_model;
  std::string aligner_model;
  bool robust = false;
};

std::string JsonEscape(std::string_view value) {
  std::string out;
  constexpr char kHex[] = "0123456789abcdef";
  for (unsigned char c : value) {
    switch (c) {
      case '"': out += "\\\""; break;
      case '\\': out += "\\\\"; break;
      case '\n': out += "\\n"; break;
      case '\r': out += "\\r"; break;
      case '\t': out += "\\t"; break;
      default:
        if (c < 0x20) {
          out += "\\u00";
          out.push_back(kHex[c >> 4]);
          out.push_back(kHex[c & 15]);
        } else {
          out.push_back(static_cast<char>(c));
        }
    }
  }
  return out;
}

bool ReadFile(const std::string& path, std::vector<uint8_t>* out,
              std::string* error) {
  std::ifstream input(path, std::ios::binary);
  if (!input) {
    *error = "cannot open model: " + path;
    return false;
  }
  input.seekg(0, std::ios::end);
  const std::streamoff size = input.tellg();
  if (size < 0) {
    *error = "cannot determine model size: " + path;
    return false;
  }
  input.seekg(0, std::ios::beg);
  out->resize(static_cast<size_t>(size));
  if (!out->empty()) {
    input.read(reinterpret_cast<char*>(out->data()),
               static_cast<std::streamsize>(out->size()));
    if (!input) {
      *error = "short model read: " + path;
      return false;
    }
  }
  return true;
}

std::string ErrorJson(std::string_view error) {
  return "{\"error\":\"" + JsonEscape(error) + "\"}";
}

bool ParseOptions(int argc, char** argv, Options* options, std::string* error) {
  for (int i = 1; i < argc; ++i) {
    const std::string_view arg(argv[i]);
    auto value = [&](std::string* dest) {
      if (++i >= argc) {
        *error = "missing value for " + std::string(arg);
        return false;
      }
      *dest = argv[i];
      return true;
    };
    if (arg == "--stage") {
      std::string stage;
      if (!value(&stage)) return false;
      if (stage == "foreign") options->stage = Stage::kForeign;
      else if (stage == "align") options->stage = Stage::kAlign;
      else if (stage == "to_pron") options->stage = Stage::kToPron;
      else {
        *error = "unknown stage: " + stage;
        return false;
      }
    } else if (arg == "--foreign-model") {
      if (!value(&options->foreign_model)) return false;
    } else if (arg == "--aligner-model") {
      if (!value(&options->aligner_model)) return false;
    } else if (arg == "--robust") {
      options->robust = true;
    } else {
      *error = "unknown argument: " + std::string(arg);
      return false;
    }
  }
  if (options->stage == Stage::kForeign && options->foreign_model.empty()) {
    *error = "foreign stage requires --foreign-model";
    return false;
  }
  if (options->stage != Stage::kForeign && options->aligner_model.empty()) {
    *error = "align/to_pron stage requires --aligner-model";
    return false;
  }
  return true;
}

std::string ForeignJson(
    const std::vector<mecari::foreign_to_kana::WordResult>& words) {
  std::string out = "[";
  for (size_t i = 0; i < words.size(); ++i) {
    if (i != 0) out += ',';
    out += "{\"surface\":\"" + JsonEscape(words[i].surface) +
           "\",\"pron\":";
    if (words[i].hiragana.ok()) {
      out += "\"" + JsonEscape(*words[i].hiragana) + "\"";
    } else {
      out += "null";
    }
    out += "}";
  }
  return out + "]";
}

std::string AlignmentJson(
    const mecari::japanese_pron_aligner::PronAlignment& alignment,
    uint32_t cost) {
  std::string out = "{\"cost\":";
  if (cost == mecari::japanese_pron_aligner::kUnalignedCost) out += "null";
  else out += std::to_string(cost);
  out += ",\"alignment\":[";
  for (size_t i = 0; i < alignment.size(); ++i) {
    if (i != 0) out += ',';
    out += "[\"" + JsonEscape(alignment[i].first) + "\",\"" +
           JsonEscape(alignment[i].second) + "\"]";
  }
  return out + "]}";
}

int Main(int argc, char** argv) {
  Options options;
  std::string error;
  if (!ParseOptions(argc, argv, &options, &error)) {
    std::cerr << error << '\n';
    return 2;
  }

  std::vector<uint8_t> model;
  if (!ReadFile(options.stage == Stage::kForeign ? options.foreign_model
                                                : options.aligner_model,
                &model, &error)) {
    std::cerr << error << '\n';
    return 2;
  }

  std::unique_ptr<mecari::foreign_to_kana::ForeignToKanaConverter> foreign;
  std::optional<mecari::japanese_pron_aligner::PronAlignerData> aligner_data;
  if (options.stage == Stage::kForeign) {
    flatbuffers::Verifier verifier(model.data(), model.size());
    if (!mecari::foreign_to_kana::VerifyForeignToKanaModelDataBuffer(verifier)) {
      std::cerr << "invalid foreign model\n";
      return 2;
    }
    auto created = mecari::foreign_to_kana::ForeignToKanaConverter::Create(
        model.data());
    if (!created.ok()) {
      std::cerr << created.status() << '\n';
      return 2;
    }
    foreign = std::make_unique<mecari::foreign_to_kana::ForeignToKanaConverter>(
        std::move(*created));
  } else {
    auto created = mecari::japanese_pron_aligner::PronAlignerData::FromFlatBuffer(
        absl::MakeConstSpan(model.data(), model.size()));
    if (!created.ok()) {
      std::cerr << created.status() << '\n';
      return 2;
    }
    aligner_data.emplace(std::move(*created));
  }

  std::string line;
  while (std::getline(std::cin, line)) {
    if (options.stage == Stage::kForeign) {
      const auto result = foreign->Convert(line);
      if (!result.ok()) std::cout << ErrorJson(result.status().ToString()) << '\n';
      else std::cout << ForeignJson(*result) << '\n';
      continue;
    }
    const size_t tab = line.find('\t');
    if (tab == std::string::npos) {
      std::cout << ErrorJson("expected tab-separated surface and pronunciation") << '\n';
      continue;
    }
    const absl::string_view surface(line.data(), tab);
    if (options.stage == Stage::kAlign) {
      const absl::string_view second(line.data() + tab + 1,
                                     line.size() - tab - 1);
      uint32_t cost = mecari::japanese_pron_aligner::kUnalignedCost;
      const auto alignment = options.robust
          ? mecari::japanese_pron_aligner::GetRobustPronAlignment(
                surface, second, *aligner_data, &cost)
          : mecari::japanese_pron_aligner::GetPronAlignment(
                surface, second, *aligner_data, &cost);
      std::cout << AlignmentJson(alignment, cost) << '\n';
    } else {
      const size_t mode_tab = line.find('\t', tab + 1);
      const absl::string_view reading(
          line.data() + tab + 1,
          (mode_tab == std::string::npos ? line.size() : mode_tab) - tab - 1);
      const bool for_tenji = mode_tab != std::string::npos &&
                             line.substr(mode_tab + 1) == "1";
      mecari::japanese_pron_converter::ToPronConversionOptions conversion;
      conversion.mode = for_tenji
          ? mecari::japanese_pron_converter::ToPronConversionOptions::kForTenji
          : mecari::japanese_pron_converter::ToPronConversionOptions::kForHyojungoTts;
      const auto result = mecari::japanese_pron_converter::ToPron(
          *aligner_data, surface, reading, conversion);
      std::cout << "{\"output\":\"" << JsonEscape(result) << "\"}\n";
    }
  }
  return 0;
}

}  // namespace

int main(int argc, char** argv) { return Main(argc, argv); }
