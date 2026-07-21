#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=scripts/lib/release-common.sh
source "${SCRIPT_DIR}/lib/release-common.sh"

root="$(helmos_repo_root)"
frontend_source="${root}/src/webapp"
temporary_root="${HELMOS_FRONTEND_CI_TMPDIR:-${TMPDIR:-/tmp}}"
temporary_root="${temporary_root%/}"

helmos_require_command npm
helmos_require_command rsync
helmos_require_command install
helmos_require_command mktemp
[[ -d "${frontend_source}/src" && -d "${frontend_source}/tests" ]] || \
  helmos_die "frontend source or UI tests are missing"

frontend_workdir="$(mktemp -d "${temporary_root}/helmos-webapp-ci.XXXXXX")"
cleanup() {
  case "${frontend_workdir}" in
    "${temporary_root}/helmos-webapp-ci."*) rm -rf -- "${frontend_workdir}" ;;
    *) helmos_die "refusing to remove unexpected frontend work directory" ;;
  esac
}
trap cleanup EXIT

# Keep dependency/module traversal on local temporary storage. Explicit copies
# and the rsync exclusion prevent .env files and existing node_modules from
# entering the isolated test workspace.
for source_directory in src tests public; do
  rsync -a --exclude='.env*' \
    "${frontend_source}/${source_directory}" "${frontend_workdir}/"
done
for source_file in \
  angular.json \
  package.json \
  package-lock.json \
  playwright.config.ts \
  proxy.conf.json \
  tsconfig.json \
  tsconfig.app.json \
  tsconfig.spec.json; do
  install -m 0644 "${frontend_source}/${source_file}" "${frontend_workdir}/${source_file}"
done

(
  cd "${frontend_workdir}"
  npm ci
  "${root}/scripts/run-frontend-command.mjs" --mode=test -- npm test -- --watch=false
  "${root}/scripts/run-frontend-command.mjs" --mode=build -- npm run build -- --configuration production
  if [[ "${HELMOS_CI_UI_TESTS:-1}" == "1" ]]; then
    npm exec -- playwright install chromium
    npm run ui:test
  fi
)
