CREATE TABLE IF NOT EXISTS "idea_foundry_pipeline_schedules" (
    "id" UUID NOT NULL,
    "owner_user_id" UUID NOT NULL,
    "enabled" BOOLEAN NOT NULL DEFAULT false,
    "interval_minutes" INTEGER NOT NULL DEFAULT 60,
    "last_run_at" TIMESTAMPTZ,
    "next_run_at" TIMESTAMPTZ,
    "created_at" TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    "updated_at" TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,

    CONSTRAINT "idea_foundry_pipeline_schedules_pkey" PRIMARY KEY ("id")
);

CREATE UNIQUE INDEX IF NOT EXISTS "idea_foundry_pipeline_schedules_owner_user_id_key"
ON "idea_foundry_pipeline_schedules"("owner_user_id");

CREATE INDEX IF NOT EXISTS "idx_if_pipeline_schedules_owner_user_id"
ON "idea_foundry_pipeline_schedules"("owner_user_id");

CREATE INDEX IF NOT EXISTS "idx_if_pipeline_schedules_next_run_at"
ON "idea_foundry_pipeline_schedules"("next_run_at");
