# Agent Browser Workspace Verification - 2026-07-12

Worktree: `/Users/xingyicheng/Documents/crawshrimp/.worktrees/agent-browser-workspace`
Branch: `codex/agent-browser-workspace`
Base observed before work: `7ded89760af6d46c51c229065b2409011b4a8d63`
Inline closure pre-commit HEAD: `474310680254fab1829f3fc380090d781cde11d5`; this documentation update and the recovery fix will advance HEAD, so consumers must read the live final commit.
Latest incorporated `main`: `95d549527891c377f1d82444c1f22d8736021baa` via merge commit `4bb4d507da0347af893ff9a6c09eae0424b0bba7`.
Machine: macOS local runner, Asia/Shanghai.

## G1 Integration Gates

Status: historical review evidence is retained below. The latest authoritative result is the final “2026-07-13 Inline Closure” section at the end of this file. The user paused subagent/Grok execution, so the final commit did not receive a new dual review; it did receive fresh inline full verification and live Electron acceptance. G2 remains separately blocked.

- PASS: `cd app && npm audit --omit=dev`
  - Output: `found 0 vulnerabilities`
- PASS: `cd app && node scripts/build-agent-worker.mjs && node dist/agent-worker/index.cjs --self-test`
  - Final post-review-fix output: `Built dist/agent-worker/index.cjs (678963 bytes)`
  - Output: `{"type":"hello","protocolVersion":"agent-worker.v1","tools":["scripts_search"]}`
- PASS: `cd app && node scripts/agent-build-gates.js`
  - Final Task 12 output: PASS `pi-dependencies`, `license-notices`, `secret-scan`, `forbidden-tool-scan`, `asar-config`, `packaged-asar-artifacts`, `size-budgets`, `cjs-self-test`
- PASS: `cd app && node --test src/agentWorkerSupervisor.test.js agent-worker/test/runtimeAdapter.test.mjs`
  - Result: `# tests 24`, `# pass 24`, `# fail 0`
- PASS: `PYTHONPATH=. python3 -m unittest tests.test_agent_providers tests.test_agent_credentials tests.test_agent_api tests.test_agent_c1_tools tests.test_agent_approvals -v`
  - Result: `Ran 74 tests in 1.469s`, `OK`
- PASS: `PYTHONPATH=. python3 -m unittest discover -s tests -p 'test_*.py' -v`
  - Final post-review-fix readback on `1dd2ba89`: `Ran 811 tests in 42.866s`, `OK (skipped=1)`
- PASS: `node --test tests/*.test.js`
  - Final post-review-fix readback on `1dd2ba89`: `# tests 864`, `# pass 864`, `# fail 0`
- PASS: `cd app && npm test && npm run vite:build`
  - Final post-review-fix readback on `1dd2ba89`: `# tests 381`, `# pass 381`, `# fail 0`; Vite build completed in `681ms`.
- PASS: `git diff --check "$(git merge-base main HEAD)"..HEAD`
  - Final Task 12 readback: no output, exit `0`.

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
  - Final Task 12 rerun result: `# tests 864`, `# pass 864`, `# fail 0`, `# duration_ms 43277.192375`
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
- 30-minute local macOS CPU/RSS/frames capture: PASS.
  - Screencast: `179934` frames, `179934` ACKs, queue peak `1`, reload recovered, second client evaluate `2`, slow-consumer path exercised, RSS monotonic growth `false`, exit `0`.
  - Bash CPU/RSS capture: `61/61` samples at `30s` intervals covering Vite, backend, Electron Main/Renderer/Helper, Managed Chrome Main/Renderer/Helper, and Agent Worker.
  - Aggregate sampled RSS first/last/peak: `1987680 / 2072144 / 2648224 KiB`; aggregate CPU average/peak sum: `22.68% / 51.10%`.
  - Ignored evidence: `.superpowers/sdd/perf/task12-final-bash-runtime-20260713T134454Z.csv` and `.superpowers/sdd/clean-room-remediation-live-acceptance.md`.
  - Real Windows x64 30-minute performance remains NOT RUN/BLOCKED and is still part of G2.
