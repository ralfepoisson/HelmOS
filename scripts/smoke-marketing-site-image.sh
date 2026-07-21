#!/usr/bin/env bash
set -Eeuo pipefail

image=${1:?usage: smoke-marketing-site-image.sh <image>}
container_name="helmos-marketing-smoke-$$"

cleanup() {
  docker rm --force "$container_name" >/dev/null 2>&1 || true
}
trap cleanup EXIT

docker run --detach --name "$container_name" \
  --read-only --tmpfs /tmp:rw,noexec,nosuid,size=32m \
  --security-opt no-new-privileges \
  --publish 127.0.0.1::8080 "$image" >/dev/null

host_port=$(docker port "$container_name" 8080/tcp | awk -F: 'NR == 1 { print $NF }')
[[ $host_port =~ ^[0-9]+$ ]]

for _ in $(seq 1 30); do
  if health=$(curl --fail --silent --show-error --max-time 2 "http://127.0.0.1:${host_port}/healthz" 2>/dev/null); then
    [[ $health == "helmos-marketing-site ready" ]]
    break
  fi
  sleep 1
done
[[ ${health:-} == "helmos-marketing-site ready" ]]

landing=$(curl --fail --silent --show-error --max-time 5 "http://127.0.0.1:${host_port}/")
grep -Fq '<title>HelmOS | Steer Autonomous Companies</title>' <<<"$landing"
strategy_app=$(curl --fail --silent --show-error --max-time 5 "http://127.0.0.1:${host_port}/app/")
grep -Fq '<title>HelmOS | Your Strategy Copilot</title>' <<<"$strategy_app"
runtime_config=$(curl --fail --silent --show-error --max-time 5 "http://127.0.0.1:${host_port}/app/helmos-config.js")
grep -Fq "apiBaseUrl: 'https://api.helm-os.ai'" <<<"$runtime_config"
[[ $(docker inspect --format '{{.Config.User}}' "$container_name") == 101 ]]

echo 'marketing site ARM64 image integration test passed'
