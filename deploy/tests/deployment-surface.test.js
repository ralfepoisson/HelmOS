const assert = require("node:assert/strict");
const { execFileSync } = require("node:child_process");
const fs = require("node:fs");
const os = require("node:os");
const path = require("node:path");
const test = require("node:test");

const ROOT = path.resolve(__dirname, "../..");
const read = (relativePath) => fs.readFileSync(path.join(ROOT, relativePath), "utf8");

test("compose defines the hardened three-service topology", () => {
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
    HELMOS_SECRET_ROOT: secretRoot,
    HELMOS_DATA_ROOT: path.join(tempRoot, "data"),
  };
  const output = execFileSync(
    "docker",
    ["compose", "-f", composePath, "config", "--services"],
    {
      encoding: "utf8",
      env,
    },
  );

  assert.deepEqual(output.trim().split("\n").sort(), ["agent-gateway", "litellm", "node-api"]);
  const compose = read("deploy/compose.yaml");
  assert.doesNotMatch(compose, /^\s{2}redis:/m);
  assert.match(compose, /personal-projects-postgresql:\s*\n\s+external: true/);
  assert.match(compose, /127\.0\.0\.1:3001:3001/);
  assert.match(compose, /127\.0\.0\.1:8000:8000/);
  assert.doesNotMatch(compose, /4000:4000/);
  const rendered = execFileSync("docker", ["compose", "-f", composePath, "config"], {
    encoding: "utf8",
    env,
  });
  // Three services plus the rendered x-service-defaults extension carry these values.
  assert.equal((rendered.match(/no-new-privileges:true/g) || []).length, 4);
  assert.equal((rendered.match(/restart: unless-stopped/g) || []).length, 4);
  assert.equal((rendered.match(/init: true/g) || []).length, 4);
  assert.equal((rendered.match(/max-size: 10m/g) || []).length, 4);
  fs.rmSync(tempRoot, { recursive: true, force: true });
});

test("compose documents a secret-free operator environment contract", () => {
  const example = read("deploy/compose.env.example");
  for (const required of [
    "NODE_API_IMAGE=",
    "AGENT_GATEWAY_IMAGE=",
    "LITELLM_IMAGE=",
    "HELMOS_DATA_ROOT=",
    "HELMOS_SECRET_ROOT=",
  ]) {
    assert.ok(example.includes(required), `missing Compose environment key: ${required}`);
  }
  assert.doesNotMatch(example, /password|token|api[_-]?key|credential/i);
  assert.equal((example.match(/@sha256:[0-9a-f]{64}/g) || []).length, 3);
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
  ]) {
    assert.ok(deploy.includes(required), `missing deploy safeguard: ${required}`);
  }
  assert.match(deploy, /@sha256:\[0-9a-fA-F\]\{64\}/);
  assert.match(deploy, /DATABASE ROLLBACK IS NOT AUTOMATIC/);
  assert.match(deploy, /if \(\.dirty \| type\) == "boolean" then \.dirty/);
  assert.match(deploy, /\.service == \$service/);
  assert.match(deploy, /probe_ready "\$PUBLIC_READY_URL" helmos-node-api/);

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