- Installer launch/update drain/SQLite migration on real Windows: NOT RUN/BLOCKED. This is a desktop release blocker.
- Browser handoff live acceptance: PASS on the current worktree-owned managed Chrome.
  - A real `temu/goods_data` task produced a real BrowserBinding; Electron watch started, `open-real-window` returned success, backend status reached `paused`, and the active Chrome target matched the exact binding target.
  - Unauthorized binding watch was rejected and cleanup readback reached `stopped`.
  - Ignored evidence: `app/.superpowers/sdd/acceptance/task12-real-exact-handoff-20260713T140636Z.json`.

## Task 12 Live Electron Acceptance

- Provider test/model refresh: PASS for `1xm`; test returned `ok: true` and refresh returned the seven verified models without exposing a credential. Evidence: `app/.superpowers/sdd/acceptance/task12-provider-ipc-20260713T1238Z.json`.
- Real provider stream: PASS for `1xm / gpt-5.6-terra`; turn `turn-4393c74587d4473d8c8182331470c070` emitted five `message_delta` events that reconstructed `LIVE-STREAM-OK`, then completed. The scan found no clone error, Fake-IP rejection, credential-origin mismatch, constructor error, IPC timeout, or key-like material. Evidence: `app/.superpowers/sdd/acceptance/task12-live-turn-post-stream-fix-20260713T132625Z.json`.
- Attachment matrix: PASS for PNG/JPEG/WebP/PDF/TXT/MD/CSV/XLSX, mixed valid/invalid selection, 10-file maximum, `>20MiB` rejection, and clearing staged UI after send. Public/Renderer scans found no key-like material, absolute workspace path, CDP WebSocket, or target/generation ID.
- Layout matrix: PASS for expanded 40/60, collapse/reopen, narrow view, bottom composer, two footer selectors, and an `860px` centered collapsed conversation rail.
- Browser exact-target handoff: PASS as recorded above.
- Browser-plugin rendered QA: page identity `抓虾`, meaningful fixture DOM, no framework overlay, no console warning/error, collapse/reopen interaction, collapsed composer `860px`, and narrow composer `748px` at `860x760`.

## Final Whole-Branch Review Closure

- Review baseline/head: latest `main` `95d54952` through code head `1dd2ba89`.
- Initial final review found two provider-boundary Important items. The concurrent-turn finding was valid; the HTTP CONNECT claim was technically adjudicated against Python stdlib behavior.
- Worker fix: provider fetch routing now uses `AsyncLocalStorage` per turn, preserves overlapping provider origins/routes, restores global fetch only after all contexts settle, and gives GatewayClient an unrouted backing fetch even when created during another active provider context.
- Regression: GatewayClient created in provider context A successfully performs `emit` and `callTool` inside overlapping context B, while direct global Gateway fetch remains provider-rejected and B's provider fetch uses B's dispatcher.
- HTTP proxy confidentiality: retained `HTTPSConnection(proxy) + set_tunnel(provider)`, which sends HTTP CONNECT first and then wraps the tunnel with TLS for the provider host; added fail-closed scheme validation, documentation, and a regression locking the exact proxy/tunnel construction.
- Focused final results: Worker provider/runtime/quality `34/34`; Python provider network/service `26/26`; Worker rebuild/self-test/all build gates PASS.
- Final reviewer verdict: `0` Critical, `0` Important, `Ready to merge: Yes`. Remaining G2 items below are external release gates, not hidden source findings.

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

External G2 blockers remain: real Windows x64 startup/browser/performance/installer/update/SQLite-migration acceptance is NOT RUN/BLOCKED, and macOS notarization is NOT RUN/BLOCKED. Local macOS 30-minute CPU/RSS/Screencast evidence is complete but does not substitute for those platform gates.

## Preload And Live Message Closure

