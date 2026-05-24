const fs = require("node:fs");
const path = require("node:path");

const DEFAULT_PROMPT_VERSION = "0.1.0";
const DEFAULT_PROMPT_TEMPLATE = "{prompt}";
const DEFAULT_PROSPECTING_NEXT_RUN_DELAY_MS = 60 * 60 * 1000;

const PROSPECTING_AGENT_IDENTITY_PATH = path.resolve(
  __dirname,
  "../../../../docs/agents/prospecting_agent.md",
);
const PROTO_IDEA_AGENT_IDENTITY_PATH = path.resolve(
  __dirname,
  "../../../../docs/agents/proto-idea_agent.md",
);
const IDEA_REFINEMENT_AGENT_IDENTITY_PATH = path.resolve(
  __dirname,
  "../../../../docs/agents/idea_refinement_agent.md",
);
const IDEA_EVALUATION_AGENT_IDENTITY_PATH = path.resolve(
  __dirname,
  "../../../../docs/agents/idea_evaluation_agent.md",
);

const STATUS_OUTPUT = Object.freeze({
  label: "Strong",
  tone: "success",
  agent_confidence: "high",
  explanation: "",
});

const PROSPECTING_OUTPUT_FORMAT = Object.freeze({
  reply_to_user: { content: "" },
  strategy_review_overview: {
    assessment: {
      label: "",
      reason: "",
      next_best_action: "",
    },
  },
  current_strategy_assessment: {
    summary: "",
    observed_strengths: [""],
    observed_weaknesses: [""],
    notable_gaps: [""],
    status: {
      label: "",
      tone: "",
      agent_confidence: "",
      explanation: "",
    },
  },
  recommended_strategy_update: {
    prospecting_objective: {
      objective_name: "",
      description: "",
      target_domain: "",
      include_themes: [""],
      exclude_themes: [""],
    },
    search_strategy: {
      summary: "",
      strategy_patterns: [
        {
          key: "",
          label: "",
          enabled: true,
          priority: "high",
          rationale: "",
        },
      ],
      steering_hypothesis: "",
    },
    search_themes: [
      {
        label: "",
        status: "active",
        priority: "high",
        rationale: "",
      },
    ],
    source_mix: [
      {
        label: "",
        enabled: true,
        expected_signal_type: "",
        rationale: "",
        review_frequency: "",
      },
    ],
    query_families: [
      {
        title: "",
        intent: "",
        representative_queries: [""],
        theme_link: "",
        source_applicability: [""],
        status: "active",
        rationale: "",
      },
    ],
    signal_quality_criteria: [
      {
        title: "",
        description: "",
        enabled: true,
        strictness: "high",
        rationale: "",
      },
    ],
    scan_policy: {
      run_mode: "scheduled",
      cadence: "",
      max_results_per_run: 0,
      promotion_threshold: "",
      geographic_scope: [""],
      language_scope: [""],
      guardrails: [""],
    },
  },
  proposed_changes: [
    {
      change_type: "",
      target: "",
      summary: "",
      reason: "",
      expected_effect: "",
      risk: "",
    },
  ],
  review_flags: [
    {
      severity: "low",
      area: "",
      message: "",
      recommended_operator_action: "",
    },
  ],
});

const PROTO_IDEA_OUTPUT_FORMAT = Object.freeze({
  reply_to_user: { content: "" },
  source_analysis: {
    source_id: "",
    source_type: "",
    source_title: "",
    summary: "",
    primary_signals: [""],
    observed_problems_or_needs: [""],
    inferred_patterns: [""],
    overall_signal_strength: { ...STATUS_OUTPUT },
  },
  proto_idea_overview: {
    extraction_readiness: {
      label: "",
      reason: "",
      next_best_action: "",
    },
    extraction_notes: "",
  },
  proto_ideas: [
    {
      proto_idea_id: "",
      title: "",
      source_grounding: {
        explicit_signals: [""],
        inferred_from_source: [""],
      },
      problem_statement: "",
      target_customer: "",
      opportunity_hypothesis: "",
      why_it_matters: "",
      opportunity_type: "",
      assumptions: [""],
      open_questions: [""],
      status: {
        label: "Promising",
        tone: "success",
        agent_confidence: "medium",
        explanation: "",
      },
      ui_hints: {
        highlight: false,
        needs_attention: false,
      },
    },
  ],
  deduplication_notes: {
    potential_overlap_detected: false,
    explanation: "",
  },
});

