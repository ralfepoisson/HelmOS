#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(git -C "$(dirname "${BASH_SOURCE[0]}")/.." rev-parse --show-toplevel)"
cd "$ROOT_DIR"

patterns=(
  'AKIA[0-9A-Z]{16}'
  'ASIA[0-9A-Z]{16}'
  '-----BEGIN (RSA |EC |OPENSSH )?PRIVATE KEY-----'
  'gh[pousr]_[A-Za-z0-9]{30,}'
  'xox[baprs]-[A-Za-z0-9-]{20,}'
  'sk-proj-[A-Za-z0-9_-]{20,}'
)

scan_untracked_pattern() {
  local pattern=$1 file
  while IFS= read -r -d '' file; do
    case "$file" in
      package-lock.json|*/package-lock.json|scripts/scan-secrets.sh) continue ;;
    esac
    if grep -IEn -- "$pattern" "$file"; then
      return 0
    fi
  done < <(git ls-files --others --exclude-standard -z)
  return 1
}

for pattern in "${patterns[@]}"; do
  if git grep -nIE -- "$pattern" -- . \
    ':(exclude)package-lock.json' \
    ':(exclude)scripts/scan-secrets.sh' || scan_untracked_pattern "$pattern"; then
    echo "high-confidence secret pattern found in a tracked file" >&2
    exit 1
  fi
done

if git ls-files --cached --others --exclude-standard | \
  grep -E '(^|/)(\.env|.*\.(pem|key|p12|pfx))$' >/dev/null; then
  echo "tracked secret-bearing filename found" >&2
  exit 1
fi

echo 'tracked-file secret scan passed'
