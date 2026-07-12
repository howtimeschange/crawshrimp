# Agent Browser Workspace Verification - 2026-07-12

Worktree: `/Users/xingyicheng/Documents/crawshrimp/.worktrees/agent-browser-workspace`
Branch: `codex/agent-browser-workspace`
Base observed before work: `7ded89760af6d46c51c229065b2409011b4a8d63`
Machine: macOS local runner, Asia/Shanghai.

## G1 Integration Gates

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

## G2 Browser Workspace And Packaging Gates

- PASS: `PYTHONPATH=. python3 -m unittest tests.test_browser_binding_store tests.test_browser_runtime_service tests.test_browser_run_binding tests.test_browser_concurrency tests.test_js_runner_binding_ownership tests.test_agent_browser_binding tests.test_agent_approval_screenshot -v`
  - Result: `Ran 77 tests in 1.610s`, `OK`
- PASS: `cd app && npm test`
  - Result: `# tests 325`, `# pass 325`, `# fail 0`
- PASS WITH WARNING: `cd app && npm run vite:build`
  - Result: build completed.
  - Warning: Vite reported one chunk larger than 500 kB; renderer main JS was about `2,468.05 kB` before gzip.
- BLOCKED: `cd app && npm run build:mac`
  - Result: failed in electron-builder `afterPack`.
  - Blocking output: bundled Python not found at `app/python-dist/mac-arm64`; command says to run `app/scripts/download-python.sh`.
  - Partial artifact existed at `app/dist/mac-arm64/抓虾.app` with `Contents/Resources/app.asar`.
  - `codesign --verify --deep --strict --verbose=2 dist/mac-arm64/抓虾.app` failed: `code has no resources but signature indicates they must be present`.
  - `codesign -dv --verbose=4` showed `Signature=adhoc`, `TeamIdentifier=not set`, `Sealed Resources=none`.
  - No notarization was performed or claimed.
- PASS: `node --test tests/browser-screencast-ipc.test.js tests/browser-workspace-ui.test.js tests/agent-browser-security.test.js`
  - Result: `# tests 16`, `# pass 16`, `# fail 0`
- PASS: `PYTHONPATH=. python3 -m unittest discover -s tests -p 'test_*.py' -v`
  - Result: `Ran 745 tests in 40.836s`, `OK (skipped=1)`
- FAIL: `node --test tests/*.test.js`
  - Result: `# tests 849`, `# pass 841`, `# fail 8`
  - Failing tests:
    - `App registers intelligent agent as the first top-level route and renders the workbench`
    - `Agent workbench source declares auto mode and two-level provider model controls`
    - `Agent workbench does not inject demo events by default and preserves approval decisions`
    - `AI image app shell moves global navigation to a compact bottom bar on narrow windows`
    - `renderer shell wires the collapsible update footer without remounting content`
    - `collapsed primary navigation exposes immediate hover and keyboard tooltips`
    - `desktop hides native application menu on Windows and Linux`
    - `desktop status requires a compatible owned backend, not only an HTTP responder`

## Real Platform Acceptance

- macOS local package acceptance: NOT RUN/BLOCKED because `app/python-dist/mac-arm64` was unavailable and `build:mac` did not produce a completed signed app/DMG/ZIP.
- Windows x64 real-machine acceptance: NOT RUN/BLOCKED. No real Windows x64 machine/OS build was available in this execution. This is a desktop release blocker.
- 30-minute CPU/RSS/frames/drops: NOT RUN/BLOCKED. No completed desktop artifact and no real Windows acceptance surface were available.
- Installer launch/update drain/SQLite migration on real Windows: NOT RUN/BLOCKED. This is a desktop release blocker.

## Implemented Gates

- `app/scripts/agent-build-gates.js` enforces exact Pi runtime pins, no production `pi-coding-agent`, notices, renderer private-material scan, agent forbidden-tool surface, explicit ASAR config, CJS worker self-test, and budget checks.
- `app/THIRD_PARTY_NOTICES.txt` added for release-critical runtime notices.
- `app/build.yml` explicitly enables ASAR and includes notices.
- `app/scripts/after-pack.js` now fails packaging if `app.asar` is missing or Python scripts are incorrectly placed under `app.asar.unpacked`.
- `.github/workflows/build-desktop.yml` runs the new release gate after fresh renderer/worker builds and again after desktop artifacts are built.
- `app/src/lifecycleController.js` can acquire/release an install drain around update cleanup.
- `core/runtime_install_guard.py` includes active browser bindings in agent runtime drain blockers.
