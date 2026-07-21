#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=scripts/lib/release-common.sh
source "${SCRIPT_DIR}/lib/release-common.sh"

release_mode=false
skip_docker=false
for argument in "$@"; do
  case "${argument}" in
    --release) release_mode=true ;;
    --skip-docker) skip_docker=true ;;
    --help)
      printf 'Usage: %s [--release] [--skip-docker]\n' "$0"
      exit 0
      ;;
    *) helmos_die "unknown argument: ${argument}" ;;
  esac
done

root="$(helmos_repo_root)"
git_sha="$(git -C "${root}" rev-parse HEAD)"
dirty=false
if [[ -n "$(git -C "${root}" status --porcelain)" ]]; then
  dirty=true
fi
if [[ "${release_mode}" == true && "${dirty}" == true ]]; then
  helmos_die "production releases require a clean commit"
fi

printf 'HelmOS CI commit=%s dirty=%s release=%s\n' "${git_sha}" "${dirty}" "${release_mode}"

"${root}/scripts/scan-secrets.sh"

helmos_require_command npm
helmos_require_command jq

(
  cd "${root}"
  npm exec -- prisma generate
  DATABASE_URL='postgresql://postgres:postgres@localhost:5432/postgres?schema=helmos' \
    npm run test:backend
)
"${root}/scripts/validate-prisma.sh"

python_bin="${root}/src/backend/.venv/bin/python"
ruff_bin="${root}/src/backend/.venv/bin/ruff"
pytest_bin="${root}/src/backend/.venv/bin/pytest"
[[ -x "${python_bin}" && -x "${ruff_bin}" && -x "${pytest_bin}" ]] || \
  helmos_die "backend virtualenv is missing; install src/backend with the dev extra"
(
  cd "${root}/src/backend"
  "${ruff_bin}" check app tests
  "${ruff_bin}" format --check \
    app/api/routers/health.py \
    app/config/settings.py \
    app/repositories/database.py \
    app/services/readiness.py \
    tests/test_alembic_baseline.py \
    tests/test_database_initialization.py \
    tests/test_readiness.py \
    tests/test_settings_database_url.py
  PYTHONWARNINGS=error "${pytest_bin}" -W error
)

"${root}/scripts/test-frontend.sh"

while IFS= read -r test_script; do
  bash "${test_script}"
done < <(find "${root}/tests/cicd" -maxdepth 1 -type f -name '*.test.sh' | LC_ALL=C sort)
if [[ -d "${root}/tests/deployment" ]]; then
  while IFS= read -r test_script; do
    bash "${test_script}"
  done < <(find "${root}/tests/deployment" -maxdepth 1 -type f -name '*.test.sh' | LC_ALL=C sort)
fi
if [[ -d "${root}/deploy/tests" ]]; then
  node --test "${root}"/deploy/tests/*.test.js
fi

if [[ "${skip_docker}" == false ]]; then
  helmos_require_command docker
  docker buildx version >/dev/null
  docker buildx build --platform linux/arm64 --load -f "${root}/Dockerfile.backend" -t helmos-ci/node-api:test "${root}"
  docker buildx build --platform linux/arm64 --load -f "${root}/cicd/build/Dockerfile.agent-gateway" -t helmos-ci/agent-gateway:test "${root}"
  docker run --rm --entrypoint python helmos-ci/agent-gateway:test \
    -c 'from app.config.settings import Settings; Settings(_env_file=())'
  docker buildx build --platform linux/arm64 --load -f "${root}/cicd/build/Dockerfile.litellm" -t helmos-ci/litellm:test "${root}"
  docker buildx build --platform linux/arm64 --load -f "${root}/cicd/build/Dockerfile.marketing-site" -t helmos-ci/marketing-site:test "${root}"
  "${root}/scripts/smoke-marketing-site-image.sh" helmos-ci/marketing-site:test
fi

printf 'HelmOS CI passed for %s\n' "${git_sha}"
