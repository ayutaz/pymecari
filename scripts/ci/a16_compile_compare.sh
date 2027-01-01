#!/usr/bin/env bash
# Run one isolated A16 native compile experiment.
#
# This is intentionally a manual CI probe, not a release build. It builds the
# C++ profiler with one optimization recipe, runs a fixed training corpus, and
# measures an independent held-out corpus. PGO performs an instrumented build,
# profile collection, and a second optimized build in the same job.
#
# Usage:
#   scripts/ci/a16_compile_compare.sh o2|o3|thinlto|pgo
set -Eeuo pipefail

if (( $# < 1 )); then
  echo "usage: $0 {o2|o3|thinlto|pgo}" >&2
  exit 2
fi
variant="$1"
case "$variant" in
  o2|o3|thinlto|pgo) ;;
  *)
    echo "usage: $0 {o2|o3|thinlto|pgo}" >&2
    exit 2
    ;;
esac

repo="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
cd "$repo"
out="$repo/build/a16/$variant"
ws="$out/ws"
mkdir -p "$out"

echo "A16 variant=$variant"
echo "repo=$repo"
echo "out=$out"
uname -a
clang --version || true
command -v bazelisk || true

run_logged() {
  local name="$1"
  shift
  echo "::group::$name"
  echo "+ $*"
  set +e
  "$@" 2>&1 | tee "$out/$name.log"
  local rc="${PIPESTATUS[0]}"
  set -e
  echo "::endgroup::"
  if [[ "$rc" != 0 ]]; then
    echo "::error title=A16 $variant::$name failed with $rc; see $out/$name.log"
    return "$rc"
  fi
}

run_logged prepare python scripts/build_native.py --prepare-only --ws-dir "$ws"
run_logged fetch-models python scripts/ci/fetch_models.py --cache-dir "$out/model-cache" prons_pitch
model="$(python scripts/ci/fetch_models.py --cache-dir "$out/model-cache" --print-path prons_pitch)"
if [[ ! -s "$model" ]]; then
  echo "::error title=A16 $variant::model path is missing or empty: $model" >&2
  exit 1
fi

python - "$out/train.txt" "$out/holdout.txt" <<'PY'
import json
import pathlib
import sys

source = pathlib.Path("benchmarks/data/adaptation_train.jsonl")
holdout = pathlib.Path("benchmarks/data/adaptation_holdout_v2.tsv")

def write(path: pathlib.Path, source_path: pathlib.Path, limit: int) -> None:
    rows = []
    lines = source_path.read_text(encoding="utf-8").splitlines()
    if source_path.suffix == ".tsv":
        header = lines[0].split("\t")
        rows_in = [dict(zip(header, line.split("\t"), strict=False)) for line in lines[1:]]
    else:
        rows_in = []
        for raw in lines:
            try:
                rows_in.append(json.loads(raw))
            except json.JSONDecodeError:
                continue
    for row in rows_in:
        text = row.get("text")
        if isinstance(text, str) and text:
            rows.append(text)
        if len(rows) >= limit:
            break
    if len(rows) < limit:
        raise SystemExit(f"{source_path}: expected {limit} text rows, got {len(rows)}")
    path.write_text("\n".join(rows) + "\n", encoding="utf-8")

write(pathlib.Path(sys.argv[1]), source, 64)
write(pathlib.Path(sys.argv[2]), holdout, 16)
PY

target="//pymecari_native/tools:mecari_profile"
common_flags=(--config=opt --jobs=4 --local_resources=cpu=4)
case "$variant" in
  o2)
    build_flags=("${common_flags[@]}")
    ;;
  o3)
    build_flags=("${common_flags[@]}" --copt=-O3)
    ;;
  thinlto)
    build_flags=("${common_flags[@]}" --copt=-flto=thin --linkopt=-flto=thin --linkopt=-fuse-ld=lld)
    ;;
  pgo)
    build_flags=("${common_flags[@]}" --copt=-fprofile-instr-generate --linkopt=-fprofile-instr-generate --linkopt=-fuse-ld=lld)
    ;;
esac

build_profile() {
  (cd "$ws" && run_logged "build-$1" bazelisk build "${build_flags[@]}" "$target")
}

profile_bin="$ws/bazel-bin/pymecari_native/tools/mecari_profile"
if [[ "$variant" == pgo ]]; then
  build_profile instrument
  if [[ ! -x "$profile_bin" ]]; then
    echo "::error title=A16 pgo::missing $profile_bin" >&2
    exit 1
  fi
  export LLVM_PROFILE_FILE="$out/profile-%p.profraw"
  run_logged collect-profile "$profile_bin" \
    "--model=$model" "--input=$out/train.txt" \
    --repeat=2 --warmup=1 --threads=1 --create-runs=1 --kind=compact --no-stages
  shopt -s nullglob
  raw_profiles=("$out"/*.profraw)
  shopt -u nullglob
  if (( ${#raw_profiles[@]} == 0 )); then
    echo "::error title=A16 pgo::no LLVM profile was produced" >&2
    exit 1
  fi
  profdata="$(command -v llvm-profdata || true)"
  if [[ -z "$profdata" ]]; then
    profdata="$(command -v llvm-profdata-18 || true)"
  fi
  if [[ -z "$profdata" ]]; then
    echo "::error title=A16 pgo::llvm-profdata is unavailable" >&2
    exit 1
  fi
  run_logged merge-profile "$profdata" merge -output="$out/pgo.profdata" "${raw_profiles[@]}"
  build_flags=("${common_flags[@]}" \
    "--copt=-fprofile-instr-use=$out/pgo.profdata" \
    "--linkopt=-fprofile-instr-use=$out/pgo.profdata" \
    --linkopt=-fuse-ld=lld)
  build_profile use
else
  build_profile optimized
fi

if [[ ! -x "$profile_bin" ]]; then
  echo "::error title=A16 $variant::missing $profile_bin" >&2
  exit 1
fi

run_logged benchmark-train "$profile_bin" \
  "--model=$model" "--input=$out/train.txt" \
  --repeat=3 --warmup=1 --threads=1 --create-runs=1 --kind=compact --no-stages \
  "--dump=$out/train.jsonl"
run_logged benchmark-holdout "$profile_bin" \
  "--model=$model" "--input=$out/holdout.txt" \
  --repeat=3 --warmup=1 --threads=1 --create-runs=1 --kind=compact --no-stages \
  "--dump=$out/holdout.jsonl"

sha256sum "$out/train.jsonl" "$out/holdout.jsonl" | tee "$out/output-sha256.txt"
stat -c '%n %s bytes' "$profile_bin" | tee "$out/binary-size.txt"
{
  echo "variant=$variant"
  echo "model=$model"
  echo "train_corpus=$out/train.txt"
  echo "holdout_corpus=$out/holdout.txt"
  echo "binary=$profile_bin"
  echo "flags=${build_flags[*]}"
} | tee "$out/metadata.txt"
