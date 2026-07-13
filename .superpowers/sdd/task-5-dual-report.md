# Task 5 Dual Report: Close Staged Attachment Retention

## Status

DONE

## Root Cause

Unbound staged attachments were only cleaned through broad session/terminal cleanup paths. Renderer tray removal, clear, and unmount could revoke local preview URLs without telling the Gateway to delete the still-staged managed attachment row/file, so abandoned staged rows could persist until unrelated cleanup.

## RED

Command:

```bash
PYTHONPATH=. python3 -m unittest tests.test_agent_attachments tests.test_agent_api -v && cd app && node --test src/renderer/utils/agentAttachments.test.js
```

Result: expected failure before implementation. Python stopped the combined command with 3 errors and 2 failures:

- `AttachmentService` had no `delete_staged_attachment`.
- `AttachmentService` had no `cleanup_old_staged_attachments`.
- DELETE `/agent/sessions/{session_id}/attachments/{attachment_id}` was absent, returning 404 instead of main-token scoped delete behavior.

Renderer RED was run separately because the shell stopped after Python:

```bash
cd app && node --test src/renderer/utils/agentAttachments.test.js
```

Result: expected failure, 9 pass / 2 fail. The two new tests failed because `cleanupStagedAgentAttachment` and `cleanupStagedAgentAttachmentSelection` were undefined.

## Implementation

Changed files:

- `core/agent/attachments.py`
- `core/agent/store.py`
- `core/agent/service.py`
- `core/api_server.py`
- `app/src/main.js`
- `app/src/preload.js`
- `app/src/renderer/components/AgentComposer.vue`
- `app/src/renderer/utils/agentAttachments.js`
- `tests/test_agent_attachments.py`
- `tests/test_agent_api.py`
- `app/src/renderer/utils/agentAttachments.test.js`
- `.superpowers/sdd/task-5-dual-report.md`

Behavior added:

- Session-scoped staged delete by opaque attachment id.
- Idempotent same-session retry for already-deleted staged attachments.
- Cross-session delete rejection.
- Bound attachment delete refusal.
- 24-hour, 100-row bounded startup TTL GC for old unbound staged attachments.
- Renderer utility cleanup for single remove and selection clear/unmount.
- Narrow Electron Main/preload IPC: `agent:delete-staged-attachment(sessionId, attachmentId)`.
- FastAPI main-token DELETE endpoint using only session id and attachment id.

## GREEN

Focused required command:

```bash
PYTHONPATH=. python3 -m unittest tests.test_agent_attachments tests.test_agent_api -v && cd app && node --test src/renderer/utils/agentAttachments.test.js
```

Result: pass. Python: 41 tests OK. Renderer utility: 11 tests passed.

After self-review retry cleanup adjustment:

```bash
PYTHONPATH=. python3 -m unittest tests.test_agent_attachments tests.test_agent_api -v
cd app && node --test src/renderer/utils/agentAttachments.test.js
git diff --check
```

Result: pass. Python: 41 tests OK. Renderer utility: 11 tests passed. Diff check clean.

Relevant compatibility tests:

```bash
node --test tests/browser-workspace-ui.test.js tests/agent-workbench-navigation.test.js
```

Result: pass. 21 tests passed.

Full affected Node suite:

```bash
cd app && npm test
```

Result: pass. 392 tests passed.

## Security Review

- No generic path delete API was added.
- Backend deletion accepts only `session_id` and `attachment_id`; FastAPI route requires the main token.
- Store claims deletion inside `BEGIN IMMEDIATE` and only when `session_id` matches, `state='staged'`, and `turn_id IS NULL`.
- Already-deleted same-session retries are idempotent and can retry managed file cleanup only for unbound rows.
- Bound rows are refused by delete and remain controlled by terminal cleanup.
- TTL GC lists only old `state='staged' AND turn_id IS NULL` rows and then re-claims each row before unlink.
- File unlink uses the existing `_resolve_relative` guard, which rejects absolute paths, `..`, and escapes outside `agent-attachments`.
- Renderer receives only product DTO fields plus opaque `sessionId`/`attachmentId`; no absolute attachment paths, tokens, provider secrets, or CDP fields are exposed.
- Composer tracks submitted attachment ids so clear/unmount after submit does not delete an attachment racing with turn binding.
- Existing terminal cleanup isolation tests remain green.

## Staged Boundary

The worktree still contains pre-existing untracked runtime files under `.crawshrimp-dev-agent-browser/` and `.electron-user-data-agent-browser/`. They were not touched, staged, deleted, or cleaned.

## Concerns

No blocking concerns. The renderer cleanup path intentionally reports cleanup errors locally but still removes tray entries, matching the requirement that cleanup failure must not resurrect discarded selections.

## Commit

Report committed with the implementation commit subject `fix(agent): clean abandoned staged attachments`.

## Independent Review Follow-Up

Review file: `.superpowers/sdd/task-5-review.md`.

Findings fixed:

- Deleted bound attachments are no longer accepted as idempotent staged deletes after terminal cleanup.
- Failed composer submit now resets the submitted attachment guard from `AgentWorkbench`, so still-staged ids become eligible for remove/clear/unmount cleanup again.

RED commands:

```bash
PYTHONPATH=. python3 -m unittest tests.test_agent_attachments tests.test_agent_api -v
node --test tests/agent-workbench-navigation.test.js
```

RED result:

- Backend failed as expected: `test_delete_staged_attachment_rejects_bound_row_after_terminal_cleanup` did not raise `AttachmentValidationError`, and API returned 200 instead of 400 for deleted bound attachment staged-delete.
- Workbench failed as expected: `markSubmitFailed` lifecycle hook was missing from `AgentComposer` / `AgentWorkbench`.

GREEN commands:

```bash
PYTHONPATH=. python3 -m unittest tests.test_agent_attachments tests.test_agent_api -v
node --test tests/agent-workbench-navigation.test.js
cd app && node --test src/renderer/utils/agentAttachments.test.js
node --test tests/browser-workspace-ui.test.js
cd app && npm test
```

GREEN result:

- Python attachment/API focused suite: 43 tests OK.
- Agent workbench lifecycle suite: 8 tests passed.
- Renderer attachment utility suite: 11 tests passed.
- Browser workspace UI compatibility: 14 tests passed.
- Full app Node suite: 392 tests passed.

Follow-up self-review:

- Staged-delete idempotency is now limited to deleted rows with `turn_id IS NULL`.
- Deleted bound rows retain refusal semantics and remain terminal-cleanup artifacts, not staged-delete targets.
- Failed submit resets only the local submitted-id guard; successful submit still clears via the submitted path and avoids deleting successfully bound attachments.
- Runtime directories remain out of scope.
