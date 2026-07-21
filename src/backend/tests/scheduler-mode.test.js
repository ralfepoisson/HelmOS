const test = require("node:test");
const assert = require("node:assert/strict");

const { shouldStartIdeaFoundryScheduleRuntime } = require("../app/config/env");

test("production defaults to external Idea Foundry schedule ownership", () => {
  assert.equal(shouldStartIdeaFoundryScheduleRuntime({ NODE_ENV: "production" }), false);
});

test("local development defaults to in-process Idea Foundry scheduling", () => {
  assert.equal(shouldStartIdeaFoundryScheduleRuntime({ NODE_ENV: "development" }), true);
});

test("explicit scheduler mode overrides the environment default", () => {
  assert.equal(
    shouldStartIdeaFoundryScheduleRuntime({
      NODE_ENV: "production",
      HELMOS_IDEA_FOUNDRY_SCHEDULER_MODE: "in_process",
    }),
    true,
  );
  assert.equal(
    shouldStartIdeaFoundryScheduleRuntime({
      NODE_ENV: "development",
      HELMOS_IDEA_FOUNDRY_SCHEDULER_MODE: "external",
    }),
    false,
  );
});

test("unknown scheduler modes fail closed", () => {
  assert.throws(
    () => shouldStartIdeaFoundryScheduleRuntime({ HELMOS_IDEA_FOUNDRY_SCHEDULER_MODE: "both" }),
    /HELMOS_IDEA_FOUNDRY_SCHEDULER_MODE/,
  );
});
