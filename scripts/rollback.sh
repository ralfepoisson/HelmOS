#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=scripts/lib/release-common.sh
source "${SCRIPT_DIR}/lib/release-common.sh"

release="${1:-}"
[[ "${release}" =~ ^[0-9a-f]{40}$ ]] || helmos_die "usage: scripts/rollback.sh <full-release-sha>"
ssh_target="${HELMOS_SSH_TARGET:-personal-projects}"
remote_release="/srv/apps/helmos/releases/${release}"

printf 'Application rollback does not reverse database migrations.\n' >&2
ssh "${ssh_target}" "sudo /srv/apps/helmos/current/deploy/bin/rollback-release '${remote_release}'"
