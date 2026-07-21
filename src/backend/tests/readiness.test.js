const test = require("node:test");
const assert = require("node:assert/strict");

const request = require("supertest");

const { createApp } = require("../app/create-app");

test("GET /api/health is a dependency-independent liveness probe", async () => {
  const app = createApp({
    prisma: { $queryRawUnsafe: async () => { throw new Error("database unavailable"); } },
    agentGatewayClient: { healthCheck: async () => { throw new Error("gateway unavailable"); } },
  });

  const response = await request(app).get("/api/health");

  assert.equal(response.statusCode, 200);
  assert.deepEqual(response.body, { status: "ok" });
});

test("GET /api/ready reports ready only when PostgreSQL and the gateway respond", async () => {
  const calls = [];
  const app = createApp({
    prisma: {
      $queryRawUnsafe: async (query) => {
        calls.push(query);
        return [{ ready: 1 }];
      },
    },
    agentGatewayClient: {
      healthCheck: async () => ({ status: "ok" }),
    },
  });

  const response = await request(app).get("/api/ready");

  assert.equal(response.statusCode, 200);
  assert.deepEqual(response.body, {
    service: "helmos-node-api",
    status: "ready",
    checks: {
      postgres: "ok",
      agentGateway: "ok",
    },
  });
  assert.deepEqual(calls, ["SELECT 1 AS ready"]);
});

test("GET /api/ready fails closed without exposing dependency error details", async () => {
  const app = createApp({
    prisma: { $queryRawUnsafe: async () => { throw new Error("secret database detail"); } },
    agentGatewayClient: { healthCheck: async () => ({ status: "ok" }) },
  });

  const response = await request(app).get("/api/ready");

  assert.equal(response.statusCode, 503);
  assert.deepEqual(response.body, {
    service: "helmos-node-api",
    status: "not_ready",
    checks: {
      postgres: "failed",
      agentGateway: "ok",
    },
  });
  assert.equal(JSON.stringify(response.body).includes("secret database detail"), false);
});
