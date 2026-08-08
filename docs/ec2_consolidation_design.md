# EC2 consolidation design and evidence

Date: 2026-07-20
Scope: repository implementation and read-only discovery; no live changes.

## Evidence checkpoint

Repository:

- `main` is three commits ahead of `origin/main` at discovery time and contains
  substantial unrelated uncommitted Idea Foundry/UI work. Consolidation changes
  must remain separable and must not reset or overwrite that work.
- Node, FastAPI, and LiteLLM are real independent service boundaries on ports
  3001, 8000, and 4000.
- Existing health endpoints are process-only. FastAPI startup performs
  privileged extension/table DDL. Current build/deploy scripts create tar
  images, use short/mutable tags, and operate the old CloudFormation/ECS stack.
- Redis and Python S3 settings have no concrete runtime client use. Node local
  knowledge-base storage is active; Node S3 mode fails fast because its SDK is
  not installed.

AWS:

- Account `154596858576`, region `eu-west-1`.
- ECS services are `ACTIVE` but desired/running/pending `0/0/0`. Current task
  revisions are Node 27, Gateway 7, and LiteLLM 6. The schedule rule is disabled.
- The old ALB and `api.helm-os.ai` DNS remain. CloudFront keeps static and API
  behaviours pointed at that ALB. The consolidated ALB has the HelmOS
  certificate and WAF but no HelmOS rule or target group.
- The three ECR repositories are mutable, have no lifecycle policies, and remain
  owned by `helmos-foundation` without retain policies. The deleted RDS resource
  is still recorded in that stack, whose drift status has not been freshly
  detected.
- ElastiCache is Redis 7.1 without auth, encryption, snapshots, or retention.
- The consolidated host role has host monitoring/backup permissions but no ECR
  pull or HelmOS secret permissions.

Host:

- EC2 `i-05e1df0a77863016d` is private ARM64 Ubuntu 26.04 LTS with 8 CPUs,
  32 GiB RAM, Docker 29.1.3, Compose 2.40.3, and 168 GiB free under `/srv`.
- `/srv/apps` does not exist. No HelmOS containers, files, timers, or units are
  installed.
- PostgreSQL 18.4 and pgvector 0.8.2 are healthy on internal network
  `personal-projects-postgresql`. Exact restored totals are 69 base tables and
  2,223,126 rows: 58 current tables in `helmos`, 11 historical tables in
  `public`. The earlier 70-line manifest included one psql status line; there is
  no missing relation.
- All 16 current SQLAlchemy model tables exist in `helmos`. A wrong search path
  plus `create_all()` could create 14 empty replacements in `public`.
- All database objects are owned by `postgres`; least-privilege login roles do
  not exist.
- Apache 2.4.66 listens on 8080. Proxy modules and the HelmOS vhost are absent.
  Unknown hosts fall through to a legacy site with HTTP 200.

## Decisions

1. Preserve all three application services in hardened Compose.
2. Bind Node and FastAPI to host loopback only; keep LiteLLM private.
3. Join Node/FastAPI to the existing internal PostgreSQL network without a host
   PostgreSQL port.
4. Use explicit `helmos` schema connections for Prisma, gateway runtime, and
   gateway registry. Retain `public` historical tables without application
   access.
5. Remove startup DDL. Use a restricted migration role and reviewed Prisma/
   Alembic one-shot migrations.
6. Omit Redis until live usage evidence contradicts static analysis. Do not
   remove ElastiCache merely because Redis is omitted.
7. Use backed-up local knowledge-base storage first. Static hosting was retained
   during the original API-only migration design and is superseded by the
   approved web-image follow-up below.
8. Let systemd own Idea Foundry scheduling in production; disable the duplicate
   in-process schedule loop.
9. Build clean-commit ARM64 images, push `git-<full-sha>` tags, resolve digests,
   and deploy only digest manifests.
10. Treat public content validation, not container state or HTTP status alone,
    as the release success condition.

## Approved repository follow-up: static site and logging

The consolidated release now packages the existing `src/web` marketing site as
a fourth immutable `linux/arm64` image. A non-root Nginx process serves it on
container port 8080, published only as host loopback `127.0.0.1:8081`; Apache
owns public routing for `helm-os.ai`, `www.helm-os.ai`, and `app.helm-os.ai`.
Nginx serves marketing and Angular document roots by Host header and redirects
legacy `/app/` requests to the canonical app subdomain. The release manifest,
ECR ownership, digest validation, health gates, and rollback path include the
fourth image. Older schema-version-1 manifests remain deployable for emergency
application rollback and intentionally omit the marketing service.

Docker uses the `awslogs` driver for all current services. The configurable
group defaults to the already-provisioned `/personal-projects/helmos`; shared infrastructure owns it with
seven-day retention and grants the host role only `CreateLogStream` and
`PutLogEvents`. Docker cannot create the group. Application secret values are
loaded from four non-symlinked, root-owned `0600` files beneath a root-owned
`0700` directory outside every immutable release.

## Staged live plan

1. Review repository test evidence and image/base digests.
2. Protect/import ECR ownership and add only exact host IAM permissions.
3. Create application directories, secret references, least-privilege database
   roles, Apache configuration, and systemd units without starting writers.
4. Build/push one clean release and deploy it against the restored database with
   the public route still unchanged.
5. Validate schema/table/row invariants, authentication, Life2 JWT handling,
   provider calls, knowledge-base operations, agent workflows, Idea Foundry
   lock behaviour, restart persistence, and host port exposure.
6. Add the consolidated ALB target/rule, validate WAF/ALB behaviour, then update
   DNS/CloudFront during an agreed observation window.
7. Exercise application rollback and document migration reversibility.
8. Only after observation and separate approval, reconcile old CloudFormation
   drift and remove ECS, the old ALB, ElastiCache, obsolete API origins, and
   unneeded IAM/network resources.

## Approval gates

Creating roles/directories, changing PostgreSQL Compose, installing Apache or
systemd configuration, changing IAM/ALB/DNS/CloudFront, pushing/deploying images,
starting writers, and every decommission action are live mutations. None are
authorized by this design document.
