# Copyright 2026 pymecari authors.
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

# Developer tools (not shipped in wheels). See docs/PERFORMANCE_PROFILE.md.

load("@rules_cc//cc:cc_binary.bzl", "cc_binary")

cc_binary(
    name = "mecari_profile",
    srcs = ["mecari_profile.cc"],
    deps = [
        "//pymecari_native:batch",
        "//pymecari_native:engine",
        "@abseil-cpp//absl/status:statusor",
        "@abseil-cpp//absl/strings",
        "@abseil-cpp//absl/strings:string_view",
    ],
)
