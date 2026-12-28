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
// Profiling tool for the pymecari engine (not shipped in wheels).
//
//   mecari_profile --model=/path/mecari_prons_pitch.bin.xz --input=lines.txt
//                  [--repeat=3] [--warmup=1] [--threads=1] [--no-stages]
//                  [--create-runs=5] [--dump=out.jsonl]
//                  [--kind=json|compact|parts|pron] [--batch]
//
// Prints one JSON object (stdout) with the Engine::Create stage timings
// (median over --create-runs), the AnalyzeJson stage totals and throughput.
// The input has one text per line (LF; a trailing CR is kept as part of the
// text, empty lines are analyzed too). With --threads>1 every thread runs the
// whole input (`repeat` times) on one shared engine (C++ only, no Python), so
// the numbers are an upper bound for any binding. --no-stages runs without
// stage timers (the production path), e.g. under `perf record`. --batch runs
// the whole input through pymecari::AnalyzeBatch (the code behind
// mecari_engine_analyze_batch) with --threads threads, `repeat` times.

#include <algorithm>
#include <atomic>
#include <chrono>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <fstream>
#include <memory>
#include <sstream>
#include <string>
#include <thread>
#include <vector>

#include "absl/status/statusor.h"
#include "absl/strings/match.h"
#include "absl/strings/str_cat.h"
#include "absl/strings/string_view.h"
#include "pymecari_native/src/batch.h"
#include "pymecari_native/src/engine.h"

namespace {

using Clock = std::chrono::steady_clock;

struct Args {
  std::string model;
  std::string input;
  std::string dump;
  int repeat = 3;
  int warmup = 1;
  int threads = 1;
  int create_runs = 5;
  bool stages = true;
  bool batch = false;
  std::string kind = "json";
};

bool ParseFlag(absl::string_view arg, absl::string_view name,
               std::string* out) {
  const std::string prefix = absl::StrCat("--", name, "=");
  if (!absl::StartsWith(arg, prefix)) return false;
  *out = std::string(arg.substr(prefix.size()));
  return true;
}

bool ReadFile(const std::string& path, std::string* out) {
  std::ifstream f(path, std::ios::binary);
  if (!f) return false;
  std::ostringstream ss;
  ss << f.rdbuf();
  *out = std::move(ss).str();
  return true;
}

int64_t NsSince(Clock::time_point t0) {
  return std::chrono::duration_cast<std::chrono::nanoseconds>(Clock::now() -
                                                              t0)
      .count();
}

double Ms(int64_t ns) { return static_cast<double>(ns) / 1e6; }

int64_t Median(std::vector<int64_t> v) {
  if (v.empty()) return 0;
  std::sort(v.begin(), v.end());
  return v[v.size() / 2];
}

}  // namespace

