# Agent Browser Workspace Verification - 2026-07-12

Worktree: `/Users/xingyicheng/Documents/crawshrimp/.worktrees/agent-browser-workspace`
Branch: `codex/agent-browser-workspace`
Base observed before work: `7ded89760af6d46c51c229065b2409011b4a8d63`
Machine: macOS local runner, Asia/Shanghai.

## G1 Integration Gates

Status: pending final controller whole-branch review. The gates below are local evidence and do not replace that final review.

- PASS: `cd app && npm audit --omit=dev`
  - Output: `found 0 vulnerabilities`
- PASS: `cd app && node scripts/build-agent-worker.mjs && node dist/agent-worker/index.cjs --self-test`
  - Output: `Built dist/agent-worker/index.cjs (157273 bytes)`
  - Output: `{"type":"hello","protocolVersion":"agent-worker.v1","tools":["scripts_search"]}`
- PASS: `cd app && node scripts/agent-build-gates.js`
  - Output: PASS `pi-dependencies`, `license-notices`, `secret-scan`, `forbidden-tool-scan`, `asar-config`, `size-budgets`, `cjs-self-test`
- PASS: `cd app && node --test src/agentWorkerSupervisor.test.js agent-worker/test/runtimeAdapter.test.mjs`
  - Result: `# tests 24`, `# pass 24`, `# fail 0`
- PASS: `PYTHONPATH=. python3 -m unittest tests.test_agent_providers tests.test_agent_credentials tests.test_agent_api tests.test_agent_c1_tools tests.test_agent_approvals -v`
  - Result: `Ran 74 tests in 1.469s`, `OK`
- PASS: `PYTHONPATH=. python3 -m unittest discover -s tests -p 'test_*.py' -v`
  - Fresh Task 12 readback: `Ran 808 tests in 43.530s`, `OK (skipped=1)`
- PASS: `node --test tests/*.test.js`
  - Fresh Task 12 readback: `# tests 858`, `# pass 858`, `# fail 0`

## G2 Browser Workspace And Packaging Gates

- PASS: `PYTHONPATH=. python3 -m unittest tests.test_browser_binding_store tests.test_browser_runtime_service tests.test_browser_run_binding tests.test_browser_concurrency tests.test_js_runner_binding_ownership tests.test_agent_browser_binding tests.test_agent_approval_screenshot -v`
  - Final rerun result: `Ran 77 tests in 1.711s`, `OK`
- PASS: `cd app && npm test`
  - Final rerun result: `# tests 326`, `# pass 326`, `# fail 0`
- PASS WITH WARNING: `cd app && npm run build:mac`
  - Result: Vite build completed, agent worker rebuilt, electron-builder completed arm64 and x64 macOS packages with `--publish=never`.
  - Warning: Vite reported one chunk larger than 500 kB; renderer main JS was about `2,468.05 kB` before gzip.
  - Python bundle prep: `cd app && bash scripts/download-python.sh` completed all default targets: `mac-arm64`, `mac-x64`, `win-x64`.
  - Supersedes earlier blocked evidence: the previous `app/python-dist/mac-arm64` missing failure is no longer current.
  - Native mac-x64 dependency install first failed building `cryptography` from source because this machine has no `pkg-config`/OpenSSL discovery path; `download-python.sh` now retries with the existing wheel-only cross-install path and completed.
  - Artifacts:
    - `app/dist/crawshrimp-v2.1.0-mac-arm64.dmg` (`256M`)
    - `app/dist/crawshrimp-v2.1.0-mac-arm64.zip` (`257M`)
    - `app/dist/crawshrimp-v2.1.0-mac-x64.dmg` (`272M`)
    - `app/dist/crawshrimp-v2.1.0-mac-x64.zip` (`273M`)
    - `app/dist/latest-mac.yml`
  - Bundle structure checked for both `app/dist/mac-arm64/抓虾.app` and `app/dist/mac/抓虾.app`: `Contents/Resources/app.asar`, `Contents/Resources/python`, `Contents/Resources/python-scripts/core`, and `Contents/Resources/python-scripts/adapters` all exist.
  - Codesign verification:
    - PASS: `codesign --verify --deep --strict --verbose=2 app/dist/mac-arm64/抓虾.app`
    - PASS: `codesign -dv --verbose=4 app/dist/mac-arm64/抓虾.app` showed `Authority=Developer ID Application: yicheng xing (62AR7GLNK3)`, `TeamIdentifier=62AR7GLNK3`, `Runtime Version=26.4.0`, `Sealed Resources version=2`.
    - PASS: `codesign --verify --deep --strict --verbose=2 app/dist/mac/抓虾.app`
    - PASS: `codesign -dv --verbose=4 app/dist/mac/抓虾.app` showed `Authority=Developer ID Application: yicheng xing (62AR7GLNK3)`, `TeamIdentifier=62AR7GLNK3`, `Runtime Version=26.4.0`, `Sealed Resources version=2`.
  - Notarization was not run; electron-builder output: `skipped macOS notarization reason=\`notarize\` options were unable to be generated`.
