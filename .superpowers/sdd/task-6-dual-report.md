# Task 6 Dual Report: Opaque Tab References

## Status

Implemented and verified. Public current-tab flow now uses a short-lived `tabref_` token. Raw Chrome target IDs remain inside Electron Main until the backend call body is built.

## Raw ID Leak Path Closed

- Before: `get-current-chrome-tab` returned the raw `/settings/chrome-tabs` tab object, including `id`.
- Before: `TaskRunner.vue` read `tab.id` and sent `current_tab_id` through `probe-task-params`, `run-task`, and task instance runs.
- Before: browser dev bridge could directly send `current_tab_id` from renderer-only code.
- Before: `chrome.list_tabs` returned `id` to Agent callers even though no Agent tool can safely select by it.

## Design

- `app/src/opaqueTabRefs.js` owns the Main-only store.
- `issue(owner, tab)` returns only `{ tab_ref, title, url }`; target ID is stored in Main memory only.
- Tokens are random `tabref_` values, sender-scoped by Electron `webContents`, expiring after 30 seconds.
- Main uses one-shot refs, resolves immediately before backend `/tasks/.../params/probe`, `/tasks/.../run`, and `/task-instances/.../run`.
- Invalid, expired, cross-sender, or replayed refs return a generic error without echoing the ref or raw target.
- Refs are purged by TTL, one-shot consume, `webContents` destruction, render-process-gone, and main window close.
- Browser-only dev bridge no longer supports current-tab execution because it has no trusted Main translator.
- `chrome.list_tabs` now returns only `type`, `title`, and `url`.

## RED Evidence

Command:

```bash
cd app && node --test src/opaqueTabRefs.test.js && cd .. && PYTHONPATH=. python3 -m unittest tests.test_agent_c1_tools -v && node --test tests/agent-browser-security.test.js
```

Result: failed as expected before implementation.

Key failure:

```text
Error: Cannot find module './opaqueTabRefs'
Subtest: src/opaqueTabRefs.test.js
not ok 1
```

## GREEN Evidence

Focused command:

```bash
cd app && node --test src/opaqueTabRefs.test.js && cd .. && PYTHONPATH=. python3 -m unittest tests.test_agent_c1_tools -v && node --test tests/agent-browser-security.test.js
```

Result: PASS.

- `app/src/opaqueTabRefs.test.js`: 3 passed.
- `tests.test_agent_c1_tools`: 29 passed.
- `tests/agent-browser-security.test.js`: 5 passed.

Renderer bundle rebuild:

```bash
cd app && npm run vite:build
```

Result: PASS. Required because `agent-browser-security.test.js` scans `app/dist/renderer`.

Adjacent Node suites:

```bash
node --test tests/browser-workspace-ui.test.js tests/browser-screencast-ipc.test.js tests/agent-workbench-navigation.test.js tests/task-center-navigation.test.js app/src/browserMediaManager.test.js app/src/desktopStatus.test.js app/src/renderer/utils/browserViewport.test.js app/src/renderer/utils/browserWorkspaceState.test.js
```

Result: PASS, 101 tests.

Full app Node suite:

```bash
cd app && npm test
```

Result: PASS, 395 tests.

Affected Python backend suites:

```bash
PYTHONPATH=. python3 -m unittest tests.test_api_task_lifecycle -v
```

Result: PASS, 44 tests.

```bash
PYTHONPATH=. python3 -m unittest tests.test_agent_c1_tools tests.test_task_instance_run_api tests.test_tiktok_entry_url_selection tests.test_browser_session_binding tests.test_browser_runtime_service tests.test_agent_browser_binding -v
```

Result: PASS, 71 tests.

Combined Python caveat:

```bash
PYTHONPATH=. python3 -m unittest tests.test_agent_c1_tools tests.test_task_instance_run_api tests.test_api_task_lifecycle tests.test_tiktok_entry_url_selection tests.test_browser_session_binding tests.test_browser_runtime_service tests.test_agent_browser_binding -v
```

