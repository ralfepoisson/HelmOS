#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
template="${ROOT_DIR}/deploy/aws/consolidation.yaml"

[[ -f "${template}" ]] || { printf 'missing %s\n' "${template}" >&2; exit 1; }

grep -q 'DeletionPolicy: Retain' "${template}"
grep -q 'UpdateReplacePolicy: Retain' "${template}"
grep -q 'ImageTagMutability:' "${template}"
grep -q 'ScanOnPush: true' "${template}"
grep -q 'ecr:GetAuthorizationToken' "${template}"
grep -q 'ecr:BatchGetImage' "${template}"
grep -q 'secretsmanager:GetSecretValue' "${template}"
if grep -Eq 'Action:[[:space:]]+"?[*]' "${template}"; then
  printf 'wildcard IAM action found in %s\n' "${template}" >&2
  exit 1
fi

printf 'AWS consolidation template tests passed\n'
