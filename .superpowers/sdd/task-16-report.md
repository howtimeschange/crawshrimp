# Task 16 Report

Status: DONE_WITH_CONCERNS

## Commit

Previous local checkpoint: `9c100ce978c8fc76290b03d484cb5708320e7d15 test: close agent browser workspace release gates`.
This report is updated with superseding local gate-fix evidence before the next checkpoint commit.

## Summary

Implemented deterministic Agent + Browser Workspace build/security gates:

- Added `app/scripts/agent-build-gates.js` and tests.
- Added `tests/agent-browser-security.test.js`.
- Added `app/THIRD_PARTY_NOTICES.txt`.
- Enabled explicit ASAR packaging and notice inclusion in `app/build.yml`.
- Added `afterPack` ASAR structure validation.
- Wired active Browser Workspace binding blockers into the real install-readiness/update-drain API path.
- Removed unused update-install drain lifecycle hooks and the unused `RuntimeInstallGuard.acquire_drain_for_agent_runtime()` helper.
- Wired release gates into `.github/workflows/build-desktop.yml`.
- Wrote verification evidence to `docs/superpowers/verification/2026-07-12-agent-browser-workspace.md`.

## Passing Evidence

- `cd app && npm audit --omit=dev`: PASS, `found 0 vulnerabilities`
- `cd app && node scripts/build-agent-worker.mjs && node dist/agent-worker/index.cjs --self-test`: PASS, worker bundle `157273 bytes`, self-test hello emitted protocol `agent-worker.v1`
- `cd app && node scripts/agent-build-gates.js`: PASS all gate checks
- `cd app && node --test scripts/download-python.test.js scripts/agent-build-gates.test.js`: PASS, 11/11
- `node --test tests/agent-browser-security.test.js`: PASS via focused Browser Workspace JS rerun
- `cd app && node --test src/agentWorkerSupervisor.test.js agent-worker/test/runtimeAdapter.test.mjs`: PASS, 24/24
- Agent Python focused suites: PASS, 74/74
- Browser Workspace Python focused suites: PASS, 77/77
- Browser Workspace JS focused suites: PASS, 16/16
- `cd app && npm test`: PASS, 324/324 after removing two dead-hook tests
- `cd app && npm run build:mac`: PASS with existing Vite large-chunk warning; produced signed arm64/x64 app bundles plus DMG/ZIP artifacts
- Full Python discover: PASS, 745 tests, 1 skipped
- `node --test tests/*.test.js`: PASS, 849/849

## Failed Or Blocked Evidence

- Superseded: `cd app && npm run build:mac` was previously blocked by missing `app/python-dist/mac-arm64`; this is no longer current after `cd app && bash scripts/download-python.sh` completed.
- Superseded: `node --test tests/*.test.js` previously failed 841/849. It now passes 849/849 after updating stale source-contract assertions:
  - `App registers intelligent agent as the first top-level route and renders the workbench`
  - `Agent workbench source declares auto mode and two-level provider model controls`
  - `Agent workbench does not inject demo events by default and preserves approval decisions`
  - `AI image app shell moves global navigation to a compact bottom bar on narrow windows`
  - `renderer shell wires the collapsible update footer without remounting content`
  - `collapsed primary navigation exposes immediate hover and keyboard tooltips`
  - `desktop hides native application menu on Windows and Linux`
  - `desktop status requires a compatible owned backend, not only an HTTP responder`
- macOS notarization: NOT RUN/BLOCKED. electron-builder skipped notarization because notarize options were unable to be generated.

## External Blockers

- Real Windows x64 acceptance: NOT RUN/BLOCKED. No real Windows x64 machine/OS build was available. This is a desktop release blocker.
- 30-minute CPU/RSS/frames/drops and installer/update/SQLite acceptance: NOT RUN/BLOCKED. This is a desktop release blocker.
- macOS notarization: NOT RUN/BLOCKED. No notarization claim is made.

## Local Package Evidence

- `cd app && bash scripts/download-python.sh`: PASS for default targets `mac-arm64`, `mac-x64`, `win-x64`.
- mac-x64 native install initially failed building `cryptography` from source due missing `pkg-config`/OpenSSL discovery on this machine; `download-python.sh` now falls back to the existing wheel-only cross-install path and completed.
- `app/dist/crawshrimp-v2.1.0-mac-arm64.dmg`, `app/dist/crawshrimp-v2.1.0-mac-arm64.zip`, `app/dist/crawshrimp-v2.1.0-mac-x64.dmg`, `app/dist/crawshrimp-v2.1.0-mac-x64.zip`, and `app/dist/latest-mac.yml` were produced.
- Both `app/dist/mac-arm64/抓虾.app` and `app/dist/mac/抓虾.app` contain `Contents/Resources/app.asar`, `Contents/Resources/python`, `Contents/Resources/python-scripts/core`, and `Contents/Resources/python-scripts/adapters`.
- `codesign --verify --deep --strict --verbose=2` passed for both app bundles.
- `codesign -dv --verbose=4` showed Developer ID Application authority, `TeamIdentifier=62AR7GLNK3`, hardened runtime, and sealed resources for both app bundles.

## Task 16 Spec Review Fixes

- RED: `PYTHONPATH=. python3 -m unittest tests.test_api_task_lifecycle.ApiTaskLifecycleTests.test_runtime_install_readiness_blocks_active_browser_binding_with_safe_fields tests.test_api_task_lifecycle.ApiTaskLifecycleTests.test_runtime_update_drain_blocks_active_browser_binding_without_token tests.test_api_task_lifecycle.ApiTaskLifecycleTests.test_runtime_update_drain_allows_released_browser_binding tests.test_api_task_lifecycle.ApiTaskLifecycleTests.test_runtime_install_readiness_fails_closed_when_browser_binding_collection_fails -v`
  - Result before implementation: active browser binding readiness stayed `ready:true`, update drain returned `200` instead of `409`, and the failure-source patch errored because `list_active_install_blockers` did not exist.
