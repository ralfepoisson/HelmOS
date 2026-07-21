#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
RUNNER="${ROOT_DIR}/scripts/validate-prisma.sh"

[[ -x "${RUNNER}" ]] || {
  printf 'missing executable Prisma validation runner: %s\n' "${RUNNER}" >&2
  exit 1
}

grep -Eq 'mktemp -d' "${RUNNER}"
grep -Eq 'npm ci' "${RUNNER}"
grep -Eq 'npm exec -- prisma validate' "${RUNNER}"
grep -Eq 'prisma/schema[.]prisma' "${RUNNER}"
grep -Eq 'DATABASE_URL=.*postgresql://' "${RUNNER}"
grep -Eq 'scripts/validate-prisma[.]sh' "${ROOT_DIR}/scripts/ci.sh"
grep -Eq 'npm exec -- prisma generate' "${ROOT_DIR}/scripts/ci.sh"

if grep -Eq '^[[:space:]]*(cp|rsync)[[:space:]].*node_modules' "${RUNNER}"; then
  printf 'Prisma runner must install clean dependencies rather than copy node_modules\n' >&2
  exit 1
fi

printf 'Prisma runner contract tests passed\n'