const IDEA_REFINEMENT_OUTPUT_FORMAT = Object.freeze({
  reply_to_user: { content: "" },
  refinement_overview: {
    improvement_summary: "",
    key_changes: [""],
    applied_reasoning_summary: "",
  },
  problem_statement: {
    content: "",
    status: { ...STATUS_OUTPUT },
  },
  target_customer: {
    content: "",
    status: {
      label: "Needs refinement",
      tone: "warning",
      agent_confidence: "medium",
      explanation: "",
    },
  },
  value_proposition: {
    content: "",
    status: {
      label: "Needs refinement",
      tone: "warning",
      agent_confidence: "medium",
      explanation: "",
    },
  },
  opportunity_concept: {
    content: "",
    status: {
      label: "Draft",
      tone: "info",
      agent_confidence: "medium",
      explanation: "",
    },
  },
  differentiation: {
    content: "",
    status: {
      label: "Draft",
      tone: "info",
      agent_confidence: "medium",
      explanation: "",
    },
  },
  assumptions: {
    items: [""],
  },
  open_questions: {
    items: [""],
  },
  quality_check: {
    coherence: "",
    gaps: [""],
    risks: [""],
  },
});

const IDEA_EVALUATION_OUTPUT_FORMAT = Object.freeze({
  reply_to_user: { content: "" },
  evaluation_overview: {
    decision: {
      label: "",
      tone: "",
      reason: "",
      next_best_action: "",
    },
    readiness: {
      label: "",
      reason: "",
    },
  },
  problem_statement: {
    content: "",
    status: { ...STATUS_OUTPUT },
  },
  target_customer: {
    content: "",
    status: { ...STATUS_OUTPUT },
  },
  value_proposition: {
    content: "",
    status: { ...STATUS_OUTPUT },
  },
  product_service_description: {
    content: "",
    status: { ...STATUS_OUTPUT },
  },
  differentiation: {
    content: "",
    status: { ...STATUS_OUTPUT },
  },
  early_monetization_idea: {
    content: "",
    status: { ...STATUS_OUTPUT },
  },
  tags: {
    industry: [""],
    capability: [""],
    customer_type: [""],
    problem_type: [""],
    solution_pattern: [""],
    business_model: [""],
  },
  evaluation_summary: {
    strongest_aspect: "",
    biggest_risk: "",
    blocking_issue: "",
    recommended_action: "",
    recommended_action_reason: "",
    duplicate_risk: {
      label: "",
      explanation: "",
    },
  },
});

function loadAgentIdentity(identityPath, fallbackTitle) {
  try {
    const identity = fs.readFileSync(identityPath, "utf8").trim();
    if (identity) {
      return identity;
    }
  } catch {}

  return [
    `# ${fallbackTitle}`,
    "",
    "Return valid JSON only.",
  ].join("\n");
}

function stringifyOutputFormat(schema) {
  return JSON.stringify(schema, null, 2);
}

