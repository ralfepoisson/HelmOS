# HelmOS consolidated EC2 deployment guide

HelmOS targets the shared personal-projects EC2 host as four digest-pinned
containers managed by Docker Compose. The existing marketing site source that
was published to S3/CloudFront is now packaged as a static ARM64 web image for
the shared ALB. This guide describes the
repository-owned release path; every live AWS, DNS, Apache, database-role, or
host change remains separately approval-gated.

## Verified migration baseline

Read-only discovery on 2026-07-20 established:

- AWS account `154596858576`, region `eu-west-1`.
- EC2 `i-05e1df0a77863016d` is a private ARM64 `t4g.2xlarge` running Ubuntu
  26.04 LTS with Docker and Compose.
- `/srv` is a retained encrypted data volume. `/srv/apps/helmos` does not yet
  exist.
- PostgreSQL 18.4 and pgvector 0.8.2 are healthy on the internal Docker network
  `personal-projects-postgresql` as service `postgres`.
- The restored `helmos` database has 58 current application/runtime tables in
  schema `helmos` and 11 historical gateway tables in `public`. The current 16
  SQLAlchemy model tables all exist in `helmos`; the application must not create
  replacements in `public`.
- Apache listens on port 8080, but its proxy modules and HelmOS virtual host are
  not installed. A request with the HelmOS Host header currently falls through
  to a legacy site, so a plain HTTP 200 is not a valid smoke test.
- All three ECS services are active but stopped at desired/running/pending
  `0/0/0`; the Idea Foundry EventBridge rule is disabled; the former RDS
  database is deleted.
- The consolidated ALB already has the HelmOS certificate and WAF, but has no
  HelmOS target group or listener rule. DNS still points `api.helm-os.ai` at the
  old HelmOS ALB.

## Runtime topology

`deploy/compose.yaml` defines:

- `node-api`, published only on `127.0.0.1:3001`, connected to the private app
  network and external PostgreSQL network;
- `agent-gateway`, published only on `127.0.0.1:8000`, connected to the same two
  networks;
- `litellm`, reachable only as `litellm:4000` on the private app network.
- `marketing-site`, a non-root read-only Nginx image published only on
  `127.0.0.1:8081`. Host-based routing serves the marketing site at
  `helm-os.ai`/`www.helm-os.ai` and the production Angular strategy application
  at `app.helm-os.ai`; old `/app/` paths redirect to the app subdomain. The two
  hosts expose distinct `/healthz` markers: `helmos-marketing-site ready` and
  `helmos-app ready`.

Each service uses `restart: unless-stopped`, an init process, explicit CPU,
memory and PID limits, CloudWatch `awslogs`, `no-new-privileges`, and an image
reference pinned by ECR digest. Compose health checks call dependency-aware
readiness endpoints, not process-only liveness endpoints.

The log group is configured by `HELMOS_AWSLOGS_GROUP` (default
`/personal-projects/helmos`) and region by `HELMOS_AWS_REGION` (default
`eu-west-1`). Docker is forbidden from creating the group. Shared infrastructure
already retains it for seven days; `deploy/aws/consolidation.yaml` only grants
the host role stream-create and event-write permissions against that named
group. Container-name tags keep each stream attributable.

Redis is intentionally omitted. The repository declares Redis configuration and
a dependency but contains no Redis client use; the current ElastiCache instance
also has no authentication, encryption, snapshots, or retention. Before later
ElastiCache removal, verify key count and command traffic read-only. If evidence
shows real use, add a protected authenticated Redis service, migrate from an
explicit source backup, and prove restart/restore parity before cutover.

Node knowledge-base files use
`/srv/apps/helmos/data/knowledge-base`. This path must be added to the existing
off-host `/srv` backup set. Python `HELMOS_S3_*` settings are unused; Node's S3
adapter is real but its SDK dependency is absent, so production must not select
S3 mode until that path is separately implemented and tested.

## Database boundaries

The database must be accessed only through the external internal network; do not
publish PostgreSQL on the host. The PostgreSQL Compose definition currently
declares a loopback port even though the live container has no effective host
mapping. Remove that declaration during an approved database maintenance window
before recreating the database container.

Use distinct login roles:

- a Node runtime role with DML and sequence access to the Prisma-owned tables in
  `helmos`;
- a gateway runtime role with DML access only to the current gateway and agent
  test tables in `helmos`;
- a gateway registry role with read access to
  `helmos.agent_definitions` and `helmos.prompt_configs`;
- a migration role used only by the one-shot release migration command.

Access-role memberships are granted with inheritance enabled and `SET ROLE`
disabled, including when the bootstrap is rerun for pre-existing `NOINHERIT`
login roles. Runtime roles retain schema `USAGE` only: the Idea Foundry schedule
table and indexes are Prisma-migration-owned, and the scheduler performs no DDL.
After applying migrations to an existing database, rerun the idempotent role
bootstrap so newly migrated Node tables receive their bounded DML grants.

