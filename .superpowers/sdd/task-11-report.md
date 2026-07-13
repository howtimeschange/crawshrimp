# Task 11 Report: Close Remaining Minor and Build-gate Findings

## Scope

- Preserved Browser Workspace split width when collapsing and restoring the browser pane.
- Added one in-flight approval decision state so double clicks and cross-button clicks cannot emit duplicate allow/reject actions.
- Reworded browser preview states/errors away from CDP/Screencast/WS/target/internal implementation terms.
- Hardened script capability execution against direct library starts, catalog/hash drift, and schema hash tampering.
- Changed browser concurrency acquisition so site waiters do not hold a global slot.
- Made build gates fail on missing renderer output and use executable runtime checks for budget drift.
- Clarified third-party notices as deterministic smoke inventory, not a legal completeness review.
- Added second-round production helper behavior tests for split persistence, approval in-flight state, and preview error sanitization.
- Did not add whole-branch/live Electron evidence for Task 11. G1 remains open pending Task 12 full gates, whole-branch review, and live Electron verification.

## First-Round RED

Python focused regression command:

```bash
PYTHONPATH=. python3 -m unittest tests.test_agent_c1_tools tests.test_browser_concurrency tests.test_agent_api -v
```

Initial result: FAILED as expected before implementation.

- Direct script start was still accepted.
- `params_schema_hash` tampering was not rejected.
- A waiter blocked on a site lock could still retain a global slot.
- Existing warning-filter assertions needed exact scoping.

Node focused regression command:

```bash
node --test app/scripts/agent-build-gates.test.js tests/browser-workspace-ui.test.js
```

Initial result: FAILED as expected before implementation.

- Missing `dist/renderer` did not hard-fail.
- Notice wording still implied legal completeness.
- Budget checks were source-regex based rather than executable behavior checks.
- UI tests exposed split persistence, approval in-flight, and preview copy gaps.

## First-Round Implementation

- Updated `App.vue` to track live left-pane percent and persist the last expanded browser width on collapse.
- Updated `AgentApprovalCard.vue` to guard local approval emission with a single pending decision state.
- Updated `BrowserViewport.vue` to use user-facing browser-preview wording.
- Updated `ScriptCapabilities.run()` and `validate_and_claim_run()` to revalidate catalog metadata, hash, params, and schema hash before rejecting direct starts.
- Updated `RunConcurrency.acquire()` to wait for the site lock before taking a global slot, then acquire foreground.
- Updated `agent-build-gates.js` to hard-fail on absent renderer output and execute real `BrowserMediaManager` / `ScreencastPump` budget checks.
- Added focused Python and Node regression coverage for every minor group in the brief.

## First-Round GREEN

Focused Python:

```bash
PYTHONPATH=. python3 -m unittest tests.test_agent_c1_tools tests.test_browser_concurrency tests.test_agent_api -v
```

Result: OK, 52 tests.

Focused Node:

```bash
node --test app/scripts/agent-build-gates.test.js tests/browser-workspace-ui.test.js
```

Result: OK, 24 tests.

Build gates:

```bash
cd app && node scripts/agent-build-gates.js
```

Result: PASS for pi-dependencies, license-notices, secret-scan, forbidden-tool-scan, asar-config, packaged-asar-artifacts, size-budgets, and cjs-self-test.

## First-Round Broader Verification

```bash
cd app && npm test
```

Result: OK, 363 tests.

```bash
PYTHONPATH=. python3 -m unittest tests.test_agent_approval_orchestration tests.test_browser_run_binding -v
```

Result: OK, 48 tests.

```bash
git diff --check
```

Result: OK.

## Second-Round RED

Reviewer finding: `BrowserViewport.vue` still exposed `直播中 · Screencast`, and the UI minor tests still relied too heavily on source regex.

New behavior tests were added before production changes:

```bash
cd app && node --test src/renderer/utils/browserWorkspaceState.test.js src/renderer/utils/approvalDecisionState.test.js src/renderer/utils/browserViewport.test.js
```

Initial result: FAILED as expected.

- `nextExpandedLeftPanePercent` was not exported.
- `approvalDecisionState.js` did not exist.
- `browserMediaStatusLabel` and `browserPreviewErrorCopy` were not exported.

Task 11 focused Node was also rerun before production changes:

```bash
node --test app/scripts/agent-build-gates.test.js tests/browser-workspace-ui.test.js
```

Initial result: FAILED as expected.

- `BrowserViewport.vue` still exposed `直播中 · Screencast`.
- The focused UI tests could not call the missing production helpers.

## Second-Round Implementation

- Added `nextExpandedLeftPanePercent()` in `browserWorkspaceState.js` and used it from `App.vue`, so collapsed and narrow layout updates cannot overwrite the last expanded split width.
- Added `createApprovalDecisionState()` and used it from `AgentApprovalCard.vue`, so duplicate approval clicks only emit once while in-flight, then reset on no-id success, error, timeout, approval change, or unmount.
- Added `browserMediaStatusLabel()` and `browserPreviewErrorCopy()` in `browserViewport.js` and used them from `BrowserViewport.vue`; the live label is now `直播中 · 浏览器画面`.
- Updated `tests/browser-workspace-ui.test.js` to assert helper behavior and component integration instead of only searching local source blocks.

## Second-Round GREEN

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

- First round updated Python and ran the focused Python suite, related Python suite, app Node suite, build gates, and diff check.
- `tests/test_agent_api.py` now uses precise suppression for the known PyMuPDF/SWIG warning family.
- Second round changed only renderer JavaScript/Vue/test/report files, so Python was not rerun for that remediation.
- Existing `MODULE_TYPELESS_PACKAGE_JSON` warnings still appear for ESM-style Node tests; they do not fail the suite.
- Vite still reports the existing large chunk warning after build; build exits successfully.
- Runtime directories `.crawshrimp-dev-agent-browser/` and `.electron-user-data-agent-browser/` remain untouched.
