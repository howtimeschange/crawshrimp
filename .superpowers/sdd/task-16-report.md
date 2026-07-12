# Task 16 Report

Status: DONE_WITH_CONCERNS

## Commit

Committed local checkpoint: `test: close agent browser workspace release gates`.
See `git log -1` for the immutable commit SHA.

## Summary

Implemented deterministic Agent + Browser Workspace build/security gates:

- Added `app/scripts/agent-build-gates.js` and tests.
- Added `tests/agent-browser-security.test.js`.
- Added `app/THIRD_PARTY_NOTICES.txt`.
- Enabled explicit ASAR packaging and notice inclusion in `app/build.yml`.
- Added `afterPack` ASAR structure validation.
- Added update-install drain hooks in lifecycle controller.
- Added active browser binding blockers to `RuntimeInstallGuard`.
- Wired release gates into `.github/workflows/build-desktop.yml`.
- Wrote verification evidence to `docs/superpowers/verification/2026-07-12-agent-browser-workspace.md`.

## Passing Evidence

- `cd app && npm audit --omit=dev`: PASS, `found 0 vulnerabilities`
- `cd app && node scripts/build-agent-worker.mjs && node dist/agent-worker/index.cjs --self-test`: PASS, worker bundle `157273 bytes`, self-test hello emitted protocol `agent-worker.v1`
- `cd app && node scripts/agent-build-gates.js`: PASS all gate checks
- `cd app && node --test scripts/agent-build-gates.test.js`: PASS, 6/6
- `node --test tests/agent-browser-security.test.js`: PASS, 4/4
- `cd app && node --test src/agentWorkerSupervisor.test.js agent-worker/test/runtimeAdapter.test.mjs`: PASS, 24/24
- Agent Python focused suites: PASS, 74/74
- Browser Workspace Python focused suites: PASS, 77/77
- Browser Workspace JS focused suites: PASS, 16/16
- `cd app && npm test`: PASS, 325/325
- `cd app && npm run vite:build`: PASS with existing large-chunk warning
- Full Python discover: PASS, 745 tests, 1 skipped

## Failed Or Blocked Evidence

- `cd app && npm run build:mac`: BLOCKED by missing `app/python-dist/mac-arm64`; electron-builder stopped in `afterPack`.
- Partial macOS app structure was inspected:
  - `dist/mac-arm64/抓虾.app/Contents/Resources/app.asar` exists.
  - strict codesign verification failed because packaging was incomplete.
  - `codesign -dv` showed ad-hoc signing, no TeamIdentifier, no sealed resources.
  - Notarization was not run or claimed.
- `node --test tests/*.test.js`: FAIL, 841/849 passed. The 8 failures are broad existing source-text/runtime assertions outside the new Task 16 gate implementation:
  - `App registers intelligent agent as the first top-level route and renders the workbench`
  - `Agent workbench source declares auto mode and two-level provider model controls`
  - `Agent workbench does not inject demo events by default and preserves approval decisions`
  - `AI image app shell moves global navigation to a compact bottom bar on narrow windows`
  - `renderer shell wires the collapsible update footer without remounting content`
  - `collapsed primary navigation exposes immediate hover and keyboard tooltips`
  - `desktop hides native application menu on Windows and Linux`
  - `desktop status requires a compatible owned backend, not only an HTTP responder`

## External Blockers

- Real Windows x64 acceptance: NOT RUN/BLOCKED. No real Windows x64 machine/OS build was available. This is a desktop release blocker.
- macOS completed package/signing/notarization acceptance: BLOCKED until bundled Python is downloaded and a full package is built. No notarization claim is made.
- 30-minute CPU/RSS/frames/drops and installer/update/SQLite acceptance: NOT RUN/BLOCKED due missing completed desktop artifact and unavailable real Windows machine. This is a desktop release blocker.
