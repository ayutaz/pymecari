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
// Batch analysis on native threads (mecari_engine_analyze_batch).

#ifndef PYMECARI_NATIVE_SRC_BATCH_H_
#define PYMECARI_NATIVE_SRC_BATCH_H_

#include <atomic>
#include <cstdint>
#include <string>
#include <vector>

#include "absl/strings/string_view.h"
#include "absl/types/span.h"
#include "pymecari_native/src/engine.h"

namespace pymecari {

// Results of a batch, in input order. Item i is
// data[offsets[i], offsets[i + 1]): the output when status[i] == 0 (OK),
// otherwise the error message (status = absl::StatusCode).
struct BatchResult {
  std::vector<int32_t> status;
  std::vector<uint64_t> offsets;  // size() == status.size() + 1
  std::string data;
};

// Upper bound for num_threads (larger requests are clamped).
inline constexpr int kMaxBatchThreads = 256;

// Bound the caller-controlled metadata allocation made before workers start.
// A million entries still permits large dataset shards while preventing a
// hostile size_t from turning this API into an unbounded vector allocation.
inline constexpr std::size_t kMaxBatchItems = std::size_t{1} << 20;

// Analyzes every text with engine.Analyze(text, kind) on up to `num_threads`
// threads (0 = std::thread::hardware_concurrency(); never more threads than
// texts; 1 = only the calling thread, no thread is created). Items are taken
// from a shared counter, so long and short texts balance across threads.
// `cancel_flag` (optional): points to caller-owned int32_t storage that is
// updated with atomic stores; it is polled before each item. Once it is
// non-zero, items that have not started get CANCELLED with the message
// "Cancelled.".
// One bad item (e.g. invalid UTF-8) does not stop the others.
void AnalyzeBatch(const Engine& engine, absl::Span<const absl::string_view> texts,
                  Engine::OutputKind kind, int num_threads,
                  const int32_t* cancel_flag, BatchResult* out);

}  // namespace pymecari

#endif  // PYMECARI_NATIVE_SRC_BATCH_H_
