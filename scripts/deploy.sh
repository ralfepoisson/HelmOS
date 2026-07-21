#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=scripts/lib/release-common.sh
source "${SCRIPT_DIR}/lib/release-common.sh"

root="$(helmos_repo_root)"
release="${1:-$(helmos_git_sha "${root}")}"
[[ "${release}" =~ ^[0-9a-f]{40}$ ]] || helmos_die "release must be a full Git SHA"
release_dir="${root}/dist/releases/${release}"
[[ -f "${release_dir}/release-manifest.json" && -f "${release_dir}/SHA256SUMS" ]] || \
  helmos_die "release ${release} has not been built"
jq -e '.dirty == false and .commit == $sha' --arg sha "${release}" "${release_dir}/release-manifest.json" >/dev/null \
  || helmos_die "release manifest is not deployable"

ssh_target="${HELMOS_SSH_TARGET:-personal-projects}"
remote_release="/srv/apps/helmos/releases/${release}"

COPYFILE_DISABLE=1 tar -C "${release_dir}" \
  --exclude='._*' \
  --exclude='*/._*' \
  -cf - release-manifest.json SHA256SUMS deploy \
  | ssh "${ssh_target}" "sudo install -d -m 0750 '${remote_release}' && sudo tar -xf - -C '${remote_release}'"
ssh "${ssh_target}" "sudo '${remote_release}/deploy/bin/deploy-release' '${remote_release}'"

mkdir -p "${root}/dist/deployment-log"
jq -n \
  --arg release "${release}" \
  --arg target "${ssh_target}" \
  --arg deployedAt "$(date -u +%Y-%m-%dT%H:%M:%SZ)" \
  '{release: $release, target: $target, deployedAt: $deployedAt}' \
  > "${root}/dist/deployment-log/${release}.json"