function buildDefaultProspectingSnapshot() {
  return {
    agentState: "active",
    strategyMode: "Focused search",
    lastRun: null,
    nextRun: "Every hour",
    objective: {
      name: "Recurring admin burden in small-business back-office work",
      description: "Find repeated complaint-driven workflow pain that can support opportunity discovery.",
      targetDomain: "Small businesses in the United Kingdom and Ireland",
      searchPosture: "Targeted exploration",
      includeKeywords: "invoicing pain, VAT pain, tax admin pain, admin burden",
      excludeThemes: "consumer finance, enterprise procurement",
      operatorNote: "Prefer sources with repeated operator complaints over generic thought leadership.",
    },
    strategySummary: "Focus on complaint-rich small-business admin workflows with repeated operational friction.",
    steeringHypothesis:
      "Small businesses repeatedly complain about fragmented invoicing and VAT/tax administration workflows.",
    strategyPatterns: [
      {
        id: "complaint-language",
        label: "Complaint language",
        description: "Bias towards first-hand frustration and repeated operational pain.",
        selected: true,
        priority: "High",
      },
      {
        id: "workflow-friction",
        label: "Workflow friction",
        description: "Look for repeated manual coordination, reminders, and compliance overhead.",
        selected: true,
        priority: "High",
      },
      {
        id: "compliance-overhead",
        label: "Compliance overhead",
        description: "Surface recurring tax and VAT admin burden that may indicate unmet tooling needs.",
        selected: true,
        priority: "Medium",
      },
    ],
    themes: [
      {
        id: "recurring-admin-burden",
        label: "Recurring admin burden",
        status: "active",
        priority: "High",
        rationale: "Repeated manual admin work is often a durable source of opportunity signals.",
      },
      {
        id: "fragmented-compliance-workflows",
        label: "Fragmented compliance workflows",
        status: "active",
        priority: "High",
        rationale: "VAT and tax admin pain often shows up as workflow fragmentation and tool sprawl.",
      },
    ],
    sources: [
      {
        id: "reddit-forums",
        label: "Reddit / forums",
        description: "Complaint-rich operator discussions and practitioner communities.",
        enabled: true,
        freshness: "Unknown",
        signalType: "Complaint language",
        noiseProfile: "Unknown",
        reviewFrequency: "Every run",
      },
    ],
    queryFamilies: [
      {
        id: "invoicing-pain",
        title: "Complaint language around invoicing",
        intent: "Find recurring billing and invoice admin pain in small businesses.",
        representativeQueries: [
          "small business invoicing pain reddit",
          "hate sending invoices every month small business",
        ],
        themeLink: "recurring admin burden",
        sourceApplicability: ["Reddit / forums"],
        status: "Active",
        confidence: "Promising",
        expanded: true,
        priorityRank: 1,
      },
      {
        id: "vat-pain",
        title: "VAT and tax admin frustration",
        intent: "Find repeated VAT and tax administration complaints in small businesses.",
        representativeQueries: [
          "VAT reminders every month frustrating",
          "small business tax admin pain forum",
        ],
        themeLink: "fragmented compliance workflows",
        sourceApplicability: ["Reddit / forums"],
        status: "Active",
        confidence: "Promising",
        expanded: true,
        priorityRank: 2,
      },
    ],
    signalRules: [
      {
        id: "repeated-pain",
        title: "Repeated pain over isolated anecdote",
        description: "Promote patterns that recur across multiple sources or repeated operator complaints.",
        enabled: true,
        strictness: "High",
      },
      {
        id: "operator-language",
        title: "Prefer operator-language evidence",
        description: "Favour firsthand practitioner complaints over polished vendor messaging.",
        enabled: true,
        strictness: "High",
      },
    ],
    cadence: {
      runMode: "Scheduled",
      cadence: "Every hour",
      maxResultsPerRun: 20,
      reviewThreshold: "Repeated pain",
      geographicScope: "United Kingdom, Ireland",
      languageScope: "English",
      budgetGuardrail: "Prefer complaint-rich sources",
    },
    recentMetrics: [],
    recentChanges: [],
  };
}

function isNonEmptyObject(value) {
  return Boolean(value) && typeof value === "object" && !Array.isArray(value) && Object.keys(value).length > 0;
}

function isProspectingSnapshotHealthy(snapshot) {
  if (!isNonEmptyObject(snapshot)) {
    return false;
  }

  const queryFamilies = snapshot.queryFamilies;
  const cadence = snapshot.cadence;
  const objective = snapshot.objective;

  return (
    Array.isArray(queryFamilies) &&
    queryFamilies.length > 0 &&
    isNonEmptyObject(cadence) &&
    isNonEmptyObject(objective)
  );
}

