#!/usr/bin/env bash

helmos_die() {
  printf 'error: %s\n' "$*" >&2
  exit 1
}

helmos_repo_root() {
  local script_dir
  script_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd -P)"
  local git_root
  git_root="$(git -C "${script_dir}" rev-parse --show-toplevel 2>/dev/null)" || helmos_die "not inside the HelmOS Git repository"
  [[ -f "${git_root}/README.md" && -f "${git_root}/package.json" && -f "${git_root}/prisma/schema.prisma" ]] || \
    helmos_die "repository preflight failed for ${git_root}"
  printf '%s\n' "${git_root}"
}

helmos_require_command() {
  command -v "$1" >/dev/null 2>&1 || helmos_die "required command not found: $1"
}

helmos_git_sha() {
  git -C "$1" rev-parse HEAD
}

helmos_git_dirty() {
  [[ -n "$(git -C "$1" status --porcelain)" ]]
}

helmos_require_clean_commit() {
  local root="$1"
  if helmos_git_dirty "${root}"; then
    helmos_die "production releases require a clean commit"
  fi
}

helmos_sha256_file() {
  shasum -a 256 "$1" | awk '{print $1}'
}

helmos_config_sha256() {
  local root="$1"
  (
    cd "${root}"
    find deploy -type f \
      ! -path 'deploy/aws/*' \
      -print0 | LC_ALL=C sort -z | xargs -0 shasum -a 256
  ) | shasum -a 256 | awk '{print $1}'
}

helmos_latest_migration_id() {
  find "$1/prisma/migrations" -mindepth 1 -maxdepth 1 -type d -print \
    | sed 's#.*/##' \
    | LC_ALL=C sort \
    | tail -n 1
}

helmos_validate_digest_ref() {
  [[ "$1" =~ ^[^[:space:]]+@sha256:[0-9a-f]{64}$ ]] || helmos_die "image reference is not digest-pinned"
}