All three application URLs explicitly select `helmos`: Prisma uses
`?schema=helmos`; SQLAlchemy URLs use an equivalent explicit search path.
Production startup fails closed if a schema is missing or differs. It validates
connectivity and required tables but never runs `CREATE EXTENSION` or
`Base.metadata.create_all()`. pgvector is already installed in `helmos`.

Prisma remains authoritative for the shared application model. Alembic owns
future gateway-only migration history. The first Alembic revision is a baseline
for already-restored tables and must be stamped only after inventory validation;
it is not permission to recreate tables.

## Ingress

`deploy/apache/helmos.conf` proxies `api.helm-os.ai` in this order:

1. `/api/v1/*` to `127.0.0.1:8000` (FastAPI);
2. broader `/api/*` to `127.0.0.1:3001` (Node).

A pair of name-based vhosts proxy `helm-os.ai`/`www.helm-os.ai` and
`app.helm-os.ai` to `127.0.0.1:8081`; Nginx uses the preserved Host header to
select the marketing or Angular document root. The shared ALB must forward all four hostnames to Apache
port 8080. API target health uses `/api/ready` with the `api.helm-os.ai` host;
marketing health uses `/healthz` with the `helm-os.ai` host and must return the
exact marker `helmos-marketing-site ready`. App validation uses `/healthz` with
the `app.helm-os.ai` host and must return `helmos-app ready`.

Before deploying a release that enables the app host, create the Route 53 alias,
attach an ACM certificate covering `app.helm-os.ai` to the ALB listener, and add
the host to the listener rule. Append `https://app.helm-os.ai` to Node's
`CORS_ALLOWED_ORIGINS`. Set the gateway's `HELMOS_CORS_ALLOWED_ORIGINS` to
`https://helm-os.ai,https://www.helm-os.ai,https://app.helm-os.ai`; unlike Node,
the gateway does not inherit the public-origin allowlist. Recreate both services
after changing their environment files because each process reads CORS settings
at startup.

The immutable browser configuration uses authentication application
`04adc1d7-7475-4b28-67b2-63e24308a786`. Retain its legacy redirect URIs and add
`https://app.helm-os.ai/#/auth/callback` through the authentication service's
supported admin interface. These are production writes and require separate
approval. The release gate intentionally fails until the public app health URL
is reachable with the expected marker.

The vhost preserves the forwarded scheme, host, and client address, supports
streaming and WebSocket upgrade, and applies reviewed upload and proxy timeouts.
Enable only the Apache modules listed by the deployment preflight. The ALB
health check must use a HelmOS-specific readiness response. Public validation
must verify the expected HelmOS service marker and must fail if the default
legacy website answers.

## Secrets

No release file contains secret values. The host secret loader may fetch exact
Secrets Manager entries through its instance role, but it must write application
inputs beneath `/srv/apps/helmos/secrets`, a non-symlinked root-owned `0700`
directory outside every release. The four required non-symlinked files are
`node-api.env`, `agent-gateway.env`, `litellm.env`, and `migrator.env`; every file
must be owned by root with mode exactly `0600`. Do not source AWS credential files or place
secrets in Compose YAML, image layers, command lines, manifests, build metadata,
or logs.

The production secret-key contract is:

- `node-api.env`: `DATABASE_URL`, one of `LIFE2_JWT_SECRET` or
  `LIFE2_JWT_PUBLIC_KEY`, `JINA_API_KEY` when embeddings are enabled, and
  `KNOWLEDGE_BASE_TOOL_API_KEY` when gateway tools call Node;
- `agent-gateway.env`: `HELMOS_DATABASE_URL`,
  `HELMOS_REGISTRY_DATABASE_URL`, `HELMOS_LITELLM_API_KEY`, optional
  `HELMOS_LANGSMITH_API_KEY`, optional `JINA_API_KEY`, and
  `KNOWLEDGE_BASE_TOOL_API_KEY` when those tools are enabled;
- `litellm.env`: `LITELLM_MASTER_KEY` plus the exact enabled provider keys such
  as `OPENAI_API_KEY` or `ANTHROPIC_API_KEY`;
- `migrator.env`: migration-role `DATABASE_URL` only.

Database URLs must select the `helmos` schema and the role appropriate to the
file. Values must never appear in operator shell history or release metadata.
The browser's non-secret production endpoints are baked into the immutable web
image (`app.helm-os.ai`, `api.helm-os.ai`, and `auth.life-sqrd.com`) and are
covered by its digest; changing them requires a new release rather than a host
file mutation.

The non-secret environment contract is documented in
`deploy/compose.env.example`; the deploy script normally exports those values
from the verified release manifest. Required secret references cover Life2 JWT
verification, provider credentials, the LiteLLM master key, Jina embeddings,
LangSmith when enabled, and the shared internal tool key. The consolidation IAM
template grants only ECR pull actions and reads of explicitly supplied secret
ARNs.

## Local CI and immutable build

Run:

```bash
./scripts/ci.sh
```

