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
- PDF and XLSX inspect currently returns metadata_only contracts; no text/table extraction is claimed.
- Images are exposed via bounded base64 through inspect; no image understanding is claimed.
- The backend staging route accepts absolute paths from Main; renderer access remains through IPC safe DTOs, not a direct exposed path API.
