#!/bin/bash
# Install-and-inference checks of a built wheel in Linux containers (Docker).
#
#   scripts/platform_check/run_matrix.sh WHEEL_DIR MODEL_CACHE RESULT_DIR IMAGE,PYTHON,PLATFORM ...
#
# WHEEL_DIR    directory holding exactly the wheel(s) to test for one architecture
# MODEL_CACHE  a pymecari cache with the models already downloaded (mounted read-only;
#              the check runs with PYMECARI_OFFLINE=1)
# RESULT_DIR   one log per environment is written here; its last line is the JSON from smoke.py
# PYTHON       "sys:<python executable in the image>" or "uv:<version>" (needs `uv` on PATH,
#              in ~/.local/bin or in $UV; its binary is mounted into amd64 containers only)
# PLATFORM     linux/amd64 or linux/arm64 (arm64 on an x86_64 host needs QEMU binfmt)
#
# Example:
#   scripts/platform_check/run_matrix.sh dist/x86_64 ~/.cache/pymecari results \
#     rockylinux:8,uv:3.12,linux/amd64 debian:12,sys:python3,linux/amd64
set -u
here=$(cd "$(dirname "$0")" && pwd)
wheels=$(cd "$1" && pwd); cache=$(cd "$2" && pwd); results=$3; shift 3
mkdir -p "$results"; results=$(cd "$results" && pwd)
uvbin=${UV:-$(command -v uv 2>/dev/null || true)}
[ -z "$uvbin" ] && [ -x "$HOME/.local/bin/uv" ] && uvbin=$HOME/.local/bin/uv
uvdir=""
if [ -n "$uvbin" ]; then uvdir=$(mktemp -d); cp "$uvbin" "$uvdir/uv"; fi
for line in "$@"; do
  IFS=',' read -r img spec plat <<< "$line"
  arch=${plat#linux/}
  tag=$(echo "$img-$spec-$arch" | tr ':/' '__')
  prep="true"
  case "$img" in
    alpine*) prep="apk add -q python3 py3-pip >/dev/null" ;;
    rockylinux*|almalinux*) [ "${spec%%:*}" = sys ] && prep="dnf -q -y install ${spec#sys:} >/dev/null 2>&1" ;;
    ubuntu*|debian*) [ "${spec%%:*}" = sys ] && prep="apt-get -qq update >/dev/null && DEBIAN_FRONTEND=noninteractive apt-get -qq install -y python3-venv >/dev/null" ;;
  esac
  uvmount=()
  [ -n "$uvdir" ] && [ "$arch" = amd64 ] && uvmount=(-v "$uvdir:/uv:ro")
  if [ "${spec%%:*}" = uv ] && [ ${#uvmount[@]} -eq 0 ]; then
    echo "== $img $spec $plat"; echo "rc=skip: uv specs need uv (on PATH, ~/.local/bin or \$UV) and linux/amd64"; continue
  fi
  echo "== $img $spec $plat"
  docker pull -q --platform "$plat" "$img" >/dev/null 2>&1 || true
  timeout 3600 docker run --rm --platform "$plat" -v "$wheels:/w:ro" -v "$cache:/m:ro" \
    -v "$here:/s:ro" "${uvmount[@]}" "$img" sh -c "$prep && sh /s/in_container.sh '$spec'" \
    > "$results/$tag.log" 2>&1
  echo "rc=$? $(tail -1 "$results/$tag.log" | cut -c1-300)"
done
