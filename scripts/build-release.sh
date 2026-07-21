#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=scripts/lib/release-common.sh
source "${SCRIPT_DIR}/lib/release-common.sh"

root="$(helmos_repo_root)"
helmos_require_clean_commit "${root}"
helmos_require_command aws
helmos_require_command docker
helmos_require_command jq
docker buildx version >/dev/null

export AWS_EC2_METADATA_DISABLED=true
export AWS_PAGER=''
aws_region="${AWS_REGION:-eu-west-1}"
expected_account="${HELMOS_AWS_ACCOUNT_ID:-154596858576}"
actual_account="$(aws sts get-caller-identity --query Account --output text)"
[[ "${actual_account}" == "${expected_account}" ]] || helmos_die "unexpected AWS account ${actual_account}"

git_sha="$(helmos_git_sha "${root}")"
image_tag="git-${git_sha}"
registry="${expected_account}.dkr.ecr.${aws_region}.amazonaws.com"
node_repo="${HELMOS_NODE_API_ECR_REPOSITORY:-helmos/prod/node-api}"
gateway_repo="${HELMOS_AGENT_GATEWAY_ECR_REPOSITORY:-helmos/prod/agent-gateway}"
litellm_repo="${HELMOS_LITELLM_ECR_REPOSITORY:-helmos/prod/litellm}"
marketing_repo="${HELMOS_MARKETING_SITE_ECR_REPOSITORY:-helmos/prod/web}"

"${SCRIPT_DIR}/ci.sh" --release

for repository in "${node_repo}" "${gateway_repo}" "${litellm_repo}" "${marketing_repo}"; do
  aws ecr describe-repositories --region "${aws_region}" --repository-names "${repository}" >/dev/null
done
aws ecr get-login-password --region "${aws_region}" \
  | docker login --username AWS --password-stdin "${registry}" >/dev/null

docker buildx build --platform linux/arm64 --push -f "${root}/Dockerfile.backend" -t "${registry}/${node_repo}:${image_tag}" "${root}"
docker buildx build --platform linux/arm64 --push -f "${root}/cicd/build/Dockerfile.agent-gateway" -t "${registry}/${gateway_repo}:${image_tag}" "${root}"
docker buildx build --platform linux/arm64 --push -f "${root}/cicd/build/Dockerfile.litellm" -t "${registry}/${litellm_repo}:${image_tag}" "${root}"
docker buildx build --platform linux/arm64 --push -f "${root}/cicd/build/Dockerfile.marketing-site" -t "${registry}/${marketing_repo}:${image_tag}" "${root}"

resolve_digest() {
  local repository="$1"
  local digest
  digest="$(aws ecr describe-images \
    --region "${aws_region}" \
    --repository-name "${repository}" \
    --image-ids "imageTag=${image_tag}" \
    --query 'imageDetails[0].imageDigest' \
    --output text)"
  [[ "${digest}" =~ ^sha256:[0-9a-f]{64}$ ]] || helmos_die "ECR returned an invalid imageDigest for ${repository}"
  printf '%s/%s@%s\n' "${registry}" "${repository}" "${digest}"
}

release_dir="${root}/dist/releases/${git_sha}"
rm -rf "${release_dir}"
mkdir -p "${release_dir}"
cp -R "${root}/deploy" "${release_dir}/deploy"

export HELMOS_RELEASE_DIR="${release_dir}"
export HELMOS_GIT_SHA="${git_sha}"
export HELMOS_GIT_DIRTY=false
export HELMOS_NODE_API_IMAGE="$(resolve_digest "${node_repo}")"
export HELMOS_AGENT_GATEWAY_IMAGE="$(resolve_digest "${gateway_repo}")"
export HELMOS_LITELLM_IMAGE="$(resolve_digest "${litellm_repo}")"
export HELMOS_MARKETING_SITE_IMAGE="$(resolve_digest "${marketing_repo}")"
export HELMOS_CONFIG_SHA256="$(helmos_config_sha256 "${root}")"
export HELMOS_MIGRATION_ID="$(helmos_latest_migration_id "${root}")"
"${SCRIPT_DIR}/generate-release-manifest.sh" >/dev/null

(
  cd "${release_dir}"
  find deploy -type f -print0 | LC_ALL=C sort -z | xargs -0 shasum -a 256 > SHA256SUMS
  shasum -a 256 release-manifest.json >> SHA256SUMS
)

printf 'Immutable release created at %s\n' "${release_dir}"
