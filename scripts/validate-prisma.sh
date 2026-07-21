#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=scripts/lib/release-common.sh
source "${SCRIPT_DIR}/lib/release-common.sh"

root="$(helmos_repo_root)"
temporary_root="${HELMOS_PRISMA_CI_TMPDIR:-${TMPDIR:-/tmp}}"
temporary_root="${temporary_root%/}"

helmos_require_command install
helmos_require_command mktemp
helmos_require_command npm

prisma_workdir="$(mktemp -d "${temporary_root}/helmos-prisma-ci.XXXXXX")"
cleanup() {
  case "${prisma_workdir}" in
    "${temporary_root}/helmos-prisma-ci."*) rm -rf -- "${prisma_workdir}" ;;
    *) helmos_die "refusing to remove unexpected Prisma work directory" ;;
  esac
}
trap cleanup EXIT

install -d -m 0755 "${prisma_workdir}/prisma"
install -m 0644 "${root}/package.json" "${prisma_workdir}/package.json"
install -m 0644 "${root}/package-lock.json" "${prisma_workdir}/package-lock.json"
# Validate the tracked prisma/schema.prisma without copying repository secrets or
# traversing dependency modules on the externally mounted workspace.
install -m 0644 "${root}/prisma/schema.prisma" "${prisma_workdir}/prisma/schema.prisma"

(
  cd "${prisma_workdir}"
  npm ci
  DATABASE_URL='postgresql://schema_validator:unused@127.0.0.1:5432/helmos' \
    npm exec -- prisma validate
)
