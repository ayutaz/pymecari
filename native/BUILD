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

# This package is copied to `build/ws/pymecari_native/` by
# scripts/build_native.py, i.e. it is built as a package inside the upstream
# Mecari Bazel module (so the upstream MODULE.bazel overrides apply).

load("@rules_cc//cc:cc_binary.bzl", "cc_binary")
load("@rules_cc//cc:cc_library.bzl", "cc_library")
load("//mecari/bazel:icu_data.bzl", "build_icu_wasm_data")

package(default_visibility = ["//visibility:public"])

licenses(["notice"])

exports_files([
    "mecari_capi.def",
    "mecari_capi.lds",
    "exported_symbols_macos.txt",
])

config_setting(
    name = "static_cxx",
    define_values = {"pymecari_static_cxx": "1"},
)

PYMECARI_COPTS = select({
    "@rules_cc//cc/compiler:msvc-cl": [],
    "@rules_cc//cc/compiler:clang-cl": [],
    "//conditions:default": ["-fvisibility=hidden"],
})

# Minimal XZ-compressed slice of the ICU common data (the same items as the
# upstream web demo), embedded into the library and registered with
# udata_setCommonData() so that neither the file system nor the OS ICU is used.
build_icu_wasm_data(
    name = "pymecari_icu_data",
    out = "pymecari_icu_data.h",
    icu_deps = ["@icu//icu4c/source/common:platform"],
)

cc_library(
    name = "capi_header",
    hdrs = ["include/pymecari/mecari_capi.h"],
    strip_include_prefix = "include",
)

cc_library(
    name = "engine",
    srcs = [
        "src/engine.cc",
        ":pymecari_icu_data.h",
    ],
    hdrs = ["src/engine.h"],
    copts = PYMECARI_COPTS,
    local_defines = ["PYMECARI_EMBED_ICU_DATA=1"],
    deps = [
        "//mecari:analyzer_diagnostics",
        "//mecari:corpus_cc_proto",
        "//mecari:corpus_to_ltsv",
        "//mecari:detokenizer",
        "//mecari:input_normalization",
        "//mecari:pymecari_ltsv_reader",
        "//mecari:japanese_analyzer_linear",
        "//mecari:japanese_analyzer_linear_pron_only",
        "//mecari:japanese_analyzer_linear_pron_only_resources",
        "//mecari:japanese_analyzer_linear_resources",
        "//mecari:japanese_feature_extractor_cc_fbs",
        "//mecari:japanese_lattice_mecari",
        "//mecari:japanese_lattice_mecari_pron_only",
        "//mecari:japanese_lattice_populator_cc_fbs",
        "//mecari:japanese_mcorpus_format",
        "//mecari:japanese_model_linear_cc_fbs",
        "//mecari:japanese_model_linear_pron_only_cc_fbs",
        "//mecari:japanese_moras",
        "//mecari:japanese_node_mecari",
        "//mecari:japanese_node_mecari_pron_only",
        "//mecari:japanese_nodes_to_sentence",
        "//mecari:japanese_util",
        "//mecari:pron_type",
        "//mecari:special_prons",
        "//mecari:util",
        "//mecari/pitch_accent:japanese_accent_feature_extractor_cc_fbs",
        "//mecari/foreign_script/foreign_to_kana",
        "//mecari/pitch_accent:japanese_accent_label",
        "//mecari/pron_converter:pron_aligner",
        "//mecari/pron_converter:pron_aligner_data",
        "//mecari/pron_converter:pron_converter",
        "@abseil-cpp//absl/base",
        "@abseil-cpp//absl/base:log_severity",
        "@abseil-cpp//absl/functional:overload",
        "@abseil-cpp//absl/log:globals",
        "@abseil-cpp//absl/status",
        "@abseil-cpp//absl/status:status_macros",
        "@abseil-cpp//absl/status:statusor",
        "@abseil-cpp//absl/strings",
        "@abseil-cpp//absl/strings:string_view",
        "@abseil-cpp//absl/types:span",
        "@flatbuffers//:runtime_cc",
        "@icu//icu4c/source/common:platform",
        "@subako_nlp//subako_nlp/unicode:utf8_decode",
        "@subako_nlp//subako_nlp/structured_perceptron:feature_indexer",
        "@xz//:lzma",
    ],
)

