#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"

fail() {
  printf 'FAIL: %s\n' "$1" >&2
  exit 1
}

assert_file() {
  [[ -f "$1" ]] || fail "missing file $1"
}

assert_contains() {
  local file="$1"
  local pattern="$2"
  grep -Eq -- "$pattern" "$file" || fail "$file does not contain $pattern"
}

assert_not_contains() {
  local file="$1"
  local pattern="$2"
  if grep -Eiq -- "$pattern" "$file"; then
    fail "$file contains forbidden pattern $pattern"
  fi
}

assert_file "${ROOT_DIR}/scripts/ci.sh"
assert_file "${ROOT_DIR}/scripts/build-release.sh"
assert_file "${ROOT_DIR}/scripts/deploy.sh"
assert_file "${ROOT_DIR}/scripts/rollback.sh"
assert_file "${ROOT_DIR}/scripts/validate-prisma.sh"
assert_file "${ROOT_DIR}/scripts/scan-secrets.sh"
assert_file "${ROOT_DIR}/scripts/lib/release-common.sh"

assert_contains "${ROOT_DIR}/scripts/lib/release-common.sh" 'git .*rev-parse --show-toplevel'
assert_contains "${ROOT_DIR}/scripts/ci.sh" 'git .*status --porcelain'
assert_contains "${ROOT_DIR}/scripts/ci.sh" 'scripts/validate-prisma[.]sh'
assert_contains "${ROOT_DIR}/scripts/ci.sh" 'scripts/scan-secrets[.]sh'
assert_contains "${ROOT_DIR}/scripts/validate-prisma.sh" 'prisma validate'
assert_contains "${ROOT_DIR}/scripts/ci.sh" 'PYTHONWARNINGS=error'
assert_contains "${ROOT_DIR}/scripts/ci.sh" 'test:backend'
assert_contains "${ROOT_DIR}/scripts/ci.sh" 'DATABASE_URL=.*postgresql://postgres:postgres@localhost:5432/postgres'
assert_contains "${ROOT_DIR}/scripts/ci.sh" 'tests/cicd'
assert_contains "${ROOT_DIR}/scripts/ci.sh" 'tests/deployment'
assert_contains "${ROOT_DIR}/scripts/ci.sh" 'linux/arm64'

assert_contains "${ROOT_DIR}/scripts/build-release.sh" 'image_tag="git-[$][{]git_sha[}]"'
assert_contains "${ROOT_DIR}/scripts/build-release.sh" '--platform linux/arm64'
assert_contains "${ROOT_DIR}/scripts/build-release.sh" '--push'
assert_contains "${ROOT_DIR}/scripts/build-release.sh" 'imageDigest'
assert_contains "${ROOT_DIR}/scripts/build-release.sh" 'helmos/prod/web'
assert_contains "${ROOT_DIR}/scripts/build-release.sh" 'sha256:'
assert_contains "${ROOT_DIR}/scripts/build-release.sh" 'release-manifest.json'
assert_not_contains "${ROOT_DIR}/scripts/build-release.sh" 'docker save'
assert_not_contains "${ROOT_DIR}/scripts/build-release.sh" ':latest'

assert_contains "${ROOT_DIR}/scripts/deploy.sh" 'ssh'
assert_contains "${ROOT_DIR}/scripts/deploy.sh" '/srv/apps/helmos/releases/'
assert_contains "${ROOT_DIR}/scripts/deploy.sh" 'release-manifest.json'
assert_contains "${ROOT_DIR}/scripts/deploy.sh" 'COPYFILE_DISABLE=1'
assert_contains "${ROOT_DIR}/scripts/deploy.sh" "--exclude='[.][_][*]'"
assert_contains "${ROOT_DIR}/scripts/deploy.sh" "--exclude='[*]/[.][_][*]'"
assert_not_contains "${ROOT_DIR}/scripts/deploy.sh" 'docker save|docker load'

assert_contains "${ROOT_DIR}/scripts/rollback.sh" 'deploy/bin/rollback-release'

tmp_dir="$(mktemp -d)"
trap 'rm -rf "${tmp_dir}"' EXIT

manifest="${tmp_dir}/release-manifest.json"
HELMOS_RELEASE_TIMESTAMP='2026-07-20T12:00:00Z' \
HELMOS_RELEASE_DIR="${tmp_dir}" \
HELMOS_GIT_SHA='0123456789abcdef0123456789abcdef01234567' \
HELMOS_GIT_DIRTY='false' \
HELMOS_NODE_API_IMAGE='example/node@sha256:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa' \
HELMOS_AGENT_GATEWAY_IMAGE='example/gateway@sha256:bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb' \
HELMOS_LITELLM_IMAGE='example/litellm@sha256:cccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccc' \
HELMOS_MARKETING_SITE_IMAGE='example/marketing@sha256:eeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeee' \
HELMOS_CONFIG_SHA256='dddddddddddddddddddddddddddddddddddddddddddddddddddddddddddddddd' \
HELMOS_MIGRATION_ID='20260411110000_add_idea_candidate_refinement_redirects' \
  "${ROOT_DIR}/scripts/generate-release-manifest.sh"

assert_file "$manifest"
jq -e '.commit == "0123456789abcdef0123456789abcdef01234567"' "$manifest" >/dev/null
jq -e '.dirty == false' "$manifest" >/dev/null
jq -e '.images.nodeApi | endswith("@sha256:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa")' "$manifest" >/dev/null
jq -e '.images.marketingSite | endswith("@sha256:eeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeee")' "$manifest" >/dev/null
jq -e '.configSha256 == "dddddddddddddddddddddddddddddddddddddddddddddddddddddddddddddddd"' "$manifest" >/dev/null
jq -e '.migrationId == "20260411110000_add_idea_candidate_refinement_redirects"' "$manifest" >/dev/null
assert_not_contains "$manifest" 'password|secret|token|api[_-]?key|credential'

printf 'local release tests passed\n'