Result: two readiness assertions failed inside `test_api_task_lifecycle`, then both failures passed in isolation and the full `test_api_task_lifecycle` module passed. I treated this as existing cross-module shared-state/order sensitivity, not a Task 6 regression.

## Files Changed

- `app/src/opaqueTabRefs.js`
- `app/src/opaqueTabRefs.test.js`
- `app/src/main.js`
- `app/src/renderer/views/TaskRunner.vue`
- `app/src/renderer/utils/devCsBridge.js`
- `core/agent/capabilities/chrome.py`
- `tests/test_agent_c1_tools.py`
- `tests/agent-browser-security.test.js`
- `.superpowers/sdd/task-6-dual-report.md`

## Security Reasoning

- Renderer never receives `id`, `target_id`, CDP websocket URL, or private target material from current-tab lookup.
- Renderer can only present a `tab_ref`; Main checks the exact trusted `webContents` owner before translating.
- Main does not accept renderer-provided `current_tab_id`, so raw-ID replay or hand-crafted backend selectors cannot bypass the token store.
- One-shot semantics limit replay inside the same renderer.
- TTL and lifecycle purge bound memory and stale-token lifetime.
- Agent tab listing is informational only and no longer exposes a selector.
- The built renderer bundle is checked for `current_tab_id` and `currentTabId`.

## Concerns

- Browser-only dev mode no longer supports current-tab runs because supporting that without Main would reintroduce renderer-side raw target authority.
- The broad combined Python command shows existing cross-module readiness state sensitivity; module-level and isolated affected tests pass.

## Review Fix: 2026-07-14

### Review Findings Addressed

- Important: browser-only dev mode no longer silently no-ops or drops selectors for current-tab mode. It now rejects current-tab probe/run with a stable user-facing error: `浏览器开发模式不支持当前 Chrome 标签页模式；请使用 Electron 应用壳，或切换为新标签页模式。`
- Minor: opaque tab refs are bounded by named caps, with deterministic oldest-entry eviction per owner and globally.

### Review RED Evidence

Command:

```bash
cd app && node --test src/opaqueTabRefs.test.js src/renderer/utils/devCsBridge.test.js
```

Result: failed as expected before implementation.

Key failures:

```text
refs are bounded per owner... 3 !== 2
refs are bounded globally... 3 !== 2
dev browser bridge fails current-tab probe and run explicitly: Missing expected rejection
TaskRunner propagates browser-dev current-tab errors... did not match /function isBrowserDevCurrentTabUnsupportedError/
```

### Review GREEN Evidence

Renderer rebuild:

```bash
cd app && npm run vite:build
```

Result: PASS.

Focused review fix:

```bash
cd app && node --test src/opaqueTabRefs.test.js src/renderer/utils/devCsBridge.test.js && cd .. && node --test tests/agent-browser-security.test.js && PYTHONPATH=. python3 -m unittest tests.test_agent_c1_tools -v
```

Result: PASS.

- `opaqueTabRefs.test.js` + `devCsBridge.test.js`: 11 passed.
- `agent-browser-security.test.js`: 5 passed.
- `tests.test_agent_c1_tools`: 29 passed.

Adjacent Node:

```bash
node --test tests/browser-workspace-ui.test.js tests/browser-screencast-ipc.test.js tests/agent-workbench-navigation.test.js tests/task-center-navigation.test.js app/src/browserMediaManager.test.js app/src/desktopStatus.test.js app/src/renderer/utils/browserViewport.test.js app/src/renderer/utils/browserWorkspaceState.test.js app/src/renderer/utils/devCsBridge.test.js
```

Result: PASS, 107 tests.

Full app Node:

```bash
cd app && npm test
```

Result: PASS, 399 tests.

## Commit

Committed:

```text
fix(browser): hide target ids behind opaque tab refs
```

The final commit hash is reported by `git rev-parse HEAD`; embedding it in this committed file would change the hash.