function buildAgentScaffolding() {
  return [
    {
      definition: {
        key: "prospecting",
        name: "Prospecting Agent",
        version: DEFAULT_PROMPT_VERSION,
        description:
          "Reviews and improves the Idea Foundry prospecting strategy, then guides recurring signal discovery.",
        allowedTools: ["web_search"],
        defaultModel: "helmos-default",
      },
      promptConfig: {
        key: "prospecting.default",
        version: DEFAULT_PROMPT_VERSION,
        promptTemplate: DEFAULT_PROMPT_TEMPLATE,
        configJson: {
          system_prompt: loadAgentIdentity(PROSPECTING_AGENT_IDENTITY_PATH, "Prospecting Agent"),
          artifact_kind: "prospecting",
          fallback_template: DEFAULT_PROMPT_TEMPLATE,
          promptSections: {
            outputFormat: stringifyOutputFormat(PROSPECTING_OUTPUT_FORMAT),
          },
          toolPermissions: [
            {
              key: "web_search",
              label: "Web Search",
              access: "External read",
            },
          ],
        },
        active: true,
      },
    },
    {
      definition: {
        key: "proto-idea",
        name: "Proto-Idea Agent",
        version: DEFAULT_PROMPT_VERSION,
        description: "Extracts grounded proto-ideas from persisted prospecting source material.",
        allowedTools: [],
        defaultModel: "helmos-default",
      },
      promptConfig: {
        key: "proto-idea.default",
        version: DEFAULT_PROMPT_VERSION,
        promptTemplate: DEFAULT_PROMPT_TEMPLATE,
        configJson: {
          system_prompt: loadAgentIdentity(PROTO_IDEA_AGENT_IDENTITY_PATH, "Proto-Idea Agent"),
          artifact_kind: "proto_idea",
          fallback_template: DEFAULT_PROMPT_TEMPLATE,
          promptSections: {
            outputFormat: stringifyOutputFormat(PROTO_IDEA_OUTPUT_FORMAT),
          },
        },
        active: true,
      },
    },
    {
      definition: {
        key: "idea-refinement",
        name: "Idea Refinement Agent",
        version: DEFAULT_PROMPT_VERSION,
        description: "Transforms proto-ideas into stronger structured opportunity candidates.",
        allowedTools: [],
        defaultModel: "helmos-default",
      },
      promptConfig: {
        key: "idea-refinement.default",
        version: DEFAULT_PROMPT_VERSION,
        promptTemplate: DEFAULT_PROMPT_TEMPLATE,
        configJson: {
          system_prompt: loadAgentIdentity(IDEA_REFINEMENT_AGENT_IDENTITY_PATH, "Idea Refinement Agent"),
          artifact_kind: "idea_refinement",
          fallback_template: DEFAULT_PROMPT_TEMPLATE,
          promptSections: {
            outputFormat: stringifyOutputFormat(IDEA_REFINEMENT_OUTPUT_FORMAT),
          },
        },
        active: true,
      },
    },
    {
      definition: {
        key: "idea-evaluation",
        name: "Idea Evaluation Agent",
        version: DEFAULT_PROMPT_VERSION,
        description: "Evaluates idea candidates and promotes, refines, or rejects them.",
        allowedTools: [],
        defaultModel: "helmos-default",
      },
      promptConfig: {
        key: "idea-evaluation.default",
        version: DEFAULT_PROMPT_VERSION,
        promptTemplate: DEFAULT_PROMPT_TEMPLATE,
        configJson: {
          system_prompt: loadAgentIdentity(IDEA_EVALUATION_AGENT_IDENTITY_PATH, "Idea Evaluation Agent"),
          artifact_kind: "idea_evaluation",
          fallback_template: DEFAULT_PROMPT_TEMPLATE,
          promptSections: {
            outputFormat: stringifyOutputFormat(IDEA_EVALUATION_OUTPUT_FORMAT),
          },
        },
        active: true,
      },
    },
  ];
}

async function ensureAgentDefinition(prisma, payload) {
  if (!prisma?.agentDefinition?.findUnique || !prisma?.agentDefinition?.create || !prisma?.agentDefinition?.update) {
    return null;
  }

  const existing = await prisma.agentDefinition.findUnique({
    where: { key: payload.key },
  });

  if (existing) {
    return prisma.agentDefinition.update({
      where: { id: existing.id },
      data: {
        name: payload.name,
        version: payload.version,
        description: payload.description,
        allowedTools: payload.allowedTools,
        defaultModel: payload.defaultModel,
        active: true,
      },
    });
  }

  return prisma.agentDefinition.create({
    data: {
      key: payload.key,
      name: payload.name,
      version: payload.version,
      description: payload.description,
      allowedTools: payload.allowedTools,
      defaultModel: payload.defaultModel,
      active: true,
    },
  });
}

