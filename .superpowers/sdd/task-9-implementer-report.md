Status: DONE_WITH_CONCERNS

Implemented secure attachment staging, SQLite persistence, turn binding, Electron Main/preload picker IPC, worker bootstrap refs, and worker-token-gated inspect reads.

Security boundary:
- Renderer receives only safe DTO fields: attachment_id, session_id, sanitized_name, media_type, size, sha256, state.
- Staged files are copied under data_root/agent-attachments by opaque id and DB stores only relative_path.
- Worker bootstrap receives metadata plus a turn-scoped inspect endpoint; runtimeAdapter rejects attachment refs containing path fields and exposes readAttachment only for supplied ids.

Validation:
- Allowed: PNG, JPEG, WebP, PDF, TXT, MD, CSV, XLSX.
- Rejected by tests: disguised content, executable extension, folders, symlinks, >10 files, >20MiB, duplicate ids, cross-session bind, already-bound reuse.
- Worker inspect requires attachment id + turn id + valid worker token.

Cleanup:
- Unbound staging can be cleaned by session.
- Bound files are retained while the turn is active and deleted on terminal settle/cancel/interrupt cleanup.

Tests:
- PYTHONPATH=. python3 -m unittest tests.test_agent_attachments tests.test_agent_api -v
- node --test app/agent-worker/src/runtimeAdapter.test.mjs tests/agent-workbench-navigation.test.js

Concerns:
- PDF and XLSX inspect now returns bounded previews, not full document understanding.
- Images are exposed through bounded base64 previews; no image understanding is claimed.
- The backend staging route accepts absolute paths only with Main token; renderer access remains through IPC safe DTOs, not a direct exposed path API.

Review Fix 2026-07-13:
- Added main-token requirement to staging endpoint and switched Electron Main to mainApiCall; renderer/API-token-only staging now returns 403.
- Replaced recursive cleanup with target unlink plus contained empty-directory rmdir; same-session sibling attachments keep DB/FS consistency.
- Made batch staging prevalidate all files and rollback copied files/DB rows on validation or insert failure.
- Added single-transaction store.create_turn_with_attachments for turn creation and attachment binding; concurrent reuse leaves no queued unattached turn.
- Added IMAGE_PREVIEW_MAX_BYTES and request-bound image inspect with truncation.
- Implemented controlled PDF text extraction with PyMuPDF and XLSX read_only/data_only preview with zip-bomb limits.
- Terminal cleanup deletes the staged file and subsequent worker inspect is rejected.

Review Fix Tests:
- PYTHONPATH=. python3 -m unittest tests.test_agent_store tests.test_agent_attachments tests.test_agent_api -v
- node --test app/agent-worker/src/runtimeAdapter.test.mjs app/agent-worker/src/providerFetch.test.mjs tests/agent-workbench-navigation.test.js

Review Fix2 2026-07-13:
- Copy now counts actual bytes from the opened source fd and persists actual copied size.
- Copy aborts immediately if actual bytes exceed MAX_ATTACHMENT_BYTES and rolls back batch DB rows/files.
- Temp files are fsynced before atomic rename; destination stat must match actual copied bytes before DB insert.
- Source fd identity is checked after copy; post-copy source size over 20MiB is rejected.
- Added regression tests for validation-after-growth size mismatch, over-limit growth rollback, and copy I/O rollback.

Review Fix2 Tests:
- PYTHONPATH=. python3 -m unittest tests.test_agent_attachments -v

Review Fix3 2026-07-13:
- Copy now caches actual staged head bytes and re-runs extension/media detection before atomic rename and DB insert.
- Persisted media_type comes from post-copy actual staged bytes, not the pre-copy validation result.
- Validate-after-swap regressions cover valid PNG replaced with MZ and valid TXT replaced with binary; both reject with 0 rows/0 files.
- Existing actual-size growth and rollback tests remain green.

Review Fix3 Tests:
- PYTHONPATH=. python3 -m unittest tests.test_agent_store tests.test_agent_attachments tests.test_agent_api -v
- node --test app/agent-worker/src/runtimeAdapter.test.mjs app/agent-worker/src/providerFetch.test.mjs tests/agent-workbench-navigation.test.js
