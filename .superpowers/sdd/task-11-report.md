# Task 11 Report: Clean-room Hardening Remediation

## Scope

- Fixed the remaining user-visible browser status copy: the live label is now `直播中 · 浏览器画面`, not `Screencast`.
- Replaced source-regex-only UI checks with production helper behavior tests for split persistence, approval in-flight state, and preview error sanitization.
- Kept production components on the same helpers tested by Node: no detached test-only copies.
- Did not add whole-branch/live Electron evidence for Task 11. G1 remains open pending Task 12 full gates, whole-branch review, and live Electron verification.

## RED

New behavior tests were added before production changes:

```bash
cd app && node --test src/renderer/utils/browserWorkspaceState.test.js src/renderer/utils/approvalDecisionState.test.js src/renderer/utils/browserViewport.test.js
```

Initial result: FAILED as expected.

- `nextExpandedLeftPanePercent` was not exported.
- `approvalDecisionState.js` did not exist.
- `browserMediaStatusLabel` and `browserPreviewErrorCopy` were not exported.

Task 11 focused Node was also run before production changes:

```bash
node --test app/scripts/agent-build-gates.test.js tests/browser-workspace-ui.test.js
```

Initial result: FAILED as expected.

- `BrowserViewport.vue` still exposed `直播中 · Screencast`.
- The focused UI tests could not call the missing production helpers.

## Implementation

- Added `nextExpandedLeftPanePercent()` in `browserWorkspaceState.js` and used it from `App.vue`, so collapsed and narrow layout updates cannot overwrite the last expanded split width.
- Added `createApprovalDecisionState()` and used it from `AgentApprovalCard.vue`, so double-clicks and cross-button clicks only emit one decision while in-flight, then reset on no-id success, error, timeout, approval change, or unmount.
- Added `browserMediaStatusLabel()` and `browserPreviewErrorCopy()` in `browserViewport.js` and used them from `BrowserViewport.vue`.
- Updated `tests/browser-workspace-ui.test.js` to assert helper behavior and component integration instead of only searching local source blocks.

## GREEN

New behavior tests:

```bash
cd app && node --test src/renderer/utils/browserWorkspaceState.test.js src/renderer/utils/approvalDecisionState.test.js src/renderer/utils/browserViewport.test.js
```

Result: OK, 19 tests.

Task 11 focused Node:

```bash
node --test app/scripts/agent-build-gates.test.js tests/browser-workspace-ui.test.js
```

Result: OK, 24 tests.

Full app Node suite:

```bash
cd app && npm test
```

Result: OK, 367 tests.

Vite build:

```bash
cd app && npm run vite:build
```

Result: OK.

Diff check:

```bash
git diff --check
```

Result: OK.

## Notes

- Python was not rerun in this remediation because no Python files changed.
- Existing `MODULE_TYPELESS_PACKAGE_JSON` warnings still appear for ESM-style Node tests; they do not fail the suite.
- Vite still reports the existing large chunk warning after build; build exits successfully.
- Runtime directories `.crawshrimp-dev-agent-browser/` and `.electron-user-data-agent-browser/` remain untouched.
