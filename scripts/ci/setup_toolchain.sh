#!/usr/bin/env bash
# Prepare the C++ toolchain for scripts/build_native.py on a CI runner.
#
# Called by .github/actions/build-native, which maps its inputs to these variables.
# Results are exported through $GITHUB_ENV / $GITHUB_PATH for the later steps.
#
#   TOOLCHAIN     flavour (see below); default "auto"
#   LLVM_VERSION  LLVM major version for apt-llvm / homebrew-llvm (e.g. 22); empty = default
#   LLVM_URL      llvm-release: URL of an LLVM binary tarball (.tar.xz / .tar.gz)
#   LLVM_SHA256   llvm-release: SHA256 of that tarball (required)
#   CC_OVERRIDE   if set, exported as CC last (wins over the flavour)
#   CXX_OVERRIDE  if set, exported as CXX last
#   EXTRA_ENV     extra KEY=VALUE lines appended to $GITHUB_ENV last
#
# Flavours
#   auto            Linux container: dnf-clang; Linux host: system; macOS: xcode;
#                   Windows: vs-llvm
#   none            do nothing (the job prepared the toolchain itself)
#   system          the clang found on PATH, exported as an absolute CC
#   dnf-clang       manylinux (AlmaLinux): dnf clang/lld/llvm, CC=/usr/bin/clang (absolute,
#                   no wrapper); clang picks the newest gcc-toolset libstdc++ by itself
#   llvm-release    download LLVM_URL, verify LLVM_SHA256, unpack to /opt/llvm, use it
#                   (sets PYMECARI_LLVM_PREFIX, CC, CXX, PATH)
#   apt-llvm        Ubuntu host: clang/lld/libc++ LLVM_VERSION from apt.llvm.org (key pinned
#                   by fingerprint), sets PYMECARI_LLVM_PREFIX=/usr/lib/llvm-<ver>
#   homebrew-llvm   macOS: brew install llvm (or llvm@LLVM_VERSION), sets
#                   PYMECARI_LLVM_PREFIX, CC, CXX
#   xcode           macOS: Bazel's default Apple toolchain (Xcode clang); CC/CXX are not
#                   set. Verified by the native owner with patches 0001-0003 (Xcode clang 17).
#   vs-llvm         Windows: clang-cl bundled with Visual Studio (BAZEL_LLVM), BAZEL_SH
#   llvm            Windows: C:\Program Files\LLVM (BAZEL_LLVM), BAZEL_SH
#   script:<path>   run <path> (repository-relative bash script) instead
#
# Linux recipe (manylinux_2_28 + dnf-clang) follows probe/platforms run 49446110087. With
# patches/0001-0002 (GLOOP_PORTABLE_BUILD) gloop no longer requires clang/libc++ 22 or
# glibc 2.39; switch through the PYMECARI_LINUX_* repository variables if needed.
set -euo pipefail

flavour="${TOOLCHAIN:-auto}"
env_out="${GITHUB_ENV:-/dev/null}"
path_out="${GITHUB_PATH:-/dev/null}"
os="${RUNNER_OS:-$(uname -s)}"
in_manylinux=0
[[ -n "${AUDITWHEEL_PLAT:-}" ]] && in_manylinux=1

setenv() { printf '%s=%s\n' "$1" "$2" >>"${env_out}"; }
sudo_if_needed() { if [[ "$(id -u)" == 0 ]]; then "$@"; else sudo "$@"; fi; }

if [[ "${flavour}" == "auto" ]]; then
  case "${os}" in
    Linux) if ((in_manylinux)); then flavour=dnf-clang; else flavour=system; fi ;;
    macOS) flavour=xcode ;;
    Windows) flavour=vs-llvm ;;
  esac
fi
echo "toolchain flavour: ${flavour} (runner: ${os}${AUDITWHEEL_PLAT:+, ${AUDITWHEEL_PLAT}})"

if ((in_manylinux)); then
  # The workspace belongs to another uid inside the container; build_native.py runs
  # `git archive` in the submodule and setuptools-scm runs git.
  git config --global --add safe.directory '*'
fi

