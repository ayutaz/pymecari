#!/usr/bin/env bash
# Prepare the C++ toolchain for scripts/build_native.py on a CI runner.
#
# Called by .github/actions/build-native. Exports variables through $GITHUB_ENV so
# that later steps (Bazel) see them.
#
#   $1 = toolchain flavour: auto (default) | none
#
# TODO(platform-probe): the recipes below follow branch probe/platforms
# (.github/workflows/probe.yml, commit 0d07e99) whose runs had not finished when this
# was written. Update this file (only) when the probe settles:
#   * Linux   : manylinux_2_28 + AlmaLinux clang driven against gcc-toolset's libstdc++
#               (wrapper with --gcc-toolchain), static libstdc++ via
#               build_native.py --extra-config pymecari_static_cxx
#   * macOS   : build_native.py needs clang >= 22 (gloop); Apple clang is older, so
#               Homebrew LLVM is installed and passed as PYMECARI_LLVM_PREFIX
#   * Windows : clang-cl from the LLVM bundled with Visual Studio (BAZEL_LLVM),
#               BAZEL_SH = Git bash
set -euo pipefail

flavour="${1:-auto}"
if [[ "${flavour}" == "none" ]]; then
  echo "toolchain setup skipped (flavour=none)"
  exit 0
fi

env_out="${GITHUB_ENV:-/dev/null}"

case "${RUNNER_OS:-$(uname -s)}" in
  Linux)
    if [[ -n "${AUDITWHEEL_PLAT:-}" ]]; then
      echo "manylinux container detected: ${AUDITWHEEL_PLAT}"
      # The workspace belongs to another uid inside the container; build_native.py
      # runs `git archive` in the submodule and setuptools-scm runs git.
      git config --global --add safe.directory '*'
      dnf install -y -q clang lld llvm
      gts=""
      for d in /opt/rh/gcc-toolset-*/root/usr; do
        [[ -d "${d}" ]] && gts="$(printf '%s\n' "${gts}" "${d}" | sort -V | tail -1)"
      done
      if [[ -z "${gts}" ]]; then
        echo "::error title=setup_toolchain::no gcc-toolset found under /opt/rh"
        exit 1
      fi
      # Clang from AlmaLinux 8 would otherwise pick GCC 8's libstdc++ (no C++20).
      cat >/usr/local/bin/clang-gts <<EOS
#!/bin/sh
exec clang --gcc-toolchain=${gts} "\$@"
EOS
      chmod +x /usr/local/bin/clang-gts
      echo "CC=/usr/local/bin/clang-gts" >>"${env_out}"
      /usr/local/bin/clang-gts --version
    else
      # GitHub-hosted Ubuntu image (not used for wheels).
      echo "CC=clang" >>"${env_out}"
      clang --version || true
    fi
    ;;
  macOS)
    xcode-select -p || true
    clang --version || true
    prefix="$(brew --prefix)/opt/llvm"
    if [[ ! -x "${prefix}/bin/clang" ]]; then
      brew install --quiet llvm
    fi
    prefix="$(brew --prefix llvm)"
    echo "PYMECARI_LLVM_PREFIX=${prefix}" >>"${env_out}"
    "${prefix}/bin/clang" --version
    ;;
  Windows)
    printf '%s\n' 'BAZEL_SH=C:\Program Files\Git\bin\bash.exe' >>"${env_out}"
    vswhere="/c/Program Files (x86)/Microsoft Visual Studio/Installer/vswhere.exe"
    inst="$("${vswhere}" -latest -products '*' -property installationPath | tr -d '\r')"
    case "${RUNNER_ARCH:-X64}" in
      ARM64) d=ARM64 ;;
      *) d=x64 ;;
    esac
    llvm="${inst}\\VC\\Tools\\Llvm\\${d}"
    if [[ -x "$(cygpath -u "${llvm}")/bin/clang-cl.exe" ]]; then
      echo "BAZEL_LLVM=${llvm}" >>"${env_out}"
      "$(cygpath -u "${llvm}")/bin/clang-cl.exe" --version
    elif [[ -x "/c/Program Files/LLVM/bin/clang-cl.exe" ]]; then
      echo "::warning title=setup_toolchain::Visual Studio LLVM not found; using C:\\Program Files\\LLVM"
      printf '%s\n' 'BAZEL_LLVM=C:\Program Files\LLVM' >>"${env_out}"
    else
      echo "::error title=setup_toolchain::clang-cl not found"
      exit 1
    fi
    ;;
  *)
    echo "unsupported runner OS: ${RUNNER_OS:-unknown}" >&2
    exit 1
    ;;
esac
