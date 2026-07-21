const DEFAULT_PORT = 3001;
const DEFAULT_HOST = "0.0.0.0";

function shouldStartIdeaFoundryScheduleRuntime(environment = process.env) {
  const configuredMode = environment.HELMOS_IDEA_FOUNDRY_SCHEDULER_MODE?.trim().toLowerCase();
  const mode = configuredMode || (environment.NODE_ENV === "production" ? "external" : "in_process");

  if (!new Set(["external", "in_process"]).has(mode)) {
    throw new Error(
      "HELMOS_IDEA_FOUNDRY_SCHEDULER_MODE must be either 'external' or 'in_process'",
    );
  }

  return mode === "in_process";
}

function parsePort(value) {
  const parsed = Number.parseInt(value ?? `${DEFAULT_PORT}`, 10);

  if (Number.isNaN(parsed) || parsed <= 0) {
    return DEFAULT_PORT;
  }

  return parsed;
}

const env = {
  nodeEnv: process.env.NODE_ENV ?? "development",
  host: process.env.HOST ?? DEFAULT_HOST,
  port: parsePort(process.env.PORT),
  agentGatewayBaseUrl: process.env.AGENT_GATEWAY_BASE_URL?.trim() || null,
};

module.exports = {
  env,
  shouldStartIdeaFoundryScheduleRuntime,
};