int main(int argc, char** argv) {
  Args args;
  for (int i = 1; i < argc; ++i) {
    const absl::string_view a(argv[i]);
    std::string v;
    if (ParseFlag(a, "model", &args.model) ||
        ParseFlag(a, "input", &args.input) ||
        ParseFlag(a, "dump", &args.dump)) {
    } else if (ParseFlag(a, "repeat", &v)) {
      args.repeat = std::atoi(v.c_str());
    } else if (ParseFlag(a, "warmup", &v)) {
      args.warmup = std::atoi(v.c_str());
    } else if (ParseFlag(a, "threads", &v)) {
      args.threads = std::max(1, std::atoi(v.c_str()));
    } else if (ParseFlag(a, "create-runs", &v)) {
      args.create_runs = std::max(1, std::atoi(v.c_str()));
    } else if (ParseFlag(a, "kind", &args.kind)) {
    } else if (a == "--batch") {
      args.batch = true;
    } else if (a == "--no-stages") {
      args.stages = false;
    } else {
      std::fprintf(stderr, "unknown argument: %s\n", argv[i]);
      return 2;
    }
  }
  if (args.model.empty() || args.input.empty()) {
    std::fprintf(stderr, "usage: mecari_profile --model=M --input=F ...\n");
    return 2;
  }

  pymecari::Engine::OutputKind kind;
  if (args.kind == "json") {
    kind = pymecari::Engine::OutputKind::kJson;
  } else if (args.kind == "compact") {
    kind = pymecari::Engine::OutputKind::kCompactJson;
  } else if (args.kind == "parts") {
    kind = pymecari::Engine::OutputKind::kPartsJson;
  } else if (args.kind == "pron") {
    kind = pymecari::Engine::OutputKind::kPron;
  } else {
    std::fprintf(stderr, "unknown --kind=%s\n", args.kind.c_str());
    return 2;
  }

  std::string model_bytes;
  const auto t_read0 = Clock::now();
  if (!ReadFile(args.model, &model_bytes)) {
    std::fprintf(stderr, "cannot read %s\n", args.model.c_str());
    return 1;
  }
  const int64_t read_ns = NsSince(t_read0);

  std::string input;
  if (!ReadFile(args.input, &input)) {
    std::fprintf(stderr, "cannot read %s\n", args.input.c_str());
    return 1;
  }
  std::vector<absl::string_view> lines;
  size_t total_bytes = 0;
  {
    absl::string_view rest(input);
    while (!rest.empty()) {
      const size_t nl = rest.find('\n');
      const absl::string_view line =
          nl == absl::string_view::npos ? rest : rest.substr(0, nl);
      lines.push_back(line);
      total_bytes += line.size();
      if (nl == absl::string_view::npos) break;
      rest.remove_prefix(nl + 1);
    }
  }

  // Engine::Create, repeated (each run builds and destroys an engine).
  std::vector<int64_t> c_total, c_xz, c_copy, c_verify, c_res, c_an;
  std::unique_ptr<pymecari::Engine> engine;
  uint64_t raw_bytes = 0;
  for (int r = 0; r < args.create_runs; ++r) {
    engine.reset();
    pymecari::CreateProfile cp;
    const auto t0 = Clock::now();
    absl::StatusOr<std::unique_ptr<pymecari::Engine>> e =
        pymecari::Engine::Create(model_bytes, 0, &cp);
    const int64_t total = NsSince(t0);
    if (!e.ok()) {
      std::fprintf(stderr, "Create failed: %s\n",
                   std::string(e.status().message()).c_str());
      return 1;
    }
    engine = *std::move(e);
    c_total.push_back(total);
    c_xz.push_back(cp.xz_ns);
    c_copy.push_back(cp.copy_ns);
    c_verify.push_back(cp.verify_ns);
    c_res.push_back(cp.resources_ns);
    c_an.push_back(cp.analyzer_ns);
    raw_bytes = cp.raw_bytes;
  }

  // First call (cold caches).
  int64_t first_call_ns = 0;
  if (!lines.empty()) {
    const auto t0 = Clock::now();
    (void)engine->AnalyzeJson(lines[0]);
    first_call_ns = NsSince(t0);
  }

  for (int w = 0; w < args.warmup; ++w) {
    for (absl::string_view line : lines) (void)engine->AnalyzeJson(line);
  }

  if (!args.dump.empty()) {
    std::ofstream out(args.dump, std::ios::binary);
    for (absl::string_view line : lines) {
      absl::StatusOr<std::string> j = engine->Analyze(line, kind);
      out << (j.ok() ? *j : absl::StrCat("ERROR ", j.status().message()))
          << '\n';
    }
  }

  std::vector<pymecari::AnalyzeProfile> profiles(args.threads);
  std::vector<int64_t> errors(args.threads, 0);
  std::vector<int64_t> out_bytes(args.threads, 0);
  std::vector<std::vector<int64_t>> latencies(args.threads);
  std::atomic<int> ready{0};
  std::atomic<bool> go{false};
  auto worker = [&](int t) {
    pymecari::AnalyzeProfile* prof = args.stages ? &profiles[t] : nullptr;
    if (args.threads == 1) latencies[t].reserve(lines.size() * args.repeat);
    ready.fetch_add(1);
    while (!go.load(std::memory_order_acquire)) std::this_thread::yield();
    for (int r = 0; r < args.repeat; ++r) {
      for (absl::string_view line : lines) {
        const auto t0 = Clock::now();
        absl::StatusOr<std::string> j = engine->Analyze(line, kind, prof);
        if (args.threads == 1) latencies[t].push_back(NsSince(t0));
        if (!j.ok()) {
          ++errors[t];
        } else {
          out_bytes[t] += static_cast<int64_t>(j->size());
        }
      }
    }
  };
  int64_t wall_ns = 0;
  if (args.batch) {
    const auto t_start = Clock::now();
    for (int r = 0; r < args.repeat; ++r) {
      pymecari::BatchResult br;
      pymecari::AnalyzeBatch(*engine, lines, kind, args.threads, nullptr, &br);
      for (int32_t st : br.status) errors[0] += st != 0 ? 1 : 0;
      out_bytes[0] += static_cast<int64_t>(br.data.size());
    }
    wall_ns = NsSince(t_start);
  } else {
    std::vector<std::thread> pool;
    for (int t = 0; t < args.threads; ++t) pool.emplace_back(worker, t);
    while (ready.load() < args.threads) std::this_thread::yield();
    const auto t_start = Clock::now();
    go.store(true, std::memory_order_release);
    for (auto& th : pool) th.join();
    wall_ns = NsSince(t_start);
  }

  pymecari::AnalyzeProfile sum;
  int64_t err = 0, obytes = 0;
  for (int t = 0; t < args.threads; ++t) {
    const auto& p = profiles[t];
    sum.validate_ns += p.validate_ns;
    sum.normalize_ns += p.normalize_ns;
    sum.analyze_ns += p.analyze_ns;
    sum.accent_ns += p.accent_ns;
    sum.extract_ns += p.extract_ns;
    sum.serialize_ns += p.serialize_ns;
    sum.calls += p.calls;
    err += errors[t];
    obytes += out_bytes[t];
  }
  const int64_t n_calls = static_cast<int64_t>(lines.size()) * args.repeat *
                          (args.batch ? 1 : args.threads);
  const double secs = static_cast<double>(wall_ns) / 1e9;

  std::string lat;
  if (!args.batch && args.threads == 1 && !latencies[0].empty()) {
    std::vector<int64_t> v = latencies[0];
    std::sort(v.begin(), v.end());
    auto pct = [&](double q) {
      return Ms(v[std::min(v.size() - 1, static_cast<size_t>(q * (v.size() - 1) + 0.5))]);
    };
    lat = absl::StrCat(",\"latency_ms\":{\"p50\":", pct(0.50), ",\"p95\":",
                       pct(0.95), ",\"p99\":", pct(0.99), ",\"max\":",
                       Ms(v.back()), "}");
  }

  std::printf(
      "%s\n",
      absl::StrCat(
          "{\"model\":\"", args.model, "\",\"model_file_bytes\":",
          model_bytes.size(), ",\"raw_flatbuffer_bytes\":", raw_bytes,
          ",\"read_file_ms\":", Ms(read_ns), ",\"create_runs\":",
          args.create_runs, ",\"create_ms_median\":{\"total\":",
          Ms(Median(c_total)), ",\"xz\":", Ms(Median(c_xz)), ",\"copy\":",
          Ms(Median(c_copy)), ",\"verify\":", Ms(Median(c_verify)),
          ",\"resources\":", Ms(Median(c_res)), ",\"analyzer\":",
          Ms(Median(c_an)), "},\"first_call_ms\":", Ms(first_call_ns),
          ",\"lines\":", lines.size(), ",\"input_bytes\":", total_bytes,
          ",\"repeat\":", args.repeat, ",\"threads\":", args.threads,
          ",\"stages_enabled\":", args.stages && !args.batch ? "true" : "false",
          ",\"kind\":\"", args.kind, "\",\"batch\":", args.batch ? "true" : "false",
          ",\"calls\":", n_calls, ",\"errors\":", err, ",\"output_bytes\":",
          obytes, ",\"wall_s\":", secs, ",\"calls_per_s\":",
          secs > 0 ? n_calls / secs : 0.0,
          ",\"stage_ms_total\":{\"validate\":", Ms(sum.validate_ns),
          ",\"normalize\":", Ms(sum.normalize_ns), ",\"analyze\":",
          Ms(sum.analyze_ns), ",\"accent\":", Ms(sum.accent_ns),
          ",\"extract\":", Ms(sum.extract_ns), ",\"serialize\":",
          Ms(sum.serialize_ns), "}", lat, "}")
          .c_str());
  return err == 0 ? 0 : 3;
}
