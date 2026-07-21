#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=scripts/lib/release-common.sh
source "${SCRIPT_DIR}/lib/release-common.sh"

helmos_require_command jq

release_dir="${HELMOS_RELEASE_DIR:?HELMOS_RELEASE_DIR is required}"
git_sha="${HELMOS_GIT_SHA:?HELMOS_GIT_SHA is required}"
git_dirty="${HELMOS_GIT_DIRTY:?HELMOS_GIT_DIRTY is required}"
node_image="${HELMOS_NODE_API_IMAGE:?HELMOS_NODE_API_IMAGE is required}"
gateway_image="${HELMOS_AGENT_GATEWAY_IMAGE:?HELMOS_AGENT_GATEWAY_IMAGE is required}"
litellm_image="${HELMOS_LITELLM_IMAGE:?HELMOS_LITELLM_IMAGE is required}"
marketing_image="${HELMOS_MARKETING_SITE_IMAGE:?HELMOS_MARKETING_SITE_IMAGE is required}"
config_sha="${HELMOS_CONFIG_SHA256:?HELMOS_CONFIG_SHA256 is required}"
migration_id="${HELMOS_MIGRATION_ID:?HELMOS_MIGRATION_ID is required}"
built_at="${HELMOS_RELEASE_TIMESTAMP:-$(date -u +%Y-%m-%dT%H:%M:%SZ)}"

[[ "${git_sha}" =~ ^[0-9a-f]{40}$ ]] || helmos_die "commit must be a full 40-character Git SHA"
[[ "${git_dirty}" == "true" || "${git_dirty}" == "false" ]] || helmos_die "dirty must be true or false"
[[ "${config_sha}" =~ ^[0-9a-f]{64}$ ]] || helmos_die "config checksum must be SHA-256"
helmos_validate_digest_ref "${node_image}"
helmos_validate_digest_ref "${gateway_image}"
helmos_validate_digest_ref "${litellm_image}"
helmos_validate_digest_ref "${marketing_image}"

mkdir -p "${release_dir}"
jq -n \
  --arg commit "${git_sha}" \
  --argjson dirty "${git_dirty}" \
  --arg builtAt "${built_at}" \
  --arg configSha256 "${config_sha}" \
  --arg migrationId "${migration_id}" \
  --arg nodeApi "${node_image}" \
  --arg agentGateway "${gateway_image}" \
  --arg litellm "${litellm_image}" \
  --arg marketingSite "${marketing_image}" \
  '{
    schemaVersion: 2,
    commit: $commit,
    dirty: $dirty,
    builtAt: $builtAt,
    configSha256: $configSha256,
    migrationId: $migrationId,
    images: {
      nodeApi: $nodeApi,
      agentGateway: $agentGateway,
      litellm: $litellm,
      marketingSite: $marketingSite
    }
  }' > "${release_dir}/release-manifest.json"

printf '%s\n' "${release_dir}/release-manifest.json"