async function ensurePromptConfig(prisma, payload) {
  if (!prisma?.promptConfig?.findFirst || !prisma?.promptConfig?.create) {
    return null;
  }

  const existing = await prisma.promptConfig.findFirst({
    where: {
      key: payload.key,
    },
    orderBy: [{ active: "desc" }, { updatedAt: "desc" }],
  });

  if (typeof prisma.promptConfig.updateMany === "function") {
    await prisma.promptConfig.updateMany({
      where: {
        key: payload.key,
        active: true,
      },
      data: {
        active: false,
      },
    });
  }

  if (existing && typeof prisma.promptConfig.update === "function") {
    return prisma.promptConfig.update({
      where: {
        id: existing.id,
      },
      data: {
        version: payload.version,
        promptTemplate: payload.promptTemplate,
        configJson: payload.configJson,
        active: true,
      },
    });
  }

  return prisma.promptConfig.create({
    data: payload,
  });
}

async function ensureDefaultAdminProspectingConfigurations(prisma, { ownerUserId = null } = {}) {
  if (
    !prisma?.user?.findMany ||
    !prisma?.prospectingConfiguration?.findUnique ||
    !prisma?.prospectingConfiguration?.upsert
  ) {
    return [];
  }

  const admins = await prisma.user.findMany({
    where: {
      appRole: "ADMIN",
      isActive: true,
      ...(typeof ownerUserId === "string" && ownerUserId.trim().length > 0 ? { id: ownerUserId.trim() } : {}),
    },
    select: {
      id: true,
    },
    orderBy: {
      createdAt: "asc",
    },
  });

  const createdOwnerUserIds = [];
  for (const admin of admins) {
    const existing = await prisma.prospectingConfiguration.findUnique({
      where: {
        ownerUserId: admin.id,
      },
    });

    if (existing) {
      const repairedSnapshot = isProspectingSnapshotHealthy(existing.uiSnapshotJson)
        ? existing.uiSnapshotJson
        : buildDefaultProspectingSnapshot();
      const needsRepair =
        !isProspectingSnapshotHealthy(existing.uiSnapshotJson) ||
        typeof existing.agentState !== "string" ||
        existing.agentState.trim().length === 0 ||
        typeof existing.latestRunStatus !== "string" ||
        existing.latestRunStatus.trim().length === 0 ||
        !existing.nextRunAt;

      if (!needsRepair || typeof prisma.prospectingConfiguration.update !== "function") {
        continue;
      }

      const nextRunAt = existing.nextRunAt ?? new Date(Date.now() + DEFAULT_PROSPECTING_NEXT_RUN_DELAY_MS);
      await prisma.prospectingConfiguration.update({
        where: {
          ownerUserId: admin.id,
        },
        data: {
          agentState:
            typeof existing.agentState === "string" && existing.agentState.trim().length > 0
              ? existing.agentState
              : "active",
          latestRunStatus:
            typeof existing.latestRunStatus === "string" && existing.latestRunStatus.trim().length > 0
              ? existing.latestRunStatus
              : "idle",
          latestGatewayRunId: existing.latestGatewayRunId ?? null,
          lastRunAt: existing.lastRunAt ?? null,
          nextRunAt,
          uiSnapshotJson: repairedSnapshot,
          latestReviewJson: existing.latestReviewJson ?? null,
          lastResultRecords: existing.lastResultRecords ?? null,
        },
      });
      createdOwnerUserIds.push(admin.id);
      continue;
    }

    const nextRunAt = new Date(Date.now() + DEFAULT_PROSPECTING_NEXT_RUN_DELAY_MS);
    await prisma.prospectingConfiguration.upsert({
      where: {
        ownerUserId: admin.id,
      },
      update: {},
      create: {
        ownerUserId: admin.id,
        agentState: "active",
        latestRunStatus: "idle",
        latestGatewayRunId: null,
        lastRunAt: null,
        nextRunAt,
        uiSnapshotJson: buildDefaultProspectingSnapshot(),
        latestReviewJson: null,
        lastResultRecords: null,
      },
    });
    createdOwnerUserIds.push(admin.id);
  }

  return createdOwnerUserIds;
}

async function ensureIdeaFoundryScaffolding(prisma, options = {}) {
  try {
    for (const entry of buildAgentScaffolding()) {
      await ensureAgentDefinition(prisma, entry.definition);
      await ensurePromptConfig(prisma, entry.promptConfig);
    }

    await ensureDefaultAdminProspectingConfigurations(prisma, options);
  } catch (error) {
    if (error?.code === "P2021") {
      return;
    }
    throw error;
  }
}

module.exports = {
  buildAgentScaffolding,
  buildDefaultProspectingSnapshot,
  ensureIdeaFoundryScaffolding,
  isProspectingSnapshotHealthy,
};
