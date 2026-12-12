CREATE TABLE tmall_submit_checkpoints (
  batch_uid TEXT NOT NULL,
  style_id INTEGER NOT NULL,
  item_id TEXT NOT NULL,
  asset_version TEXT NOT NULL,
  status TEXT NOT NULL CHECK(status IN ('unknown', 'failed', 'succeeded')),
  task_id TEXT NOT NULL DEFAULT '',
  evidence_json TEXT NOT NULL DEFAULT '{}',
  job_uid TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  PRIMARY KEY (batch_uid, style_id, item_id, asset_version)
);

CREATE INDEX idx_ai_generation_requests_dispatch ON ai_generation_requests (dispatch_job_uid, id);

UPDATE dispatch_jobs
SET payload_json = json_set(payload_json, '$.submit_plan.checkpoint_version', 1)
WHERE job_type = 'submit_tmall_material_test' AND status = 'queued' AND attempt_count = 0
  AND json_type(payload_json, '$.submit_plan.styles') = 'array'
  AND json_type(payload_json, '$.submit_plan.assets') = 'array'
  AND NOT EXISTS (
    SELECT 1 FROM dispatch_job_events e WHERE e.job_uid = dispatch_jobs.job_uid
      AND e.event_type IN ('leased', 'progress', 'lease_renewed', 'failed', 'completed', 'lease_expired_terminal')
  );
