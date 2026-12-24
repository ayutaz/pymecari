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

#include "pymecari_native/src/batch.h"

#include <algorithm>
#include <atomic>
#include <cstddef>
#include <cstdint>
#include <string>
#include <thread>
#include <utility>
#include <vector>

#include "absl/status/status.h"
#include "absl/status/statusor.h"

namespace pymecari {

void AnalyzeBatch(const Engine& engine, absl::Span<const absl::string_view> texts,
                  Engine::OutputKind kind, int num_threads,
                  const int32_t* cancel_flag, BatchResult* out) {
  const size_t n = texts.size();
  // The C ABI checks this before constructing the span. Keep the invariant
  // here as well for native callers so this function cannot silently create a
  // multi-gigabyte metadata allocation.
  if (n > kMaxBatchItems) return;
  std::vector<std::string> items(n);
  out->status.assign(n, 0);

  // Small grains keep the load balanced (text lengths vary a lot) while the
  // shared counter is touched only once per grain.
  constexpr size_t kGrain = 4;
  std::atomic<size_t> next{0};
  auto work = [&]() {
    while (true) {
      const size_t begin = next.fetch_add(kGrain, std::memory_order_relaxed);
      if (begin >= n) return;
      const size_t end = std::min(n, begin + kGrain);
      for (size_t i = begin; i < end; ++i) {
        bool cancelled = false;
        if (cancel_flag != nullptr) {
          // atomic_ref gives the caller-owned int32_t an atomic read without
          // pretending that its storage contains a std::atomic object.
          // The C API exposes a read-only pointer here, but the backing flag is
          // mutable caller-owned storage (mecari_cancel_flag_store writes it).
          // libc++ in Xcode 16.4 cannot instantiate atomic_ref<const int32_t>.
          const std::atomic_ref<int32_t> cancel(
              *const_cast<int32_t*>(cancel_flag));
          cancelled = cancel.load(std::memory_order_relaxed) != 0;
        }
        if (cancelled) {
          out->status[i] = static_cast<int32_t>(absl::StatusCode::kCancelled);
          items[i] = "Cancelled.";
          continue;
        }
        absl::StatusOr<std::string> r = engine.Analyze(texts[i], kind);
        if (r.ok()) {
          items[i] = *std::move(r);
        } else {
          out->status[i] = static_cast<int32_t>(r.status().code());
          items[i] = std::string(r.status().message());
        }
      }
    }
  };

  int threads = num_threads;
  if (threads <= 0) {
    threads = static_cast<int>(std::thread::hardware_concurrency());
    if (threads <= 0) threads = 1;
  }
  threads = std::min<int>(threads, kMaxBatchThreads);
  threads = static_cast<int>(
      std::min<size_t>(static_cast<size_t>(threads), std::max<size_t>(n, 1)));

  if (threads <= 1) {
    work();
  } else {
    std::vector<std::thread> pool;
    pool.reserve(threads - 1);
    for (int t = 1; t < threads; ++t) pool.emplace_back(work);
    work();  // the calling thread works too
    for (std::thread& th : pool) th.join();
  }

  size_t total = 0;
  for (const std::string& s : items) total += s.size();
  out->data.clear();
  out->data.reserve(total);
  out->offsets.resize(n + 1);
  for (size_t i = 0; i < n; ++i) {
    out->offsets[i] = out->data.size();
    out->data.append(items[i]);
    std::string().swap(items[i]);  // release as we go (peak memory)
  }
  out->offsets[n] = out->data.size();
}

}  // namespace pymecari
