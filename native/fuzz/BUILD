# Copyright 2026 pymecari authors.
# Licensed under the Apache License, Version 2.0 (the "License");

load("@rules_cc//cc:cc_binary.bzl", "cc_binary")

cc_binary(
    name = "mecari_capi_fuzz",
    srcs = ["mecari_capi_fuzz.cc"],
    copts = ["-fno-omit-frame-pointer"],
    linkopts = [
        "-fsanitize=fuzzer,address,undefined",
    ],
    deps = [
        "//pymecari_native:capi_header",
        "//pymecari_native:capi_impl",
    ],
)