- Root preload contract refresh: PASS, focused Root Node `44/44`; stale assertions were updated to the hardened loopback fallback contract without changing production behavior.
- App preload CWD portability: PASS, focused App test `12/12` from both repository-root and `app/` working directories; test paths are resolved from the test module instead of the caller CWD.
- Electron sandbox preload compatibility: PASS, focused App `13/13` and Root preload/navigation `44/44`; real Electron reload had zero preload module-not-found and dev-token fallback errors. Production preload keeps renderer sandbox, context isolation, and `nodeIntegration:false`, and imports only Electron at runtime.
- Live message rendering TDD: PASS, Node `37/37`, Python `28/28`, focused chat/IPC `32/32`, App `424/424`. Fresh task review: spec `PASS_WITH_CONTROLLER_CHECK`, quality `PASS`, `0 Critical / 0 Important / 0 Minor`.
- Real Electron provider preflight: PASS. Public provider DTO reported configured, provider test returned success, and the selected provider had seven models; no credential value was read or recorded.
- Real Electron message send: PASS. The UI sent `只回复：LIVE-IPC-OK`, displayed one user message and one assistant message containing `LIVE-IPC-OK`, and reached `completed` in about three seconds. Page and console checks found zero structured-clone, `198.18.1.10`/forbidden-address, connection, preload/module-not-found, dev-token fallback, or uncaught-exception signals.
- Real Electron collapsed layout at `960x700`: PASS. Conversation rail, composer, and Agent workbench center x were all `508`; rail and composer widths were both `848`; composer bottom gap was `18`; provider/model selector was in the composer footer below the textarea; attachment button was enabled.
- Fresh native attachment-dialog clicking: NOT RUN because the current macOS console session is locked. Current automated attachment matrix and the earlier same-worktree real attachment matrix remain PASS, but neither is represented as a new post-lock native-dialog interaction.
- Product code head for this Electron evidence: `d1c978cb967c1d4c26944327bf5b73a2c1bd51e2`; it remains historical evidence for the later `0fed215b` head and is not represented as a fresh post-remediation native-dialog/live-provider-image run.
- Full Python/Root Node/App/audit/Vite/Worker/build-gate/fresh-package/codesign verification for the final review head remains pending until the Codex and Grok whole-branch reviews and any valid remediation are complete.

## Final Review Remediation Task Gate

- Product-code range: `65e2c90c..0fed215b`; current recorded `origin/main=95d549527891c377f1d82444c1f22d8736021baa` is still an ancestor after a fresh 2026-07-13 fetch, so main sync was a verified no-op.
- Startup recovery: prepared intents recover first; residual `queued`, `running`, and `awaiting_approval` turns become `interrupted`, revoke worker tokens, terminalize pending Adapter-install approval/waiters, and clean terminal attachments idempotently.
- Main start orchestration: token/Worker-start failure triggers local abort plus bounded Gateway interrupt retry. Public turn DTO is an explicit allowlist. All-cleanup-failed status survives Electron error serialization in the sanitized message, while raw `Error.cause`, token and path material are removed.
- Attachment provider delivery: actual Gateway `binary/base64`, `pdf_text`, `spreadsheet_preview`, `metadata_only`, and safe error shapes are materialized once before the first provider request and reused across tool rounds. Attachment-only submit no longer injects `start` and projects one deterministic user message only after success.
- Budgets: text is UTF-8 byte bounded to 64 KiB per read and 256 KiB per turn with a 2 KiB omission reserve; image data uses independent 8 MiB per-image and 10 MiB per-turn worker caps while remaining capped by Gateway `read.max_bytes`. Truncated/invalid/oversize images are omitted with safe fixed notices, never emitted as partial image blocks.
- Task review sequence: first review `0 Critical / 4 Important / 0 Minor`; second review `0 / 2 / 0`; after RED/GREEN fixes, third fresh review returned Spec PASS, Quality PASS, `0 / 0 / 0`.
- Controller fresh verification on `0fed215b`:
  - `PYTHONPATH=. python3 -m unittest tests.test_agent_store tests.test_agent_author_tools tests.test_agent_approval_orchestration tests.test_api_task_lifecycle -v`: PASS, `116/116`.
  - Root/Main focused start-turn/supervisor/reducer/navigation: PASS, `49/49`.
  - Worker real attachment schema/budget suite: PASS, `12/12`.
  - `cd app && npm test`: PASS, `432/432`.
  - `git diff --check 65e2c90c..0fed215b`: PASS.