cc_library(
    name = "batch",
    srcs = ["src/batch.cc"],
    hdrs = ["src/batch.h"],
    copts = PYMECARI_COPTS,
    deps = [
        ":engine",
        "@abseil-cpp//absl/status",
        "@abseil-cpp//absl/status:statusor",
        "@abseil-cpp//absl/strings:string_view",
        "@abseil-cpp//absl/types:span",
    ],
)

cc_library(
    name = "tenji",
    srcs = ["src/tenji.cc"],
    hdrs = ["src/tenji.h"],
    copts = PYMECARI_COPTS,
    deps = [
        ":engine",
        "@tenji//tenji:japanese_to_tenji_converter",
        "@tenji//tenji:kana_to_tenji",
        "@tenji//tenji:tenji_to_kana",
        "@tenji//tenji/whitespace:tenji_whitespace_model_data_cc_fbs",
        "@abseil-cpp//absl/base:core_headers",
        "@abseil-cpp//absl/base",
        "@subako_nlp//subako_nlp/maxent:maxent_classifier",
        "//mecari:japanese_feature_extractor_cc_fbs",
        "//mecari:japanese_lattice_populator_cc_fbs",
        "//mecari:japanese_model_linear_pron_only_cc_fbs",
        "//mecari/pron_converter:pron_aligner_data",
        "//mecari/pron_converter:pron_aligner_data_cc_fbs",
        "@abseil-cpp//absl/status",
        "@abseil-cpp//absl/status:status_macros",
        "@abseil-cpp//absl/status:statusor",
        "@abseil-cpp//absl/strings",
        "@abseil-cpp//absl/strings:string_view",
        "@abseil-cpp//absl/types:span",
        "@flatbuffers//:runtime_cc",
        "@subako_nlp//subako_nlp/maxent:maxent_classifier_data_cc_fbs",
        "@icu//icu4c/source/common:platform",
    ],
)

cc_library(
    name = "capi_impl",
    srcs = [
        "src/build_info.h",
        "src/mecari_capi.cc",
    ],
    copts = PYMECARI_COPTS,
    local_defines = ["MECARI_CAPI_BUILD"],
    deps = [
        ":batch",
        ":capi_header",
        ":engine",
        ":foreign",
        ":tenji",
        "//mecari:japanese_moras",
        "//mecari:special_prons",
        "@abseil-cpp//absl/status",
        "@abseil-cpp//absl/status:statusor",
        "@abseil-cpp//absl/strings",
        "@abseil-cpp//absl/strings:string_view",
    ],
    alwayslink = True,
)

cc_library(
    name = "foreign",
    srcs = ["src/foreign.cc"],
    hdrs = ["src/foreign.h"],
    copts = PYMECARI_COPTS,
    deps = [
        "//mecari/foreign_script/foreign_to_kana:foreign_to_kana",
        "//mecari/foreign_script/foreign_to_kana:foreign_to_kana_model_data_cc_fbs_lite",
        ":engine",
        "@abseil-cpp//absl/status",
        "@abseil-cpp//absl/status:status_macros",
        "@abseil-cpp//absl/status:statusor",
        "@abseil-cpp//absl/strings:string_view",
        "@flatbuffers//:runtime_cc",
    ],
)

# Only the wheel audit requests a map. Use a fresh link action key because
# the linker side file is local and not restored by Bazel's disk cache.
config_setting(
    name = "audit_link",
    define_values = {"pymecari_audit": "1"},
)

LINK_MAP = "$(BINDIR)/pymecari_native/link-$(pymecari_map).map"

