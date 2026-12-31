#!/usr/bin/env bash
# One group uses the setup-python interpreters exported by the composite action.
set -eo pipefail
(( $# > 0 )) || exit 1
failed=()
for v in "$@"; do
  var="PY${v/./}"
  var="${var/t/T}"  # 3.13t -> PY313T (bash 3.2 on macOS has no ${x^^})
  py="${!var}"
  [[ -n "$py" ]] || { echo "::error::No interpreter for $v"; exit 1; }
  if [[ "$v" == "3.11" ]]; then
    cache="$(mktemp -d "$RUNNER_TEMP/model-cache-empty-$v.XXXXXXXX")"
  else
    cache=".model-cache"
  fi
  actual="$("$py" -c 'import sys, sysconfig; print("%d.%d" % sys.version_info[:2] + ("t" if sysconfig.get_config_var("Py_GIL_DISABLED") else ""))')"
  if [[ "$actual" != "$v" ]]; then
    echo "::error::Expected Python $v, got $actual"
    failed+=("$v")
    continue
  fi
  echo "::group::Python $v ($py, model cache: $cache)"
  if "$py" _tests/scripts/ci/install_test.py \
      --wheel-dir "$WHEEL_DIR" \
      --tests-root _tests \
      --cache-dir "$cache" \
      --work-dir "$RUNNER_TEMP/install-test-$v"; then
    result="OK"
  else
    result="FAILED"
    failed+=("$v")
  fi
  echo "::endgroup::"
  if [[ "$result" == "FAILED" ]]; then
    echo "::error title=install test (${WHEEL}, Python $v)::install_test.py failed; expand the 'Python $v' group above"
  fi
  echo "Python $v: $result"
  echo "| $v | \`$("$py" -c 'import sys; print(sys.version.split()[0])' 2>/dev/null || echo '?')\` | $result |" >> "$GITHUB_STEP_SUMMARY"
done
if (( ${#failed[@]} )); then
  echo "::error title=install test (${WHEEL})::failed on Python ${failed[*]}"
  exit 1
fi
