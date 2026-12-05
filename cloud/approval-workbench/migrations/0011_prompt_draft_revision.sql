ALTER TABLE prompt_libraries ADD COLUMN revision INTEGER NOT NULL DEFAULT 0;
ALTER TABLE prompt_templates ADD COLUMN deleted_at TEXT;