- Still pending at this checkpoint: fresh dual whole-branch reviews; current final-HEAD full Python and Root Node suites; audit/Vite/Worker/build gates; fresh arm64 directory package, packaged Worker self-test and strict codesign; feasible post-remediation Electron chat/attachment delivery check.

## 2026-07-13 Inline Closure — Authoritative Latest Result

Execution mode: the user explicitly paused subagent and Grok execution. This closure was performed inline by the primary Codex agent. No final dual whole-branch review was run against the final commit; the next-agent prompt in `docs/superpowers/reviews/2026-07-13-agent-browser-workspace-review-prompt.md` is the handoff for that independent review.

### Recovery crash-consistency fix

- RED: a new regression simulated `_terminalize_pending_adapter_install_approvals_for_turn()` persistence failure. The previous order committed the turn as `interrupted` while leaving the Adapter install approval `pending`, so a later startup could no longer enumerate the turn for retry.
- GREEN: `AgentService.recover_interrupted_turns()` now enumerates active turns and terminalizes pending install approvals before asking the store to atomically recover turn/token state. On approval persistence failure, the turn stays active and the next startup can retry the whole cleanup.
- Regression: `tests/test_agent_author_tools.py::test_startup_recovery_retries_install_approval_cleanup_before_terminalizing_turn`.
- Exact expectation maintenance: `tests/test_agent_api.py` includes the existing private bootstrap `input_capabilities={text:true, images:true}` field required by attachment materialization; the field is not a public Renderer DTO.

### Fresh automated verification

- Python full: `873` tests in `45.497s`, `OK (skipped=1)`.
- Root Node full: `870/870`, fail/cancel/skip `0`.
- App full: `432/432`, fail/cancel/skip `0`.
- `npm audit --omit=dev`: `0 vulnerabilities`.
- Vite: PASS; one existing large-chunk warning remains.
- Worker: `684621 bytes`; self-test protocol `agent-worker.v1`.
- Agent build gates: all 8 PASS (`pi-dependencies`, `license-notices`, `secret-scan`, `forbidden-tool-scan`, `asar-config`, `packaged-asar-artifacts`, `size-budgets`, `cjs-self-test`).
- Fresh arm64 directory package: PASS.
- Packaged Worker self-test: PASS, protocol `agent-worker.v1`.
- Strict deep codesign: PASS for `app/dist/mac-arm64/抓虾.app`; identifier `com.crawshrimp.app`, Developer ID/Team ID `yicheng xing (62AR7GLNK3)` / `62AR7GLNK3`.
- Notarization: NOT RUN; electron-builder explicitly reported that notarization options could not be generated.

### Fresh source Electron acceptance

- The stale Electron/backend processes were stopped; the final source Main was restarted with the isolated worktree runtime. Backend `18765`, managed Chrome `9222`, and Electron debug `9223` were all owned by the current worktree.
- Native attachment picker: PASS with a safe 22-byte TXT fixture.
- Preview: `inline-e2e-attachment.txt 文档 · 22 B`.
- Attachment-only send: PASS. The UI rendered `已发送 1 个附件`; the assistant read `INLINE ATTACHMENT E2E`; the turn reached `任务已完成`; the staged tray cleared.
- The full post-turn UI tree contained no structured-clone, Fake-IP/forbidden-address, connection, or preload error.
- Collapsed Browser Workspace: PASS. The conversation rail and composer were bottom-centered; provider/model remained in the footer below the textarea; the attachment action remained available.
- The safe TXT fixture was deleted after acceptance.

### Final gate split

- G1 source/local merge gate: PASS. No open Critical/Important was found by inline inspection; full tests, builds, local package, signing, and final-source Electron acceptance passed. The final commit is ready to hand to an independent clean-room reviewer and is not pushed or merged.
- G2 desktop release gate: NOT READY/BLOCKED. Real Windows x64 startup/browser/performance/installer/update/SQLite migration acceptance, macOS notarization, and formal release-asset readback remain outside this machine-local closure.