- PASS: `node --test tests/browser-screencast-ipc.test.js tests/browser-workspace-ui.test.js tests/agent-browser-security.test.js`
  - Result: `# tests 16`, `# pass 16`, `# fail 0`
- PASS: `PYTHONPATH=. python3 -m unittest discover -s tests -p 'test_*.py' -v`
  - Result: `Ran 745 tests in 40.836s`, `OK (skipped=1)`
- PASS: `node --test tests/*.test.js`
  - Supersedes earlier failing evidence: the previous `841/849` result is no longer current.
  - Later Task 12 rerun result: `# tests 858`, `# pass 858`, `# fail 0`, `# duration_ms 43159.190917`
  - Earlier stale source-contract failures fixed:
    - `App registers intelligent agent as the first top-level route and renders the workbench`
    - `Agent workbench source declares auto mode and two-level provider model controls`
    - `Agent workbench does not inject demo events by default and preserves approval decisions`
    - `AI image app shell moves global navigation to a compact bottom bar on narrow windows`
    - `renderer shell wires the collapsible update footer without remounting content`
    - `collapsed primary navigation exposes immediate hover and keyboard tooltips`
    - `desktop hides native application menu on Windows and Linux`
    - `desktop status requires a compatible owned backend, not only an HTTP responder`

## Real Platform Acceptance

- macOS local package/signing acceptance: PASS for local artifact production and local codesign verification on this macOS machine. Notarization was NOT RUN/BLOCKED because notarization options were not generated.
- Windows x64 real-machine acceptance: NOT RUN/BLOCKED. No real Windows x64 machine/OS build was available in this execution. This is a desktop release blocker.
- 30-minute CPU/RSS/frames/drops: NOT RUN/BLOCKED. No 30-minute platform acceptance run was executed. This remains a desktop release blocker.
- Installer launch/update drain/SQLite migration on real Windows: NOT RUN/BLOCKED. This is a desktop release blocker.
- Browser handoff live acceptance: NOT RUN/BLOCKED. Port `9222` is currently owned by Chrome PID `74955` from `/Users/xingyicheng/Documents/crawshrimp/.worktrees/desktop-auto-update/.crawshrimp-runtime/chrome-profile`, not by this worktree; it was not stopped.

## Task 16 Local Gate Fixes

- Fixed stale source-contract assertions in:
  - `tests/agent-workbench-navigation.test.js`
  - `tests/ai-image-workbench-responsive.test.js`
  - `tests/desktop-auto-update.test.js`
  - `tests/desktop-backend-startup.test.js`
- Added `download-python` regression coverage for native dependency-install failure fallback.
- Updated `app/scripts/download-python.sh` to retry through existing cross-install when native target pip fails, covering the mac-x64 `cryptography`/OpenSSL source-build failure seen on this host.
- Final focused gate evidence:
  - `cd app && node --test scripts/download-python.test.js scripts/agent-build-gates.test.js`: PASS, `# tests 11`, `# pass 11`, `# fail 0`
  - `cd app && node scripts/agent-build-gates.js`: PASS all gate checks
  - `cd app && node scripts/build-agent-worker.mjs && node dist/agent-worker/index.cjs --self-test`: PASS, worker bundle `157273 bytes`, self-test protocol `agent-worker.v1`
  - `cd app && node --test src/agentWorkerSupervisor.test.js agent-worker/test/runtimeAdapter.test.mjs`: PASS, `# tests 24`, `# pass 24`, `# fail 0`
  - Agent Python focused suites: PASS, `Ran 74 tests in 1.470s`, `OK`
  - Browser Workspace Python focused suites: PASS, `Ran 77 tests in 1.711s`, `OK`

## Implemented Gates

- `app/scripts/agent-build-gates.js` enforces exact Pi runtime pins, no production `pi-coding-agent`, notices, renderer private-material scan, agent forbidden-tool surface, explicit ASAR config, CJS worker self-test, and budget checks.
- `app/THIRD_PARTY_NOTICES.txt` added for release-critical runtime notices.
- `app/build.yml` explicitly enables ASAR and includes notices.
- `app/scripts/after-pack.js` now fails packaging if `app.asar` is missing or Python scripts are incorrectly placed under `app.asar.unpacked`.
- `.github/workflows/build-desktop.yml` runs the new release gate after fresh renderer/worker builds and again after desktop artifacts are built.
- `core/api_server.py` includes active Browser Workspace bindings in the real install-readiness/update-drain collector.
- The unused lifecycle install-drain hooks and unused `RuntimeInstallGuard.acquire_drain_for_agent_runtime()` helper were removed so the updater has one coherent API drain path.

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
