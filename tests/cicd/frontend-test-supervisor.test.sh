#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
SUPERVISOR="${ROOT_DIR}/scripts/run-frontend-command.mjs"

[[ -x "${SUPERVISOR}" ]]

HELMOS_FRONTEND_EXIT_GRACE_MS=10 HELMOS_FRONTEND_COMMAND_TIMEOUT_MS=2000 \
  "${SUPERVISOR}" --mode=test -- node -e \
  "console.log('Test Files  1 passed (1)'); console.log('Tests  1 passed (1)'); setInterval(() => {}, 1000)"

HELMOS_FRONTEND_EXIT_GRACE_MS=10 HELMOS_FRONTEND_COMMAND_TIMEOUT_MS=2000 \
  "${SUPERVISOR}" --mode=build -- node -e \
  "console.log('Application bundle generation complete.'); console.log('Output location: /tmp/dist'); setInterval(() => {}, 1000)"

if "${SUPERVISOR}" --mode=test -- node -e "process.exit(7)"; then
  printf 'frontend test supervisor masked a failing child\n' >&2
  exit 1
fi

printf 'frontend test process supervisor contract tests passed\n'
