const assert = require("node:assert/strict");
const test = require("node:test");

const express = require("express");

const { createOwnedTestRequest } = require("./helpers/owned-test-request");

test("API test requests own an IPv4 ephemeral listener through response completion", async () => {
  const app = express();
  app.get("/probe", (_request, response) => response.json({ ok: true }));

  const ownedRequest = await createOwnedTestRequest(app);
  const address = ownedRequest.address();

  assert.equal(address.address, "127.0.0.1");
  assert.equal(address.family, "IPv4");
  assert.ok(address.port > 0);

  const response = await ownedRequest.get("/probe");

  assert.equal(response.status, 200);
  assert.deepEqual(response.body, { ok: true });
  assert.equal(ownedRequest.address(), null);
});
