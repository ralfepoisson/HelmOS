#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
RUNNER="${ROOT_DIR}/scripts/test-frontend.sh"

[[ -x "${RUNNER}" ]] || {
  printf 'missing executable frontend runner: %s\n' "${RUNNER}" >&2
  exit 1
}

grep -Eq 'mktemp -d' "${RUNNER}"
grep -Eq 'rsync' "${RUNNER}"
grep -Eq 'npm ci' "${RUNNER}"
grep -Eq 'run-frontend-command[.]mjs.*--mode=test.*npm test -- --watch=false' "${RUNNER}"
grep -Eq 'run-frontend-command[.]mjs.*--mode=build.*npm run build -- --configuration production' "${RUNNER}"
grep -Eq 'npm exec -- playwright install chromium' "${RUNNER}"
grep -Eq 'npm run ui:test' "${RUNNER}"
grep -Eq "exclude.*[.]env" "${RUNNER}"

if grep -Eq '^[[:space:]]*(cp|rsync)[[:space:]].*node_modules' "${RUNNER}"; then
  printf 'frontend runner must install clean dependencies rather than copy node_modules\n' >&2
  exit 1
fi

grep -Eq 'scripts/test-frontend[.]sh' "${ROOT_DIR}/scripts/ci.sh"

printf 'frontend runner contract tests passed\n'
