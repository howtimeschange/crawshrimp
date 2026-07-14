# Agent Browser Workspace Final Review Remediation Plan

> **Execution:** Use `superpowers:subagent-driven-development`. This is one final-review fix wave, so dispatch one fresh implementer with the complete task, then one fresh task reviewer.

**Goal:** Close every validated finding from the `f6d14c53` Codex/Grok reviews plus the controller-confirmed attachment delivery gap, without weakening Gateway authority, Renderer DTO isolation, provider routing, or attachment path isolation.

**Architecture:** Gateway remains durable authority for turns/tokens/approvals. Electron Main coordinates the non-transactional create/token/spawn sequence and compensates failures. Worker converts only Gateway-issued turn-scoped attachment refs into bounded provider content; no Renderer or provider receives paths, worker endpoints, tokens, or runtime diagnostics.

## Global constraints

- Never inspect, clean, stage, delete, or commit `.crawshrimp-dev-agent-browser/` or `.electron-user-data-agent-browser/`.
- Preserve and never stage `.superpowers/sdd/task-1-report.md`, `task-3-report.md`, and `task-4-report.md`.
- Never output or persist credentials, API tokens, CDP WebSockets, target ids, profile paths, PIDs, absolute attachment paths, or attachment contents in reports/fixtures/logs.
- Keep `open-real-window` no-watch behavior and its Gateway exact-binding/generation authority unchanged.
- Recovery order is binding: recover old prepared intents first; only then terminalize residual active turns.
- Public start-turn DTO is an explicit allowlist; worker attachment inspect metadata remains private.
- Attachment reads remain turn-token scoped, bounded, and fixed to existing inspect endpoints; no generic file API.
- Every behavior change follows RED → verify expected failure → minimal GREEN → focused regression.

## Task 1: Close restart, start orchestration, DTO, and attachment delivery gaps

### A. Recover every orphaned active turn on Gateway startup

**Files:** `core/agent/store.py`, `core/agent/service.py`, `core/api_server.py`, focused Agent store/approval/lifecycle tests.

- Add failing tests that seed old-generation `queued`, `running`, residual `awaiting_approval` Adapter install, and prepared-intent turns.
- Verify startup recovery first performs prepared-intent cleanup, then marks only residual active turns `interrupted` with a public `turn_status` event.
- Revoke every recovered turn's worker tokens in the same recovery transaction.
- Terminalize pending `author.install_adapter` tickets/waiters for recovered residual turns; a late allow must fail closed and cannot install.
- Add an install-readiness regression proving recovery removes all orphan `agent_turn` blockers.
- Recovery must be idempotent and must propagate operational persistence errors.

### B. Make `agent:start-turn` compensating and public-only

**Files:** `app/src/main.js`, a focused Main orchestration module/test if extraction improves behavioral testability, `app/src/agentWorkerSupervisor.js` only if local tracking cleanup is required, Renderer reducer/navigation tests.

- Add failing behavior tests for token issuance failure and Worker start failure after Gateway turn creation.
- On failure, best-effort abort local Worker state, then call Gateway interrupt/cancel directly and idempotently so token revocation and attachment/approval cleanup run even if Worker IPC is broken.
- Preserve the original start error; cleanup failures may be attached as sanitized diagnostics but must not expose secrets.
- Return only the fields Renderer needs (`turn_id`, `session_id`, `status`, `mode`, safe `model_ref`, and safe attachment summary if used). Explicitly reject `attachment_refs`, read endpoints, `token_ref`, checkpoint, and worker diagnostics.
- Keep success-only/idempotent `user-<turn_id>` projection and prove failed start creates no user message.

### C. Make attachments visible to both the transcript and the real provider

**Files:** `app/src/main.js`, `app/src/renderer/utils/agentWorkbenchState.js`, `app/src/renderer/views/AgentWorkbench.vue`, `app/agent-worker/src/runtimeAdapter.mjs`, `app/agent-worker/src/index.mjs`, `app/agent-worker/src/providerRegistry.mjs`, `core/agent/providers.py`, focused Worker/Renderer/provider tests.

- Add RED proving attachment-only submit currently stores `start`, produces no user bubble, and the real configured provider payload receives no attachment content.
- Accept empty text only when one or more validated attachment ids exist; never substitute the hidden prompt `start`.
- Project exactly one deterministic attachment-only user message (for example `已发送 2 个附件`) keyed by `user-<turn_id>`.
- Before the first real provider request, inspect the Gateway-issued attachment refs once and convert results into Pi-compatible user content blocks:
  - extracted text/PDF/XLSX previews become named text blocks;
  - supported image previews become `{type:'image', data, mimeType}` blocks;
  - extraction failures become bounded metadata/error text, not a silent drop;
  - apply explicit per-file and total context limits and mark truncation/omission in safe text.
- Reuse the materialized messages across tool rounds; do not re-read attachments on every round.
- Propagate declared provider/model input capability so 1XM vision-capable models accept image blocks while custom text-only models remain predictable.
- Prove no absolute path, inspect endpoint, worker token, credential, or raw attachment body reaches Renderer/public DTOs or logs.

### D. Focused validation and commit

Run at minimum:

```bash
PYTHONPATH=. python3 -m unittest tests.test_agent_store tests.test_agent_author_tools tests.test_agent_approval_orchestration tests.test_api_task_lifecycle -v
node --test app/src/agentWorkerSupervisor.test.js app/src/renderer/utils/agentWorkbenchState.test.js tests/agent-workbench-navigation.test.js
cd app && node --test agent-worker/src/runtimeAdapter.test.mjs agent-worker/test/qualityFixes.test.mjs
cd app && npm test
```

Write the full RED/GREEN evidence and changed-file summary to `.superpowers/sdd/final-review-remediation-task-1-report.md`. Commit only task-owned tracked files with message `fix(agent): recover turns and deliver attachments`.

## Task review gate

Generate a review package from recorded task base to task head. Dispatch a fresh reviewer with this plan, implementer report, diff package, and the exact global constraints. Completion requires:

- Spec verdict PASS.
- Quality verdict PASS.
- `0 Critical / 0 Important`; fix any valid Minor in the same wave unless it is explicitly documented as an accepted residual.
- Controller independently reruns covering tests and inspects the diff before starting whole-branch reviews.