- GREEN: `PYTHONPATH=. python3 -m unittest tests.test_api_task_lifecycle.ApiTaskLifecycleTests.test_runtime_install_readiness_blocks_active_browser_binding_with_safe_fields tests.test_api_task_lifecycle.ApiTaskLifecycleTests.test_runtime_update_drain_blocks_active_browser_binding_without_token tests.test_api_task_lifecycle.ApiTaskLifecycleTests.test_runtime_update_drain_allows_inactive_browser_binding_states tests.test_api_task_lifecycle.ApiTaskLifecycleTests.test_runtime_install_readiness_fails_closed_when_browser_binding_collection_fails -v`
  - Result: `Ran 4 tests in 0.086s`, `OK`.
- Implementation: `BrowserBindingStore.list_active_bindings()` returns active states only (`allocating`, `bound`, `paused`, `human_controlled`) through an active runtime join; `BrowserRuntimeService.list_active_install_blockers()` maps only safe blocker fields; `_collect_external_install_state()` includes these blockers and fails closed with failed source `browser_bindings`.
- Inactive bindings: `released`, `invalid`, and `closed` states were covered and do not block update drain.
- Cleanup: removed unused `RuntimeInstallGuard.acquire_drain_for_agent_runtime()` and the unpassed lifecycle `prepareInstallRuntime`/`releaseInstallRuntime` hooks/tests.
- Focused verification:
  - `PYTHONPATH=. python3 -m unittest tests.test_api_task_lifecycle tests.test_runtime_install_guard tests.test_browser_binding_store tests.test_browser_runtime_service -v`: PASS, `Ran 73 tests in 25.804s`, `OK`.
  - `node --test app/src/lifecycleController.test.js`: PASS, `# tests 18`, `# pass 18`.
  - `cd app && npm test`: PASS, `# tests 324`, `# pass 324`.
  - `PYTHONPATH=. python3 -m unittest tests.test_browser_run_binding tests.test_browser_concurrency tests.test_js_runner_binding_ownership tests.test_agent_browser_binding tests.test_agent_approval_screenshot tests.test_agent_providers tests.test_agent_credentials tests.test_agent_api tests.test_agent_c1_tools tests.test_agent_approvals -v`: PASS, `Ran 132 tests in 2.664s`, `OK`.
  - `cd app && npm audit --omit=dev && node scripts/build-agent-worker.mjs && node dist/agent-worker/index.cjs --self-test && node --test scripts/download-python.test.js scripts/agent-build-gates.test.js && node scripts/agent-build-gates.js`: PASS, `found 0 vulnerabilities`, worker self-test protocol `agent-worker.v1`, script tests `# pass 11`, build gates PASS.
  - `node --test tests/browser-screencast-ipc.test.js tests/browser-workspace-ui.test.js tests/agent-browser-security.test.js`: PASS, `# tests 16`, `# pass 16`.

External blockers remain unchanged: real Windows x64 acceptance NOT RUN/BLOCKED, 30-minute CPU/RSS/frames/drops and installer/update/SQLite acceptance NOT RUN/BLOCKED, and macOS notarization NOT RUN/BLOCKED.

## Task 16 Quality Review Important Fixes

- Fixed Important 1: `afterPack` now inspects the real `resources/app.asar` with `@electron/asar`, requires `src/main.js`, `package.json`, `THIRD_PARTY_NOTICES.txt`, `dist/renderer`, and `dist/agent-worker/index.cjs`, and rejects Python/backend/adapter/sensitive entries inside ASAR. `agent-build-gates.js` now also runs the same ASAR artifact inspection whenever packaged `dist/*/resources/app.asar` outputs are present.
- Fixed Important 2: `download-python.sh` now removes and recreates the target `site-packages` before cross-install fallback, so native pip partial output cannot be overlaid and then marked successful.
- RED evidence:
  - `cd app && node --test scripts/after-pack.test.js`: failed 2 tests because missing worker bundle and packaged `python-scripts` inside a real ASAR were not rejected.
  - `cd app && node --test scripts/download-python.test.js`: failed the native fallback test because `dirty_native` remained after cross-install.
  - `cd app && node --test scripts/agent-build-gates.test.js`: failed because `assertPackagedAsarArtifacts` did not exist.
- GREEN evidence:
  - `cd app && node --test scripts/after-pack.test.js scripts/agent-build-gates.test.js scripts/download-python.test.js`: PASS, `# tests 22`, `# pass 22`.
  - `cd app && node scripts/agent-build-gates.js`: PASS, including `packaged-asar-artifacts` and `cjs-self-test`.
  - `cd app && node scripts/build-agent-worker.mjs && node dist/agent-worker/index.cjs --self-test`: PASS, worker bundle `157273 bytes`, self-test protocol `agent-worker.v1`.
  - Directed ASAR readback with `@electron/asar`: PASS for `app/dist/mac-arm64/抓虾.app/Contents/Resources/app.asar` and `app/dist/mac/抓虾.app/Contents/Resources/app.asar`, each with `entries=44155`.

External blockers remain unchanged: real Windows x64 acceptance NOT RUN/BLOCKED, 30-minute CPU/RSS/frames/drops and installer/update/SQLite acceptance NOT RUN/BLOCKED, and macOS notarization NOT RUN/BLOCKED.
