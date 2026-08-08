# ARCHITECTURE.md

This document describes the conceptual architecture of HelmOS.

The architecture will evolve over time, but this document provides a
**starting structure for development agents**.

------------------------------------------------------------------------

# System Overview

HelmOS acts as the **control platform for AI-assisted company creation
and development.**

The platform contains several major subsystems:

1.  Founder Interface
2.  HelmOS Core Platform
3.  Agent Orchestration Layer
4.  Knowledge Base
5.  AI Agents

------------------------------------------------------------------------

# High-Level Architecture

Founder Interface \| v HelmOS Core Platform \| ├── Knowledge Base ├──
Agent Orchestrator ├── Product Design Agent ├── Development Agents └──
Branding Agent

------------------------------------------------------------------------

# Founder Interface

The Founder Interface allows a human founder to:

-   define business ideas
-   review outputs
-   guide agent activity
-   approve decisions

Possible implementations:

-   Web application
-   CLI interface
-   API

------------------------------------------------------------------------

# HelmOS Core Platform

The core platform provides the foundational services of HelmOS.

Responsibilities:

-   manage projects
-   maintain project artefacts
-   orchestrate agent activity
-   track development progress

------------------------------------------------------------------------

# Agent Orchestration Layer

This layer coordinates the activity of AI agents.

Responsibilities:

-   assign tasks
-   monitor agent progress
-   manage agent roles
-   handle escalation

The orchestrator ensures agents operate within defined workflows.

------------------------------------------------------------------------

# Knowledge Base

The knowledge base stores all structured information related to a
project.

Examples:

-   business artefacts
-   product requirements
-   architecture diagrams
-   design decisions
-   test results

The knowledge base acts as **persistent memory for agents.**

------------------------------------------------------------------------

# AI Agents

HelmOS agents are specialised AI systems responsible for different
tasks.

Examples:

Product Agent - converts business ideas into product definitions

Developer Agents - generate and improve code

Testing Agents - generate and execute tests

Branding Agent - creates brand assets

------------------------------------------------------------------------

# Data Flow (Conceptual)

Idea → Product Definition → Architecture → Code → Tests → Iteration

Each stage produces artefacts that are stored in the knowledge base.

Agents read from and write to this knowledge base.

------------------------------------------------------------------------

# Modularity

HelmOS should be modular.

Agents and services should be implemented as independent components
where possible.

This allows:

-   easier experimentation
-   flexible agent development
-   future marketplace integration

------------------------------------------------------------------------

# Future Expansion

Future architecture may include:

-   agent governance system
-   multi-agent coordination
-   AI service marketplace
-   automated business operations

The architecture should remain flexible enough to support these future
capabilities.

------------------------------------------------------------------------

# Production Deployment Architecture

The production runtime is consolidated on the private personal-projects ARM64
EC2 host. A shared internet-facing ALB terminates TLS and applies AWS WAF, then
sends `helm-os.ai`, `www.helm-os.ai`, `app.helm-os.ai`, and `api.helm-os.ai`
traffic to Apache on port 8080. Apache routes the marketing
and app hosts to the loopback-bound static web container, where Nginx selects a
separate document root by Host header, and proxies `/api/v1` to FastAPI before
broader `/api` traffic to Node. The former root-host `/app/` path redirects to
the canonical app subdomain.

Docker Compose preserves four service boundaries: immutable marketing site,
Node API, Agent Gateway, and LiteLLM. Node and FastAPI communicate over a private
Compose network; LiteLLM has no host binding. Node and FastAPI also join the existing internal
`personal-projects-postgresql` network and connect to `postgres:5432`. All
current application and gateway model tables use the explicit `helmos` schema;
the restored unprefixed `public` gateway tables are historical and are not used
by the runtime.

Knowledge-base files use a protected directory under
`/srv/apps/helmos/data`, which is included in off-host backups. Redis is omitted
until runtime evidence demonstrates a real dependency. The existing marketing
source formerly synchronized to S3 is built into a non-root, read-only ARM64
Nginx image. S3/CloudFront cutover or retirement remains a live infrastructure
action outside the repository release.

Releases are immutable ECR image digests tied to a clean full Git commit. The
host validates a secret-free manifest and checksums under an exclusive lock,
takes a pre-migration logical backup, runs one-shot Prisma migrations, waits for
dependency-aware readiness, tests both loopback and public routes, and changes
the `current` symlink only after success. Application rollback selects an older
digest manifest; it never claims to reverse database migrations.

All four containers send stdout/stderr through Docker's `awslogs` driver to the
configurable, infrastructure-owned `/personal-projects/helmos` log group. Shared
infrastructure retains it for seven days; the HelmOS policy grants the host role
only stream creation and event write actions. Runtime credentials and provider keys are held in exact
root-owned `0600` env files beneath `/srv/apps/helmos/secrets`, never in releases.

Idea Foundry scheduling is host-owned in production: systemd invokes the
existing one-shot schedule pass under `flock` with a bounded runtime. The
long-lived Node process disables its duplicate schedule loop when this external
mode is active.

See [deployment_guide.md](/Users/ralfe/Dev/HelmOS/docs/deployment_guide.md) and
[agentic_layer_architecture.puml](/Users/ralfe/Dev/HelmOS/docs/agentic_layer_architecture.puml)
for the operational contract and package diagram.
