const express = require("express");

const { createApiRouter } = require("./api/router");
const { errorHandler } = require("./api/error-handler");
const { buildRequestLogger } = require("./api/request-log-middleware");
const { createAgentGatewayClient } = require("./services/agent-gateway-client");
const { createIdeaFoundryPipelineRuntime } = require("./services/idea-foundry-pipeline.service");
const { createIdeaFoundryPipelineScheduleRuntime } = require("./services/idea-foundry-pipeline-schedule.service");
const { getKnowledgeBaseConfig } = require("./services/knowledge-base.config");
const { createKnowledgeBaseProcessingRuntime } = require("./services/knowledge-base-processing.service");
const { createFileStorageService } = require("./services/knowledge-base-storage.service");
const { ensureIdeaFoundryScaffolding } = require("./services/idea-foundry-bootstrap.service");
const { createProspectingRuntime } = require("./services/prospecting-runtime.service");
const { createReadinessService } = require("./services/readiness.service");
const { ensureSupportScaffolding } = require("./services/support-bootstrap.service");

function getAllowedOrigins() {
  const configuredOrigins = (process.env.CORS_ALLOWED_ORIGINS ?? "")
    .split(",")
    .map((origin) => origin.trim())
    .filter(Boolean);

  return new Set(configuredOrigins);
}

function isAllowedOrigin(origin, allowedOrigins = getAllowedOrigins()) {
  if (typeof origin !== "string" || origin.length === 0) {
    return false;
  }

  if (allowedOrigins.has(origin)) {
    return true;
  }

  try {
    const { hostname } = new URL(origin);
    return hostname === "localhost" || hostname === "127.0.0.1";
  } catch {
    return false;
  }
}

function createApp({
  prisma,
  agentGatewayClient,
  ideaFoundryPipelineExecutor,
  ideaFoundryPipelineRuntime,
  ideaFoundryPipelineScheduleRuntime,
}) {
  const app = express();
  const allowedOrigins = getAllowedOrigins();
  const knowledgeBaseConfig = getKnowledgeBaseConfig();
  const storageService = createFileStorageService(knowledgeBaseConfig);
  const knowledgeBaseRuntime = createKnowledgeBaseProcessingRuntime({
    prisma,
    storageService,
    config: knowledgeBaseConfig,
  });
  const gatewayClient =
    agentGatewayClient ??
    createAgentGatewayClient({
      baseUrl: process.env.AGENT_GATEWAY_BASE_URL || "http://127.0.0.1:8000/api/v1",
      prisma,
    });
  const prospectingRuntime = createProspectingRuntime({
    prisma,
    agentGatewayClient: gatewayClient,
  });
  const pipelineRuntime =
    ideaFoundryPipelineRuntime ??
    createIdeaFoundryPipelineRuntime({
      executor: ideaFoundryPipelineExecutor,
    });
  const pipelineScheduleRuntime =
    ideaFoundryPipelineScheduleRuntime ??
    createIdeaFoundryPipelineScheduleRuntime({
      prisma,
      agentGatewayClient: gatewayClient,
      pipelineRuntime,
    });
  const readinessService = createReadinessService({
    prisma,
    agentGatewayClient: gatewayClient,
  });

  ensureSupportScaffolding(prisma).catch((error) => {
    process.stderr.write(`Support scaffolding bootstrap failed: ${error.message}\n`);
  });
  ensureIdeaFoundryScaffolding(prisma).catch((error) => {
    process.stderr.write(`Idea Foundry scaffolding bootstrap failed: ${error.message}\n`);
  });

  app.disable("x-powered-by");
  app.use((req, res, next) => {
    const origin = req.headers.origin;

    if (isAllowedOrigin(origin, allowedOrigins)) {
      res.setHeader("Access-Control-Allow-Origin", origin);
      res.setHeader("Vary", "Origin");
      res.setHeader("Access-Control-Allow-Methods", "GET,POST,PUT,PATCH,DELETE,OPTIONS");
      res.setHeader("Access-Control-Allow-Headers", "Content-Type, Authorization");
    }

    if (req.method === "OPTIONS") {
      return res.status(204).send();
    }

    next();
  });
  app.use(express.json({ limit: "30mb" }));
  app.use(buildRequestLogger({ prisma }));

  app.use(
    "/api",
    createApiRouter({
      prisma,
      agentGatewayClient: gatewayClient,
      knowledgeBaseRuntime,
      storageService,
      ideaFoundryPipelineExecutor,
      ideaFoundryPipelineRuntime: pipelineRuntime,
      readinessService,
    }),
  );

  app.use((req, res) => {
    res.status(404).json({
      error: `Route not found: ${req.method} ${req.originalUrl}`,
    });
  });

  app.use(errorHandler);

  app.locals.knowledgeBaseRuntime = knowledgeBaseRuntime;
  app.locals.prospectingRuntime = prospectingRuntime;
  app.locals.storageService = storageService;
  app.locals.ideaFoundryPipelineRuntime = pipelineRuntime;
  app.locals.ideaFoundryPipelineScheduleRuntime = pipelineScheduleRuntime;
  app.locals.readinessService = readinessService;

  return app;
}

module.exports = {
  createApp,
  getAllowedOrigins,
  isAllowedOrigin,
};
