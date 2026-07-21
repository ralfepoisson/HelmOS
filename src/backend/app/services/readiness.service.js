async function runCheck(check) {
  try {
    await check();
    return "ok";
  } catch {
    return "failed";
  }
}

function createReadinessService({ prisma, agentGatewayClient }) {
  return {
    async check() {
      const [postgres, agentGateway] = await Promise.all([
        runCheck(async () => {
          if (typeof prisma?.$queryRawUnsafe !== "function") {
            throw new Error("PostgreSQL client is unavailable");
          }
          await prisma.$queryRawUnsafe("SELECT 1 AS ready");
        }),
        runCheck(async () => {
          if (typeof agentGatewayClient?.healthCheck !== "function") {
            throw new Error("Agent gateway client is unavailable");
          }
          const response = await agentGatewayClient.healthCheck();
          if (response?.status !== "ok") {
            throw new Error("Agent gateway is unhealthy");
          }
        }),
      ]);
      const checks = { postgres, agentGateway };
      return {
        service: "helmos-node-api",
        status: Object.values(checks).every((status) => status === "ok") ? "ready" : "not_ready",
        checks,
      };
    },
  };
}

module.exports = {
  createReadinessService,
};
