CREATE TABLE ai_generation_slots (
  request_uid TEXT NOT NULL REFERENCES ai_generation_requests(request_uid) ON DELETE CASCADE,
  slot_no INTEGER NOT NULL,
  status TEXT NOT NULL CHECK (status IN ('queued','running','stored','failed','unknown')),
  asset_uid TEXT,
  error_message TEXT NOT NULL DEFAULT '',
  lease_expires_at TEXT,
  PRIMARY KEY (request_uid, slot_no)
);