cc_binary(
    name = "libmecari_capi.so",
    additional_linker_inputs = [":mecari_capi.lds"],
    linkopts = [
        "-Wl,--version-script=$(location :mecari_capi.lds)",
        "-Wl,--gc-sections",
        "-Wl,-z,noexecstack",
        # The linker synthesizes __start_/__stop_<section> symbols (protobuf's
        # pb_defaults) with default visibility, outside the version script's
        # control. Hide them so the export table is exactly the C ABI.
        "-Wl,-z,start-stop-visibility=hidden",
    ] + select({
        ":audit_link": ["-Wl,-Map," + LINK_MAP],
        "//conditions:default": [],
    }) + select({
        # Static C++ runtime (--config=pymecari_static_cxx, Linux wheels).
        # Bazel links with the C driver (CC=clang), which never adds -lstdc++
        # itself, so `-static-libstdc++` would be ignored ("argument unused
        # during compilation"). libstdc++ comes from the autoconfigured
        # toolchain's link_libs instead (BAZEL_LINKLIBS, default -lstdc++:-lm),
        # emitted after these linkopts as
        # `-Wl,--push-state,-as-needed -lstdc++ -Wl,--pop-state`. So:
        #   * name libstdc++.a explicitly: it defines every C++ runtime symbol
        #     first, and the later as-needed -lstdc++ adds no NEEDED entry;
        #   * -static-libgcc makes the driver link libgcc.a/libgcc_eh.a instead
        #     of libgcc_s.so (the unwinder libstdc++.a needs);
        #   * --exclude-libs hides every symbol of the runtime archives. The
        #     version script already keeps only mecari_* global; this also
        #     covers symbols the linker adds outside it. Not `ALL`: it would
        #     hide mecari_* too whenever :capi_impl is linked as an archive.
        # The copy of libstdc++ inside the library then cannot clash with
        # another libstdc++ in the process (ctypes loads it into arbitrary
        # Python processes). Needs libstdc++.a for the GCC installation clang
        # selects (manylinux_2_28: gcc-toolset-N-libstdc++-devel, preinstalled).
        ":static_cxx": [
            "-static-libgcc",
            "-l:libstdc++.a",
            "-Wl,--exclude-libs,libstdc++.a:libgcc.a:libgcc_eh.a",
        ],
        "//conditions:default": [],
    }),
    linkshared = True,
    target_compatible_with = ["@platforms//os:linux"],
    deps = [":capi_impl"],
)

cc_binary(
    name = "libmecari_capi.dylib",
    additional_linker_inputs = [":exported_symbols_macos.txt"],
    linkopts = [
        "-Wl,-exported_symbols_list,$(location :exported_symbols_macos.txt)",
        "-Wl,-dead_strip",
        "-Wl,-install_name,@rpath/libmecari_capi.dylib",
    ] + select({
        ":audit_link": ["-Wl,-map," + LINK_MAP],
        "//conditions:default": [],
    }),
    linkshared = True,
    target_compatible_with = ["@platforms//os:macos"],
    deps = [":capi_impl"],
)

# Windows: mecari_capi.cc is compiled with MECARI_CAPI_BUILD, so the C ABI is
# __declspec(dllexport); the .def file pins the export table to exactly those
# functions, and windows_export_all_symbols is disabled. Dependencies are built
# as static libraries (ICU: U_STATIC_IMPLEMENTATION, xz: LZMA_API_STATIC, no
# PROTOBUF_USE_DLLS / ABSL_BUILD_DLL), so they add no dllexport of their own.
# The MSVC runtime is linked statically via build:windows in pymecari.bazelrc.
cc_binary(
    name = "mecari_capi.dll",
    features = ["-windows_export_all_symbols"],
    linkopts = select({
        ":audit_link": ["/MAP:" + LINK_MAP],
        "//conditions:default": [],
    }),
    linkshared = True,
    win_def_file = ":mecari_capi.def",
    target_compatible_with = ["@platforms//os:windows"],
    deps = [":capi_impl"],
)

alias(
    name = "mecari_capi",
    actual = select({
        "@platforms//os:linux": ":libmecari_capi.so",
        "@platforms//os:macos": ":libmecari_capi.dylib",
        "@platforms//os:windows": ":mecari_capi.dll",
    }),
)
