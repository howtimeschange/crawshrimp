# Task 10 Report

## Implementation

- Rebuilt the agent workbench into a shared centered conversation rail with `AgentThread`, `AgentComposer`, and `AgentAttachmentTray`.
- Moved mode and model controls out of the header into the composer footer in the required order: attach, `auto`, combined `provider · model`, send.
- Added safe renderer attachment preview state utilities for opaque attachment IDs, file kind/size labels, 10-file and 20-MiB limits, per-file errors, picker cancel, retry, remove, and object URL cleanup.
- Added image thumbnail rendering and compact document/sheet cards without rendering absolute paths.
- Updated the root `design-qa.md` and saved render/comparison evidence under `.superpowers/sdd/`.

## Files

- Created `app/src/renderer/components/AgentAttachmentTray.vue`
- Created `app/src/renderer/components/AgentComposer.vue`
- Created `app/src/renderer/components/AgentThread.vue`
- Created `app/src/renderer/utils/agentAttachments.js`
- Created `app/src/renderer/utils/agentAttachments.test.js`
- Modified `app/src/renderer/components/AgentApprovalCard.vue`
- Modified `app/src/renderer/views/AgentWorkbench.vue`
- Modified `tests/agent-workbench-navigation.test.js`
- Modified `tests/browser-workspace-ui.test.js`
- Modified `design-qa.md`

## RED

- `node --test app/src/renderer/utils/agentAttachments.test.js tests/agent-workbench-navigation.test.js tests/browser-workspace-ui.test.js`
  - Failed as expected: missing `agentAttachments.js`, missing `AgentComposer.vue`, missing preview tray, and old header/rail contracts still present.
  - Count: 19 tests, 15 passed, 4 failed.

## GREEN

- `node --test app/src/renderer/utils/agentAttachments.test.js tests/agent-workbench-navigation.test.js tests/browser-workspace-ui.test.js`
  - Passed after implementation.
  - Count: 22 tests, 22 passed.

## Full Validation

- `node --test app/src/renderer/utils/agentAttachments.test.js tests/agent-workbench-navigation.test.js tests/browser-workspace-ui.test.js`
  - Passed: 22 tests.
- `cd app && npm test`
  - Passed: 349 tests.
- `cd app && npm run vite:build`
  - Passed; Vite reported the existing large chunk warning.

## Render QA

- Started Vite at `http://127.0.0.1:5173/` and rendered the real Vue surface with a safe `window.cs` attachment stub.
- Captured expanded, collapsed, attachment, remove, after-send, and 390px narrow screenshots.
- Verified console: no page errors; only Vite debug and React DevTools informational messages.
- Metrics: header selectors `0`; footer order `添加附件`, `运行模式`, `模型`, `发送`; rail width `860`; composer width `860`; after-send attachment cards `0`; narrow scroll width `390` equals viewport width `390`.
- Evidence files: `.superpowers/sdd/task-10-render-*.png`, `.superpowers/sdd/task-10-comparison-*.png`, `.superpowers/sdd/task-10-render-console.json`.
- `design-qa.md` final line is exactly `final result: passed`.

## Self-Review

- Renderer uses only safe DTO fields: `attachment_id`, `sanitized_name`, `media_type`, `size`, and optional safe preview/object URL.
- No absolute path, CDP, browser target, or raw local filesystem material is rendered.
- Object URLs are revoked on remove and component unmount.
- Valid attachments are retained when another selected file fails validation.
- The expanded Browser Workspace split is not changed; only the left conversation rail layout is centered.

## Concerns

- Node test output includes the repository's existing `MODULE_TYPELESS_PACKAGE_JSON` warnings for ESM-style tests.
- Vite still reports the existing large chunk warning.

## Review Fix RED

- `cd app && node --test src/renderer/utils/agentAttachments.test.js src/renderer/utils/agentComposerModels.test.js`
  - Failed as expected before implementation: unsupported `run.sh` DTO was accepted, image preview bytes were ignored, and the provider/model helper module did not exist.
- `PYTHONPATH=. python3 -m unittest tests.test_agent_api.AgentWorkerApiTests.test_attachment_api_returns_partial_success_errors_and_safe_image_preview -v`
  - Failed as expected before implementation: mixed valid/invalid attachment staging returned HTTP 400 instead of structured partial success.

