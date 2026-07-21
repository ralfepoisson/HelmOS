#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
POSTGRES_IMAGE='postgres:18.4-alpine@sha256:9a8afca54e7861fd90fab5fdf4c42477a6b1cb7d293595148e674e0a3181de15'
CONTAINER_NAME="helmos-postgres-grants-$$"

cleanup() {
  docker rm -f "${CONTAINER_NAME}" >/dev/null 2>&1 || true
}
trap cleanup EXIT

docker run -d --name "${CONTAINER_NAME}" \
  -e POSTGRES_PASSWORD=integration-only \
  -e POSTGRES_DB=helmos \
  "${POSTGRES_IMAGE}" >/dev/null

for _ in $(seq 1 30); do
  if docker exec "${CONTAINER_NAME}" pg_isready -U postgres -d helmos >/dev/null 2>&1; then
    break
  fi
  sleep 1
done
docker exec "${CONTAINER_NAME}" pg_isready -U postgres -d helmos >/dev/null

docker exec -i "${CONTAINER_NAME}" psql -U postgres -d helmos -X -v ON_ERROR_STOP=1 <<'SQL'
CREATE ROLE helmos_migrator LOGIN NOINHERIT NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS;
CREATE ROLE helmos_node LOGIN NOINHERIT NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS;
CREATE ROLE helmos_gateway LOGIN NOINHERIT NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS;
CREATE SCHEMA helmos AUTHORIZATION postgres;
CREATE TABLE helmos._prisma_migrations (id text PRIMARY KEY);
CREATE TABLE helmos.users (id uuid PRIMARY KEY, app_role text, is_active boolean);
CREATE TABLE helmos.idea_foundry_pipeline_schedules (
  id uuid PRIMARY KEY,
  owner_user_id uuid NOT NULL UNIQUE,
  enabled boolean NOT NULL DEFAULT false,
  interval_minutes integer NOT NULL DEFAULT 60,
  last_run_at timestamptz,
  next_run_at timestamptz,
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now()
);
CREATE SEQUENCE helmos.node_runtime_id_seq;
DO $tables$
DECLARE
  table_name text;
BEGIN
  FOREACH table_name IN ARRAY ARRAY[
    'agent_definitions', 'prompt_configs', 'gateway_sessions', 'gateway_agent_runs',
    'gateway_agent_checkpoints', 'gateway_approval_requests', 'gateway_artifacts',
    'gateway_audit_logs', 'gateway_domain_contexts', 'gateway_retrieval_documents',
    'agent_test_runs', 'agent_test_fixtures', 'agent_test_run_snapshots',
    'agent_test_turns', 'agent_test_annotations', 'agent_test_scores'
  ]
  LOOP
    EXECUTE format('CREATE TABLE helmos.%I (id uuid PRIMARY KEY)', table_name);
  END LOOP;
END
$tables$;
SQL

for _ in 1 2; do
  docker exec -i "${CONTAINER_NAME}" psql -U postgres -d helmos -X -v ON_ERROR_STOP=1 \
    <"${ROOT_DIR}/prisma/migrations/20260721040000_add_idea_foundry_pipeline_schedules/migration.sql" \
    >/dev/null
done

for _ in 1 2; do
  docker exec -i "${CONTAINER_NAME}" psql -U postgres -d helmos -X -v ON_ERROR_STOP=1 \
    <"${ROOT_DIR}/deploy/sql/bootstrap-app-roles.sql" >/dev/null
done

node_membership="$(docker exec "${CONTAINER_NAME}" psql -U postgres -d helmos -X -A -t -v ON_ERROR_STOP=1 -c \
  "SELECT inherit_option || ':' || set_option || ':' || admin_option FROM pg_auth_members WHERE roleid = 'helmos_node_access'::regrole AND member = 'helmos_node'::regrole")"
[[ "${node_membership}" == 'true:false:false' ]]

docker exec -i "${CONTAINER_NAME}" psql -U postgres -d helmos -X -v ON_ERROR_STOP=1 >/dev/null <<'SQL'
SET SESSION AUTHORIZATION helmos_node;
INSERT INTO helmos.idea_foundry_pipeline_schedules (id, owner_user_id)
VALUES ('00000000-0000-0000-0000-000000000001', '00000000-0000-0000-0000-000000000002');
SELECT id FROM helmos.idea_foundry_pipeline_schedules;
UPDATE helmos.idea_foundry_pipeline_schedules SET enabled = true;
DELETE FROM helmos.idea_foundry_pipeline_schedules;
SELECT nextval('helmos.node_runtime_id_seq');
SQL

node_schema_privileges="$(docker exec "${CONTAINER_NAME}" psql -U postgres -d helmos -X -A -t -v ON_ERROR_STOP=1 -c \
  "SET SESSION AUTHORIZATION helmos_node; SELECT has_schema_privilege(current_user, 'helmos', 'USAGE') || ':' || has_schema_privilege(current_user, 'helmos', 'CREATE')")"
[[ "${node_schema_privileges}" == 'true:false' ]]

if docker exec "${CONTAINER_NAME}" psql -U postgres -d helmos -X -v ON_ERROR_STOP=1 \
  -c 'SET SESSION AUTHORIZATION helmos_node; CREATE TABLE helmos.runtime_ddl_forbidden (id integer)' >/dev/null 2>&1; then
  echo 'helmos_node must not create schema objects' >&2
  exit 1
fi
if docker exec "${CONTAINER_NAME}" psql -U postgres -d helmos -X -v ON_ERROR_STOP=1 \
  -c 'SET SESSION AUTHORIZATION helmos_node; SELECT * FROM helmos.gateway_sessions' >/dev/null 2>&1; then
  echo 'helmos_node must not read gateway runtime tables' >&2
  exit 1
fi
if docker exec "${CONTAINER_NAME}" psql -U postgres -d helmos -X -v ON_ERROR_STOP=1 \
  -c 'SET SESSION AUTHORIZATION helmos_gateway; SELECT * FROM helmos.idea_foundry_pipeline_schedules' >/dev/null 2>&1; then
  echo 'helmos_gateway must not read Node schedule tables' >&2
  exit 1
fi

unsafe_roles="$(docker exec "${CONTAINER_NAME}" psql -U postgres -d helmos -X -A -t -v ON_ERROR_STOP=1 -c \
  "SELECT count(*) FROM pg_roles WHERE rolname IN ('helmos_migrator', 'helmos_node', 'helmos_gateway') AND (rolsuper OR rolcreatedb OR rolcreaterole OR rolreplication OR rolbypassrls)")"
[[ "${unsafe_roles}" == '0' ]]

echo 'real PostgreSQL role grant integration tests passed'
