\set ON_ERROR_STOP on

DO $roles$
BEGIN
  IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'helmos_migrator') OR
     NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'helmos_node') OR
     NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'helmos_gateway') THEN
    RAISE EXCEPTION 'Create helmos_migrator, helmos_node, and helmos_gateway login roles first';
  END IF;
END
$roles$;

DO $groups$
BEGIN
  IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'helmos_migrator_access') THEN
    CREATE ROLE helmos_migrator_access NOLOGIN NOINHERIT;
  END IF;
  IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'helmos_node_access') THEN
    CREATE ROLE helmos_node_access NOLOGIN NOINHERIT;
  END IF;
  IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'helmos_gateway_access') THEN
    CREATE ROLE helmos_gateway_access NOLOGIN NOINHERIT;
  END IF;
END
$groups$;

GRANT helmos_migrator_access TO helmos_migrator WITH INHERIT TRUE, SET FALSE;
GRANT helmos_node_access TO helmos_node WITH INHERIT TRUE, SET FALSE;
GRANT helmos_gateway_access TO helmos_gateway WITH INHERIT TRUE, SET FALSE;

REVOKE CREATE ON SCHEMA public FROM PUBLIC;
REVOKE ALL ON SCHEMA helmos FROM PUBLIC;
REVOKE CONNECT, TEMPORARY ON DATABASE helmos FROM PUBLIC;
GRANT CONNECT ON DATABASE helmos TO helmos_migrator_access, helmos_node_access, helmos_gateway_access;
GRANT USAGE, CREATE ON SCHEMA helmos TO helmos_migrator_access;
GRANT USAGE ON SCHEMA helmos TO helmos_node_access, helmos_gateway_access;

ALTER SCHEMA helmos OWNER TO helmos_migrator;

DO $ownership$
DECLARE
  relation record;
BEGIN
  FOR relation IN
    SELECT c.relkind, n.nspname, c.relname
    FROM pg_class c
    JOIN pg_namespace n ON n.oid = c.relnamespace
    WHERE n.nspname = 'helmos' AND c.relkind IN ('r', 'p', 'S')
  LOOP
    EXECUTE format(
      'ALTER %s %I.%I OWNER TO helmos_migrator',
      CASE relation.relkind WHEN 'S' THEN 'SEQUENCE' ELSE 'TABLE' END,
      relation.nspname,
      relation.relname
    );
  END LOOP;
END
$ownership$;

DO $node_grants$
DECLARE
  relation record;
BEGIN
  FOR relation IN
    SELECT tablename
    FROM pg_tables
    WHERE schemaname = 'helmos'
      AND tablename NOT LIKE 'gateway\_%' ESCAPE '\'
      AND tablename NOT LIKE 'agent\_test\_%' ESCAPE '\'
  LOOP
    EXECUTE format(
      'GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE helmos.%I TO helmos_node_access',
      relation.tablename
    );
  END LOOP;
END
$node_grants$;
GRANT USAGE, SELECT, UPDATE ON ALL SEQUENCES IN SCHEMA helmos TO helmos_node_access;
REVOKE INSERT, UPDATE, DELETE ON TABLE helmos._prisma_migrations FROM helmos_node_access;

GRANT SELECT ON TABLE
  helmos.agent_definitions,
  helmos.prompt_configs
TO helmos_gateway_access;

GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE
  helmos.gateway_sessions,
  helmos.gateway_agent_runs,
  helmos.gateway_agent_checkpoints,
  helmos.gateway_approval_requests,
  helmos.gateway_artifacts,
  helmos.gateway_audit_logs,
  helmos.gateway_domain_contexts,
  helmos.gateway_retrieval_documents,
  helmos.agent_test_runs,
  helmos.agent_test_fixtures,
  helmos.agent_test_run_snapshots,
  helmos.agent_test_turns,
  helmos.agent_test_annotations,
  helmos.agent_test_scores
TO helmos_gateway_access;

ALTER DEFAULT PRIVILEGES FOR ROLE helmos_migrator IN SCHEMA helmos
  GRANT USAGE, SELECT, UPDATE ON SEQUENCES TO helmos_node_access;

ALTER ROLE helmos_migrator SET search_path = helmos;
ALTER ROLE helmos_node SET search_path = helmos;
ALTER ROLE helmos_gateway SET search_path = helmos;
