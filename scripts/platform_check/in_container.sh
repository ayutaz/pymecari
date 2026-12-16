#!/bin/sh
# Runs inside a container (see run_matrix.sh): /w wheels (ro), /m model cache (ro),
# /s this directory, /uv the uv binary (optional).
# $1: "uv:<version>" or "sys:<python executable>"
set -e
spec="$1"
export PYMECARI_CACHE_DIR=/m PYMECARI_OFFLINE=1 UV_CACHE_DIR=/tmp/uvcache
case "$spec" in
  uv:*) v="${spec#uv:}"; /uv/uv python install -q "$v" >/dev/null 2>&1; /uv/uv venv -q -p "$v" /tmp/venv ;;
  sys:*) p="${spec#sys:}"; "$p" -m venv /tmp/venv ;;
esac
whl=$(ls /w/*.whl | head -1)
if [ -x /uv/uv ] && [ "${spec%%:*}" = uv ]; then
  /uv/uv pip install -q -p /tmp/venv/bin/python "$whl" || { echo '{"ok": false, "stage": "install"}'; exit 2; }
else
  /tmp/venv/bin/python -m pip install -q --no-index "$whl" || { echo '{"ok": false, "stage": "install"}'; exit 2; }
fi
cd /tmp && /tmp/venv/bin/python /s/smoke.py || { echo '{"ok": false, "stage": "inference"}'; exit 3; }
