#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
ALPINE_IMAGE='alpine:3.23@sha256:fd791d74b68913cbb027c6546007b3f0d3bc45125f797758156952bc2d6daf40'
CONTAINER_NAME="helmos-secret-files-$$"

cleanup() {
  docker rm -f "$CONTAINER_NAME" >/dev/null 2>&1 || true
}
trap cleanup EXIT

docker create --name "$CONTAINER_NAME" "$ALPINE_IMAGE" sleep 300 >/dev/null
docker cp "$ROOT_DIR/deploy/bin/validate-secret-files" "$CONTAINER_NAME:/usr/local/bin/validate-secret-files"
docker start "$CONTAINER_NAME" >/dev/null

docker exec "$CONTAINER_NAME" sh -eu -c '
  install -d -m 0700 /secrets
  for name in node-api.env agent-gateway.env litellm.env migrator.env; do
    printf "TEST_ONLY=1\n" >"/secrets/$name"
    chmod 0600 "/secrets/$name"
  done
  /usr/local/bin/validate-secret-files /secrets
'

docker exec "$CONTAINER_NAME" chmod 0640 /secrets/node-api.env
if docker exec "$CONTAINER_NAME" /usr/local/bin/validate-secret-files /secrets >/dev/null 2>&1; then
  echo 'secret validator accepted a mode-0640 file' >&2
  exit 1
fi
docker exec "$CONTAINER_NAME" chmod 0600 /secrets/node-api.env

docker exec "$CONTAINER_NAME" chmod 0750 /secrets
if docker exec "$CONTAINER_NAME" /usr/local/bin/validate-secret-files /secrets >/dev/null 2>&1; then
  echo 'secret validator accepted a mode-0750 directory' >&2
  exit 1
fi

echo 'real root-owned secret file integration tests passed'
