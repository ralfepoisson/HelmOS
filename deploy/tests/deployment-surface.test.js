const assert = require("node:assert/strict");
const { execFileSync } = require("node:child_process");
const fs = require("node:fs");
const os = require("node:os");
const path = require("node:path");
const test = require("node:test");

const ROOT = path.resolve(__dirname, "../..");
const read = (relativePath) => fs.readFileSync(path.join(ROOT, relativePath), "utf8");

test("compose defines the hardened four-service topology with CloudWatch logging", () => {
  const composePath = path.join(ROOT, "deploy/compose.yaml");
  const digest = `sha256:${"a".repeat(64)}`;
  const tempRoot = fs.mkdtempSync(path.join(os.tmpdir(), "helmos-compose-test-"));
  const secretRoot = path.join(tempRoot, "secrets");
  fs.mkdirSync(secretRoot);
  for (const name of ["node-api.env", "agent-gateway.env", "litellm.env"]) {
    fs.writeFileSync(path.join(secretRoot, name), "TEST_ONLY=1\n", { mode: 0o600 });
  }
  const env = {
    ...process.env,
    NODE_API_IMAGE: `example.invalid/node@${digest}`,
    AGENT_GATEWAY_IMAGE: `example.invalid/gateway@${digest}`,
    LITELLM_IMAGE: `example.invalid/litellm@${digest}`,
    MARKETING_SITE_IMAGE: `example.invalid/marketing@${digest}`,
    HELMOS_SECRET_ROOT: secretRoot,
    HELMOS_DATA_ROOT: path.join(tempRoot, "data"),
    HELMOS_AWSLOGS_GROUP: "/personal-projects/helmos",
    HELMOS_AWS_REGION: "eu-west-1",
  };
  const output = execFileSync(
    "docker",
    ["compose", "-f", composePath, "config", "--services"],
    {
      encoding: "utf8",
      env,
    },
  );

  assert.deepEqual(output.trim().split("\n").sort(), [
    "agent-gateway",
    "litellm",
    "marketing-site",
    "node-api",
  ]);
  const compose = read("deploy/compose.yaml");
  assert.doesNotMatch(compose, /^\s{2}redis:/m);
  assert.match(compose, /personal-projects-postgresql:\s*\n\s+external: true/);
  assert.match(compose, /127\.0\.0\.1:3001:3001/);
  assert.match(compose, /127\.0\.0\.1:8000:8000/);
  assert.match(compose, /127\.0\.0\.1:8081:8080/);
  assert.doesNotMatch(compose, /4000:4000/);
  assert.match(compose, /HELMOS_AWSLOGS_GROUP:-\/personal-projects\/helmos/);
  const rendered = execFileSync("docker", ["compose", "-f", composePath, "config"], {
    encoding: "utf8",
    env,
  });
  // Four services plus the rendered x-service-defaults extension carry these values.
  assert.equal((rendered.match(/no-new-privileges:true/g) || []).length, 5);
  assert.equal((rendered.match(/restart: unless-stopped/g) || []).length, 5);
  assert.equal((rendered.match(/init: true/g) || []).length, 5);
  assert.equal((rendered.match(/driver: awslogs/g) || []).length, 5);
  assert.equal((rendered.match(/awslogs-group: \/personal-projects\/helmos/g) || []).length, 5);
  assert.equal((rendered.match(/awslogs-region: eu-west-1/g) || []).length, 5);
  assert.doesNotMatch(rendered, /awslogs-create-group: "?true"?/);
  fs.rmSync(tempRoot, { recursive: true, force: true });
});

test("compose documents a secret-free operator environment contract", () => {
  const example = read("deploy/compose.env.example");
  for (const required of [
    "NODE_API_IMAGE=",
    "AGENT_GATEWAY_IMAGE=",
    "LITELLM_IMAGE=",
    "MARKETING_SITE_IMAGE=",
    "HELMOS_DATA_ROOT=",
    "HELMOS_SECRET_ROOT=",
    "HELMOS_AWSLOGS_GROUP=",
    "HELMOS_AWS_REGION=",
  ]) {
    assert.ok(example.includes(required), `missing Compose environment key: ${required}`);
  }
  assert.doesNotMatch(example, /password|token|api[_-]?key|credential/i);
  assert.equal((example.match(/@sha256:[0-9a-f]{64}/g) || []).length, 4);
});