## Review Fix GREEN

- `cd app && node --test src/agentAttachmentsMain.test.js src/renderer/utils/agentAttachments.test.js src/renderer/utils/agentComposerModels.test.js`
  - Passed: 12 tests.
- `PYTHONPATH=. python3 -m unittest tests.test_agent_attachments tests.test_agent_api -v`
  - Passed: 34 tests.
- `node --test app/src/agentAttachmentsMain.test.js app/src/renderer/utils/agentAttachments.test.js app/src/renderer/utils/agentComposerModels.test.js tests/agent-workbench-navigation.test.js tests/browser-workspace-ui.test.js`
  - Passed after fixing the source-contract expectation for the provider/model fallback label.
  - Count: 30 tests, 30 passed.

## Review Fix Full Validation

- `cd app && npm test`
  - Passed: 357 tests.
- `cd app && npm run vite:build`
  - Passed; Vite still reports the existing large chunk warning.
- `git diff --check`
  - Passed.

## Review Fix Render QA

- Browser plugin path: connected to Chrome and verified page identity, nonblank render, no framework overlay, and screenshot smoke for `http://127.0.0.1:5173/#/agent?browserWorkspaceFixture=anchor`.
- Browser plugin limitation: page evaluation is immutable, so it could not install the safe attachment picker stub required for the interaction path.
- Fallback render path: transient Playwright installed under `/tmp/codex-task10-pw` only, with a pre-load `window.cs` stub for the controlled attachment flow.
- Verified desktop attachments: 3 cards rendered, including 1 image thumbnail from safe preview bytes; backend structured folder error and renderer unsupported `run.sh` error surfaced; selected model stayed `custom::shared-model`.
- Verified send clear: after send, attachment card count returned to `0`.
- Verified narrow viewport: 390px viewport had 390px document scroll width and 3 attachment cards without horizontal page overflow.
- Fresh evidence files:
  - `.superpowers/sdd/task-10-review-fix-render-expanded.png`
  - `.superpowers/sdd/task-10-review-fix-render-collapsed.png`
  - `.superpowers/sdd/task-10-review-fix-render-attachments.png`
  - `.superpowers/sdd/task-10-review-fix-render-after-send.png`
  - `.superpowers/sdd/task-10-review-fix-render-narrow.png`
  - `.superpowers/sdd/task-10-review-fix-render-console.json`
  - `.superpowers/sdd/task-10-review-fix-comparison-*-full.png`
  - `.superpowers/sdd/task-10-review-fix-comparison-*-focused.png`

## Second Review Fix RED

- 2026-07-13 17:17 CST: `node --test app/src/agentAttachmentsMain.test.js app/src/renderer/utils/agentAttachments.test.js`
  - Failed as expected before implementation. DTO tests showed `session_id` still reached the renderer. Renderer tests showed duplicate and missing-id image previews did not revoke generated object URLs. The send-clear workflow helper contract was absent.

## Second Review Fix GREEN

- `node --test app/src/agentAttachmentsMain.test.js app/src/renderer/utils/agentAttachments.test.js app/src/renderer/utils/agentComposerModels.test.js tests/agent-workbench-navigation.test.js tests/browser-workspace-ui.test.js`
  - Passed: 33 tests.
  - Confirms duplicate/retry and missing-id discard paths revoke object URLs, renderer DTOs omit `session_id`, `sha256`, and `state`, and attachment staging -> submit IDs -> clear cards/errors is covered by executable behavior rather than the previous source-regex clear assertion.

## Second Review Fix Render QA

- No visual or layout code changed in this remediation; no new screenshot iteration was required.
- Prior `design-qa.md` result remains `final result: passed`.

## Second Review Fix Full Validation

- `cd app && npm test`
  - Passed: 360 tests.
- `PYTHONPATH=. python3 -m unittest tests.test_agent_attachments tests.test_agent_api -v`
  - Passed: 34 tests.
  - Existing PyMuPDF/SWIG deprecation warnings still appear.
- `cd app && npm run vite:build`
  - Passed; Vite still reports the existing large chunk warning.
- `git diff --check`
  - Passed.
