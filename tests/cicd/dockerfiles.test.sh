#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"

for dockerfile in \
  "${ROOT_DIR}/Dockerfile.backend" \
  "${ROOT_DIR}/cicd/build/Dockerfile.agent-gateway" \
  "${ROOT_DIR}/cicd/build/Dockerfile.litellm" \
  "${ROOT_DIR}/cicd/build/Dockerfile.marketing-site"; do
  grep -Eq '^FROM [^[:space:]]+@sha256:[0-9a-f]{64}' "${dockerfile}" || {
    printf '%s does not pin its base image by digest\n' "${dockerfile}" >&2
    exit 1
  }
  grep -Eq '^USER ([1-9][0-9]*|node|helmos)$' "${dockerfile}" || {
    printf '%s does not select a non-root runtime user\n' "${dockerfile}" >&2
    exit 1
  }
  if grep -Eq 'main-latest|:latest' "${dockerfile}"; then
    printf '%s contains a mutable latest tag\n' "${dockerfile}" >&2
    exit 1
  fi
done

grep -Eq 'docker run .*helmos-ci/agent-gateway:test' "${ROOT_DIR}/scripts/ci.sh" || {
  printf 'release CI does not smoke-test the packaged agent gateway settings import\n' >&2
  exit 1
}

grep -Eq 'smoke-marketing-site-image[.]sh.*helmos-ci/marketing-site:test' "${ROOT_DIR}/scripts/ci.sh" || {
  printf 'release CI does not smoke-test the packaged marketing site\n' >&2
  exit 1
}
grep -Eq '^docker run --detach' "${ROOT_DIR}/scripts/smoke-marketing-site-image.sh"
grep -Eq -- '--read-only' "${ROOT_DIR}/scripts/smoke-marketing-site-image.sh"

for excluded in '**/node_modules' '**/.venv' '**/.env' '**/dist' '**/__pycache__'; do
  grep -Fxq "${excluded}" "${ROOT_DIR}/.dockerignore" || {
    printf '.dockerignore does not exclude %s\n' "${excluded}" >&2
    exit 1
  }
done

printf 'Dockerfile pinning tests passed\n'