The script verifies the repository, records the full commit and dirty state,
runs Node, Python, Prisma, Angular, UI, deployment-script and formatting/lint
checks, runs a tracked-file secret scan, and build-tests all four images for
`linux/arm64`. The marketing image is then run as a real read-only container;
CI verifies `/healthz`, the landing page title, and numeric non-root user 101. Use
`--skip-docker` only for a focused local diagnostic, never as a production
release gate. `PYTHONWARNINGS=error` promotes Python warnings to failures.
Because this checkout lives on externally mounted storage, the frontend gate
copies only source, tests, public assets, and checked-in configuration to a
local temporary directory, installs from the lockfile, and runs Angular,
production-build, and Playwright checks there. Secret environment files and
existing `node_modules` directories are never copied.

Create and push a production release only from a clean commit:

```bash
AWS_REGION=eu-west-1 ./scripts/build-release.sh
```

The build uses the immutable tag `git-<full-sha>`, pushes through Buildx, then
resolves each ECR SHA-256 digest. It writes
`dist/releases/<sha>/release-manifest.json` containing only the commit, dirty
flag, four digest references, configuration checksum, latest Prisma migration id
and UTC timestamp. Schema-version-2 manifests require the marketing digest;
schema-version-1 manifests remain accepted only so emergency rollback to a
pre-marketing release still works. `SHA256SUMS` covers the manifest and deployment configuration.
The deployment archive disables macOS copyfile metadata and excludes AppleDouble
`._*` entries so the host receives exactly the files covered by that checksum.
Docker image tar files are never part of the release transport.

The three pre-existing ECR repositories still belong to the drifted old
foundation stack. The fourth immutable `helmos/prod/web` repository and retained
`/personal-projects/helmos` log group are shared-infrastructure inputs: this
repository references them and must not create duplicates.
`deploy/aws/consolidation.yaml` is the future retained owner and host-access
policy. Follow `deploy/aws/README.md`; do not delete the old stack until the
repositories have been retained/imported and a reviewed change set confirms the
result.

## Host deployment

After explicit live approval:

```bash
./scripts/deploy.sh <full-git-sha>
```

The local wrapper uploads only the secret-free manifest, checksums, and deploy
configuration through `ssh personal-projects` to
`/srv/apps/helmos/releases/<sha>/`. The host-side deploy script:

1. takes an exclusive `flock`;
2. validates the manifest, digest references, checksums, secret references and
   expected paths;
3. records the prior healthy release;
4. takes a timestamped pre-migration logical PostgreSQL backup;
5. authenticates to ECR with the instance role and pulls immutable digests;
6. runs `prisma migrate status`, then `prisma migrate deploy` in a one-shot
   container;
7. starts Compose and waits for all four health checks;
8. inspects bounded recent logs and probes both loopback services;
9. probes the public API and marketing ALB/WAF routes and verifies exact
   HelmOS-specific content;
10. atomically switches `/srv/apps/helmos/current` only after success;
11. writes a deployment record under `/srv/apps/helmos/deployments/` and retains
    at least the previous two immutable releases.

If application validation fails, the script restores the previous Compose
release and reruns health checks. It does not claim to reverse a database
migration.

## Rollback

```bash
./scripts/rollback.sh <previous-full-git-sha>
```

Rollback selects the previous manifest and its immutable digests, redeploys it,
and repeats all local/public checks. Database rollback is separate: an
irreversible migration requires a reviewed forward fix or explicit restoration
from the pre-migration backup, with the resulting data-loss window understood.

## Idea Foundry timer

Production sets `HELMOS_IDEA_FOUNDRY_SCHEDULER_MODE=external`. The long-lived
Node process does not own the persisted pipeline timer. A systemd timer runs the
existing one-shot Compose command under `flock`, with a 45-minute bounded timeout,
journald/CloudWatch visibility, database claims, and explicit success/failure
exit state. This prevents overlapping EventBridge, in-process, and systemd
schedulers. The separate hourly prospecting runtime remains in-process unless a
later change deliberately externalizes it.

## Live cutover gates

Repository completion does not authorize these actions:

- create database roles or directories on EC2;
- install Apache modules/vhost or systemd units;
- add EC2 IAM permissions, ALB target groups/rules, or DNS changes;
- build/push/deploy a release;
- re-enable any writer or schedule;
- modify CloudFront/S3 origins or distributions;
- scale/delete ECS, remove ElastiCache, delete the old ALB, or reconcile/delete
  either old CloudFormation stack.

The approved live sequence is parallel validation with old ECS writers still at
zero, local-host smoke tests, ALB target validation, DNS/CloudFront cutover,
observation, then a separately approved decommission phase.

## Legacy ECS warning

`scripts/run_cicd.sh`, `cicd/serverless/bootstrap.sh`, and
`cicd/serverless/deploy.sh` target the old CloudFormation/ECS/RDS topology. They
may scale services, launch Fargate migrations, synchronize S3 with deletion, or
attempt to recreate deleted resources. They are retained only for audit until
decommissioning and must not be run for consolidated deployments.