case "${flavour}" in
  none) ;;

  system)
    # Absolute path for the same reason as dnf-clang (Bazel's action PATH differs).
    cc="$(command -v clang)"
    setenv CC "${cc}"
    "${cc}" --version
    ;;

  dnf-clang)
    # Recipe verified by platform-probe (probe/platforms run 49446110087, manylinux_2_28
    # x86_64 + aarch64): AlmaLinux clang (22.x) auto-selects the newest gcc-toolset's
    # libstdc++, so no wrapper is needed. CC must be an ABSOLUTE path: Bazel runs actions
    # with /bin first on PATH, and a PATH-resolved clang reports its resource dir as
    # /lib/clang/N (EL8: /lib -> /usr/lib), which fails Bazel's absolute-include check
    # against the /usr/lib/clang/N recorded by cc_configure.
    # A mirror may rotate its repodata between metadata lookup and install.
    # Refresh once, preserving repository and package verification on both tries.
    if ! dnf install -y -q clang lld llvm; then
      echo "::warning title=setup_toolchain::retrying dnf with fresh repository metadata"
      dnf --refresh install -y -q clang lld llvm
    fi
    setenv CC /usr/bin/clang
    /usr/bin/clang --version
    echo "resource dir: $(/usr/bin/clang -print-resource-dir)"
    gcc_sel="$(/usr/bin/clang -v -x c++ -E /dev/null -o /dev/null 2>&1 | sed -n 's/^Selected GCC installation: //p')"
    echo "selected GCC installation: ${gcc_sel}"
    if [[ "${gcc_sel}" != /opt/rh/gcc-toolset-* ]]; then
      echo "::warning title=setup_toolchain::clang did not select a gcc-toolset libstdc++ (${gcc_sel:-none}); C++20 headers may be missing"
    fi
    ;;

  llvm-release)
    if [[ -z "${LLVM_URL:-}" || -z "${LLVM_SHA256:-}" ]]; then
      echo "::error title=setup_toolchain::llvm-release needs llvm-url and llvm-sha256"
      exit 1
    fi
    tmp="${RUNNER_TEMP:-/tmp}/llvm-download"
    mkdir -p "${tmp}"
    archive="${tmp}/$(basename "${LLVM_URL%%\?*}")"
    curl -fsSL --retry 3 -o "${archive}" "${LLVM_URL}"
    echo "${LLVM_SHA256}  ${archive}" | sha256sum -c -
    prefix=/opt/llvm
    sudo_if_needed mkdir -p "${prefix}"
    sudo_if_needed tar -xf "${archive}" -C "${prefix}" --strip-components=1
    echo "${prefix}/bin" >>"${path_out}"
    setenv PYMECARI_LLVM_PREFIX "${prefix}"
    setenv CC "${prefix}/bin/clang"
    setenv CXX "${prefix}/bin/clang++"
    "${prefix}/bin/clang" --version
    ;;

  apt-llvm)
    ver="${LLVM_VERSION:?apt-llvm needs llvm-version}"
    # shellcheck disable=SC1091
    codename="$(. /etc/os-release && echo "${VERSION_CODENAME}")"
    key="${RUNNER_TEMP:-/tmp}/llvm-snapshot.gpg"
    curl -fsSL https://apt.llvm.org/llvm-snapshot.gpg.key | gpg --dearmor >"${key}"
    fpr="$(gpg --show-keys --with-colons "${key}" | awk -F: '/^fpr/ {print $10; exit}')"
    if [[ "${fpr}" != "6084F3CF814B57C1CF12EFD515CF4D18AF4F7421" ]]; then
      echo "::error title=setup_toolchain::unexpected apt.llvm.org key fingerprint ${fpr}"
      exit 1
    fi
    sudo_if_needed install -m 0644 "${key}" /usr/share/keyrings/llvm-snapshot.gpg
    echo "deb [signed-by=/usr/share/keyrings/llvm-snapshot.gpg] https://apt.llvm.org/${codename}/ llvm-toolchain-${codename}-${ver} main" |
      sudo_if_needed tee /etc/apt/sources.list.d/llvm.list >/dev/null
    sudo_if_needed apt-get update -qq
    sudo_if_needed apt-get install -y -qq --no-install-recommends \
      "clang-${ver}" "lld-${ver}" "llvm-${ver}" "libc++-${ver}-dev" "libc++abi-${ver}-dev"
    prefix="/usr/lib/llvm-${ver}"
    setenv PYMECARI_LLVM_PREFIX "${prefix}"
    setenv CC "${prefix}/bin/clang"
    setenv CXX "${prefix}/bin/clang++"
    "${prefix}/bin/clang" --version
    ;;

  homebrew-llvm)
    formula="llvm${LLVM_VERSION:+@${LLVM_VERSION}}"
    if ! brew list --versions "${formula}" >/dev/null 2>&1; then
      brew install --quiet "${formula}"
    fi
    prefix="$(brew --prefix "${formula}")"
    setenv PYMECARI_LLVM_PREFIX "${prefix}"
    setenv CC "${prefix}/bin/clang"
    setenv CXX "${prefix}/bin/clang++"
    "${prefix}/bin/clang" --version
    ;;

  xcode)
    xcode-select -p
    clang --version
    ;;

  vs-llvm | llvm)
    printf '%s\n' 'BAZEL_SH=C:\Program Files\Git\bin\bash.exe' >>"${env_out}"
    if [[ "${flavour}" == "vs-llvm" ]]; then
      vswhere="/c/Program Files (x86)/Microsoft Visual Studio/Installer/vswhere.exe"
      inst="$("${vswhere}" -latest -products '*' -property installationPath | tr -d '\r')"
      case "${RUNNER_ARCH:-X64}" in
        ARM64) d=ARM64 ;;
        *) d=x64 ;;
      esac
      # Same as probe/platforms probe.yml: Windows-style path for BAZEL_LLVM.
      llvm="$(cygpath -w "${inst}/VC/Tools/Llvm/${d}")"
    else
      llvm='C:\Program Files\LLVM'
    fi
    if [[ ! -x "$(cygpath -u "${llvm}")/bin/clang-cl.exe" ]]; then
      echo "::error title=setup_toolchain::clang-cl not found under ${llvm}"
      exit 1
    fi
    printf 'BAZEL_LLVM=%s\n' "${llvm}" >>"${env_out}"
    "$(cygpath -u "${llvm}")/bin/clang-cl.exe" --version
    ;;

  script:*)
    script="${flavour#script:}"
    echo "running custom toolchain script ${script}"
    bash "${script}"
    ;;

  *)
    echo "::error title=setup_toolchain::unknown toolchain flavour '${flavour}'"
    exit 1
    ;;
esac

[[ -n "${CC_OVERRIDE:-}" ]] && setenv CC "${CC_OVERRIDE}"
[[ -n "${CXX_OVERRIDE:-}" ]] && setenv CXX "${CXX_OVERRIDE}"
if [[ -n "${EXTRA_ENV:-}" ]]; then
  while IFS= read -r line; do
    [[ -z "${line}" || "${line}" == \#* ]] && continue
    if [[ "${line}" != *=* ]]; then
      echo "::error title=setup_toolchain::extra-env line is not KEY=VALUE: ${line}"
      exit 1
    fi
    printf '%s\n' "${line}" >>"${env_out}"
  done <<<"${EXTRA_ENV}"
fi
exit 0