test("Apache sends FastAPI paths before the broad Node route", () => {
  const apache = read("deploy/apache/helmos.conf");
  const fastApi = apache.indexOf("ProxyPass /api/v1/");
  const nodeApi = apache.indexOf("ProxyPass /api/ http://");
  assert.ok(fastApi >= 0 && nodeApi > fastApi);
  assert.match(apache, /ServerName api\.helm-os\.ai/);
  assert.match(apache, /RequestHeader set X-Forwarded-Proto/);
  assert.match(apache, /ProxyPass \/api\/v1\/ http:\/\/127\.0\.0\.1:8000\/api\/v1\//);
  assert.match(apache, /ProxyPass \/api\/ http:\/\/127\.0\.0\.1:3001\/api\//);
  assert.match(apache, /upgrade=websocket/);
  assert.match(apache, /flushpackets=on/);
  assert.match(apache, /ServerName helm-os\.ai/);
  assert.match(apache, /ServerAlias www\.helm-os\.ai/);
  assert.match(apache, /ProxyPass \/ http:\/\/127\.0\.0\.1:8081\//);
  assert.match(apache, /ServerName app\.helm-os\.ai/);
});

test("marketing container serves the site and app on separate hosts", () => {
  const nginx = read("cicd/build/marketing-site.nginx.conf");
  const dockerfile = read("cicd/build/Dockerfile.marketing-site");

  assert.match(nginx, /server_name helm-os\.ai www\.helm-os\.ai helmos\.localhost/);
  assert.match(nginx, /server_name app\.helm-os\.ai app\.localhost/);
  assert.match(nginx, /return 308 https:\/\/app\.helm-os\.ai\//);
  assert.match(nginx, /location = \/app\/\s*{\s*return 308 https:\/\/app\.helm-os\.ai\/;\s*}/s);
  assert.match(nginx, /return 308 https:\/\/app\.helm-os\.ai\/\$1\$is_args\$args/);
  assert.match(nginx, /location \/app\/\s*{\s*try_files \$uri \$uri\/ @legacy_app/s);
  assert.match(nginx, /location @legacy_app/);
  assert.match(nginx, /root \/usr\/share\/nginx\/html\/app/);
  assert.match(nginx, /try_files \$uri \$uri\/ \/index\.html/);
  assert.match(dockerfile, /--base-href \/(?:\s|\\)/);
  assert.match(
    dockerfile,
    /authServiceApplicationId: '04adc1d7-7475-4b28-67b2-63e24308a786'/,
  );
  assert.match(dockerfile, /appBaseUrl: 'https:\/\/app\.helm-os\.ai\/'/);
});

test("Idea Foundry timer is persistent and its one-shot is locked and bounded", () => {
  const service = read("deploy/systemd/helmos-idea-foundry.service");
  const timer = read("deploy/systemd/helmos-idea-foundry.timer");
  assert.match(service, /Type=oneshot/);
  assert.match(service, /flock --nonblock/);
  assert.match(service, /timeout --signal=TERM/);
  assert.match(service, /45m/);
  assert.match(read("deploy/bin/run-idea-foundry"), /idea-foundry:pipeline:schedule:run/);
  assert.match(timer, /OnCalendar=\*-\*-\* \*:0\/5:00/);
  assert.match(timer, /Persistent=true/);
});

test("host deployment and rollback scripts are syntactically valid and enforce release safety", () => {
  for (const script of [
    "deploy/bin/deploy-release",
    "deploy/bin/rollback-release",
    "deploy/bin/bootstrap-db-roles",
    "deploy/bin/validate-secret-files",
  ]) {
    execFileSync("bash", ["-n", path.join(ROOT, script)]);
  }

  const deploy = read("deploy/bin/deploy-release");
  for (const required of [
    "flock --nonblock",
    "sha256sum --check",
    "prisma migrate status",
    "prisma migrate deploy",
    "pg_dump",
    "docker compose",
    "inspect --format",
    "curl",
    "ln -sfn",
    "deployments",
    "rollback-release",
    "release-manifest.json",
    "deploy/compose.yaml",
    "find deploy -type f ! -path 'deploy/aws/*'",
    "MARKETING_SITE_IMAGE",
    "probe_marketing http://127.0.0.1:8081/healthz",
    "probe_marketing \"$PUBLIC_MARKETING_READY_URL\"",
    "probe_app http://127.0.0.1:8081/healthz app.helm-os.ai",
    "probe_app \"$PUBLIC_APP_READY_URL\"",
    "validate-secret-files",
  ]) {
    assert.ok(deploy.includes(required), `missing deploy safeguard: ${required}`);
  }
  assert.match(deploy, /@sha256:\[0-9a-fA-F\]\{64\}/);
  assert.match(deploy, /DATABASE ROLLBACK IS NOT AUTOMATIC/);
  assert.match(deploy, /if \(\.dirty \| type\) == "boolean" then \.dirty/);
  assert.match(deploy, /\.service == \$service/);
  assert.match(deploy, /probe_ready "\$PUBLIC_READY_URL" helmos-node-api/);
  const secretValidator = read("deploy/bin/validate-secret-files");
  assert.match(secretValidator, /"\$mode" = 600/);
  assert.match(secretValidator, /stat -c '%U'/);
  assert.match(secretValidator, /! -L/);

  const rollback = read("deploy/bin/rollback-release");
  assert.match(rollback, /database migrations are not reversed/i);
  assert.match(rollback, /deploy-release/);
  assert.match(deploy, /HELMOS_ROLLBACK_MODE[\s\S]*Prisma migrations are not reversed or replayed/);
});

test("database bootstrap separates migration, Node, and gateway privileges", () => {
  const sql = read("deploy/sql/bootstrap-app-roles.sql");
  assert.match(sql, /helmos_migrator_access/);
  assert.match(sql, /helmos_node_access/);
  assert.match(sql, /helmos_gateway_access/);
  assert.match(sql, /REVOKE CREATE ON SCHEMA public FROM PUBLIC/);
  assert.match(sql, /gateway_agent_runs/);
  assert.match(sql, /helmos_node_access TO helmos_node WITH INHERIT TRUE, SET FALSE/);
  assert.match(sql, /GRANT USAGE ON SCHEMA helmos TO helmos_node_access/);
  assert.doesNotMatch(sql, /GRANT (?:USAGE, )?CREATE ON SCHEMA helmos TO helmos_node_access/);
  assert.match(
    read("prisma/migrations/20260721040000_add_idea_foundry_pipeline_schedules/migration.sql"),
    /CREATE TABLE IF NOT EXISTS "idea_foundry_pipeline_schedules"/,
  );
  assert.doesNotMatch(
    read("src/backend/app/services/idea-foundry-pipeline-schedule.service.js"),
    /CREATE (?:TABLE|INDEX)/,
  );
  assert.doesNotMatch(sql, /PASSWORD\s+'/i);
});
