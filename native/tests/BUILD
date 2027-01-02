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

# Native tests. Model-dependent tests read the official models from
# $MECARI_TEST_MODEL_DIR (e.g. `--test_env=MECARI_TEST_MODEL_DIR=/abs/path`)
# and are skipped when it is not set.

load("@rules_cc//cc:cc_test.bzl", "cc_test")

cc_test(
    name = "tenji_test",
    size = "large",
    srcs = ["tenji_test.cc"],
    linkstatic = True,
    deps = [
        "//pymecari_native:tenji",
        "@googletest//:gtest_main",
    ],
)

cc_test(
    name = "capi_test",
    size = "large",
    srcs = ["capi_test.cc"],
    # cc_test links each cc_library as its own shared object by default, which
    # fails on macOS (dylibs may not have undefined symbols).
    linkstatic = True,
    deps = [
        "//pymecari_native:capi_header",
        "//pymecari_native:capi_impl",
        "//pymecari_native:engine",
        "@abseil-cpp//absl/types:span",
        "@googletest//:gtest_main",
        "@subako_nlp//subako_nlp/structured_perceptron:feature_indexer",
        "@xz//:lzma",
    ],
)
