const test = require("node:test");
const assert = require("node:assert/strict");

const {
  buildDefaultProspectingSnapshot,
  ensureIdeaFoundryScaffolding,
  isProspectingSnapshotHealthy,
} = require("../app/services/idea-foundry-bootstrap.service");

function createPrismaDouble({
  users = [],
  agentDefinitions = [],
  promptConfigs = [],
  prospectingConfigurations = [],
} = {}) {
  return {
    user: {
      async findMany({ where }) {
        return users
          .filter(
            (user) =>
              user.appRole === where.appRole &&
              user.isActive === where.isActive &&
              (!where.id || user.id === where.id),
          )
          .map((user) => ({ id: user.id }));
      },
    },
    agentDefinition: {
      async findUnique({ where }) {
        return agentDefinitions.find((entry) => entry.key === where.key) ?? null;
      },
      async create({ data }) {
        const created = {
          id: `agent-${agentDefinitions.length + 1}`,
          ...data,
        };
        agentDefinitions.push(created);
        return created;
      },
      async update({ where, data }) {
        const index = agentDefinitions.findIndex((entry) => entry.id === where.id);
        agentDefinitions[index] = {
          ...agentDefinitions[index],
          ...data,
        };
        return agentDefinitions[index];
      },
    },
    promptConfig: {
      async findFirst({ where }) {
        return promptConfigs
          .filter((entry) => entry.key === where.key)
          .sort((left, right) => Number(right.active) - Number(left.active))[0] ?? null;
      },
      async create({ data }) {
        const created = {
          id: `prompt-${promptConfigs.length + 1}`,
          ...data,
        };
        promptConfigs.push(created);
        return created;
      },
      async updateMany({ where, data }) {
        let count = 0;
        for (const entry of promptConfigs) {
          if (entry.key === where.key && entry.active === where.active) {
            Object.assign(entry, data);
            count += 1;
          }
        }
        return { count };
      },
      async update({ where, data }) {
        const index = promptConfigs.findIndex((entry) => entry.id === where.id);
        promptConfigs[index] = {
          ...promptConfigs[index],
          ...data,
        };
        return promptConfigs[index];
      },
    },
    prospectingConfiguration: {
      async findUnique({ where }) {
        return prospectingConfigurations.find((entry) => entry.ownerUserId === where.ownerUserId) ?? null;
      },
      async upsert({ where, create }) {
        const existing = prospectingConfigurations.find((entry) => entry.ownerUserId === where.ownerUserId);
        if (existing) {
          return existing;
        }

        const created = {
          id: `prospecting-${prospectingConfigurations.length + 1}`,
          ...create,
        };
        prospectingConfigurations.push(created);
        return created;
      },
      async update({ where, data }) {
        const index = prospectingConfigurations.findIndex((entry) => entry.ownerUserId === where.ownerUserId);
        prospectingConfigurations[index] = {
          ...prospectingConfigurations[index],
          ...data,
        };
        return prospectingConfigurations[index];
      },
    },
  };
}

test("isProspectingSnapshotHealthy rejects empty snapshots and accepts scaffolded defaults", () => {
  assert.equal(isProspectingSnapshotHealthy({}), false);
  assert.equal(isProspectingSnapshotHealthy(buildDefaultProspectingSnapshot()), true);
});

test("ensureIdeaFoundryScaffolding repairs stale prompt configs and empty prospecting state for the targeted admin", async () => {
  const agentDefinitions = [
    {
      id: "agent-1",
      key: "prospecting",
      name: "Old Prospecting Agent",
      version: "0.0.1",
      description: "stale",
      allowedTools: [],
      defaultModel: "old-model",
      active: false,
    },
  ];
  const promptConfigs = [
    {
      id: "prompt-1",
      key: "proto-idea.default",
      version: "0.0.1",
      promptTemplate: "{prompt}",
      configJson: {
        system_prompt: "Old prompt",
      },
      active: true,
    },
  ];
  const prospectingConfigurations = [
    {
      id: "pc-1",
      ownerUserId: "admin-1",
      agentState: "",
      latestRunStatus: "",
      latestGatewayRunId: null,
      lastRunAt: null,
      nextRunAt: null,
      uiSnapshotJson: {},
      latestReviewJson: null,
      lastResultRecords: null,
    },
    {
      id: "pc-2",
      ownerUserId: "admin-2",
      agentState: "active",
      latestRunStatus: "idle",
      latestGatewayRunId: null,
      lastRunAt: null,
      nextRunAt: new Date("2026-05-24T01:00:00.000Z"),
      uiSnapshotJson: buildDefaultProspectingSnapshot(),
      latestReviewJson: null,
      lastResultRecords: null,
    },
  ];
  const prisma = createPrismaDouble({
    users: [
      { id: "admin-1", appRole: "ADMIN", isActive: true },
      { id: "admin-2", appRole: "ADMIN", isActive: true },
    ],
    agentDefinitions,
    promptConfigs,
    prospectingConfigurations,
  });

  await ensureIdeaFoundryScaffolding(prisma, { ownerUserId: "admin-1" });

  const repairedPromptConfig = promptConfigs.find((entry) => entry.key === "proto-idea.default");
  assert.equal(repairedPromptConfig.active, true);
  assert.match(repairedPromptConfig.configJson.system_prompt, /Proto-Idea Agent/);
  assert.match(repairedPromptConfig.configJson.promptSections.outputFormat, /"proto_ideas"/);

  const repairedAdmin = prospectingConfigurations.find((entry) => entry.ownerUserId === "admin-1");
  assert.equal(repairedAdmin.agentState, "active");
  assert.equal(repairedAdmin.latestRunStatus, "idle");
  assert.equal(isProspectingSnapshotHealthy(repairedAdmin.uiSnapshotJson), true);
  assert.ok(repairedAdmin.nextRunAt instanceof Date);

  const untouchedAdmin = prospectingConfigurations.find((entry) => entry.ownerUserId === "admin-2");
  assert.equal(untouchedAdmin.nextRunAt.toISOString(), "2026-05-24T01:00:00.000Z");

  const prospectingAgent = agentDefinitions.find((entry) => entry.key === "prospecting");
  assert.deepEqual(prospectingAgent.allowedTools, ["web_search"]);
  assert.equal(prospectingAgent.active, true);
});
