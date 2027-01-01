#!/bin/bash
#SBATCH --ntasks=1
#SBATCH --cpus-per-task=4
set -euo pipefail
: "${SLURM_ARRAY_TASK_ID:?submit with --array}"
: "${SLURM_CPUS_PER_TASK:?missing CPU budget}"
: "${IMAGE:?set IMAGE to an absolute SIF path}"
: "${CACHE:?set CACHE to a verified cache root}"
: "${DATA:?set DATA to the shared input and output directory}"
: "${SLURM_TMPDIR:?use a node-local scratch directory}"
shard="$SLURM_ARRAY_TASK_ID"
[[ "$shard" =~ ^[0-9]+$ ]]
local_cache="$(mktemp -d "$SLURM_TMPDIR/pymecari.XXXXXXXX")"
cp -R "$CACHE/models" "$local_cache/"
apptainer exec --cleanenv --bind "$local_cache:/cache,$DATA:/work" --pwd /work "$IMAGE" \
  python -m pymecari preprocess "part-$shard.jsonl" -o "result-$shard.jsonl" \
  --threads "$SLURM_CPUS_PER_TASK" --offline --resume
