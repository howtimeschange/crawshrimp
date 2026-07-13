# Agent Browser Workspace Clean-room Remediation Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Close every Critical/Important finding from the clean-room review, the independent reviewer additions, and the five user-reported runtime/UI defects while preserving the Agent Runtime and Browser Workspace security model.

**Architecture:** Gateway remains the sole authority for credentials, provider egress, approvals, attachments, browser bindings, and side effects. Electron Main owns privileged desktop/CDP/media operations; Renderer receives narrow cloneable DTOs and opaque IDs only; the Pi Worker receives one selected provider, a short-lived credential, and a controlled fetch path. UI changes keep one centered conversation rail and move model/attachment controls into the composer footer without coupling browser-panel visibility to run state.

**Tech Stack:** Python 3/FastAPI/SQLite, Electron/Node.js, Vue 3, `@earendil-works/pi-ai` 0.80.6, OpenAI-compatible SSE, CDP WebSocket, Node test runner, Python unittest.

## Global Constraints

- Work only in `/Users/xingyicheng/Documents/crawshrimp/.worktrees/agent-browser-workspace` on `codex/agent-browser-workspace`; do not switch/reset the branch.
- Never stage, commit, clean, or delete `.crawshrimp-dev-agent-browser/` or `.electron-user-data-agent-browser/`.
- No push, PR, merge, tag, release, or destructive Git action without separate user authorization.
- Every production change must follow RED → verify expected failure → GREEN → refactor; record both RED and GREEN commands in the implementer report.
- Gateway is the authority for Session, approval, audit, attachment metadata, provider network policy, BrowserBinding, and real side effects.
- Renderer must never receive API keys, CDP WebSocket URLs, target IDs, runtime/target generations, absolute filesystem paths, lease secrets, or raw provider diagnostics.
- Pi Worker must never receive general shell/read/write/bash tools and must not directly bypass the controlled provider egress path.
- Do not whitelist `198.18.0.0/15`. Fake-IP compatibility is allowed only when a validated explicit/system proxy route is selected and the same route is used for save/test/refresh and real model streaming.
- Provider URLs must be HTTPS for `internet`; redirects are manual and same-origin; credentials are bound to the validated provider origin.
- Browser operations, screenshots, focus, and media must use the exact BrowserBinding target and generation; no focused-tab or first-page fallback.
- Collapsing Browser Workspace is display-only: it stops media, preserves the run/binding/focused binding, and restores the previous split width when reopened.
- Attachment scope is exactly PNG/JPEG/WebP, PDF, TXT/MD, CSV/XLSX; maximum 10 files and 20 MiB per file; folders are rejected.
- Attachment DTOs expose only opaque attachment IDs, sanitized names, MIME/type, size, and safe preview URLs; no absolute paths.
- Collapsed Agent layout uses one bottom-centered 820–900 px conversation rail; messages, steps, approvals, attachment previews, and composer align to that rail.
- Header keeps title/session/new-session affordances only. `auto` and combined `provider · model` selection live in the composer footer.
- G1 is not complete until the full automated gates, whole-branch review, and live Electron regression pass. G2 remains separately blocked unless Windows, notarization, and long-run installer/performance evidence is actually produced.

## Finding Coverage

| Source finding | Task |
|---|---|
| CR-1 CDP WebSocket status leak; IM-11 generation leak; M-7/M-12 engineering/absolute-path status | 1 |
| IM-1 missing production screenshot; public evidence URL weakness | 2 |
| IM-2 compat overwrite; Fake-IP save failure; IM-5 provider egress/origin policy | 3–4 |
| IM-4 secret redaction | 4 |
| IM-3 release authorization; M-4/M-5 target ownership/cleanup | 5 |
| IM-6/IM-7 prepared terminal state; IM-8 allow-session semantics | 6 |
| `An object could not be cloned`; frontend sequence N+1 collision; binding disappears after approval | 7 |
| IM-9 early MessagePort; IM-10 real-window dead path; CONNECTING timeout | 8 |
| Attachment backend contract and security | 9 |
| Bottom-centered layout, composer footer model selector, preview cards and upload UX | 10 |
| Remaining Minor groups and build-gate hygiene | 11 |
| Full gates, live Electron, whole-branch review and acceptance evidence | 12 |

---

### Task 1: Harden All Public Renderer Status and Approval DTOs

**Files:**
- Modify: `app/src/desktopStatus.js`
- Modify: `app/src/desktopStatus.test.js`
- Modify: `app/src/main.js`
- Modify: `app/src/renderer/App.vue`
- Modify: `app/src/renderer/views/SettingsPage.vue`
- Modify: `core/agent/service.py`
- Modify: `tests/test_agent_approval_screenshot.py`
- Modify: `tests/agent-browser-security.test.js`

**Interfaces:**
- Produces: `buildPublicDesktopStatus(input)` returning only renderer-safe booleans/status labels and safe recovery flags.
- Produces: `_public_approval_payload(ticket)` without `runtime_generation`, `target_generation`, `target_id`, raw path, or WebSocket data.

- [ ] **Step 1: Write failing public DTO tests**

Add a `desktopStatus.test.js` fixture whose `chromeDiagnostic.details.version`, `details.tabs`, top-level diagnostic, `pythonBin`, and `dataDir` contain private markers. Assert recursively serialized output excludes `webSocketDebuggerUrl`, `ws://`, `/Users/private`, `target-a`, `pythonBin`, `dataDir`, and `cdpPort`, while retaining `api`, `chrome`, safe `kind/message`, and `dataDirRecovery.recovered`.

Add a Python test that emits `approval_required` from a ticket containing `runtime_generation`, `target_generation`, and `target_id`, then asserts none appear in the public event payload while `browser_binding_id`, evidence hash/URL, tool label, and risk remain.

- [ ] **Step 2: Verify RED**

Run:

```bash
node --test app/src/desktopStatus.test.js tests/agent-browser-security.test.js
PYTHONPATH=. python3 -m unittest tests.test_agent_approval_screenshot -v
```

Expected: status serialization assertions fail on current CDP/absolute-path fields; approval assertion fails on generation fields.

- [ ] **Step 3: Implement narrow allowlists**

Make `buildPublicDesktopStatus` construct a new object instead of spreading diagnostics. Keep only stable safe fields used by the renderer. Store or render `chromeDiagnostic` as `{ ok, kind, message }`; remove `Chrome 9222` and absolute directory copy from titlebar/settings status. Change `_public_approval_payload` to an explicit business-field allowlist.

- [ ] **Step 4: Verify GREEN and boundary scan**

Run the RED commands plus:

```bash
node --test tests/browser-workspace-ui.test.js tests/desktop-backend-startup.test.js
rg -n "status\.(pythonBin|dataDir|cdpPort)|chromeDiagnostic.*details" app/src/renderer
```

Expected: tests pass and the scan prints no renderer consumption of removed private fields.

- [ ] **Step 5: Commit**

```bash
git add app/src/desktopStatus.js app/src/desktopStatus.test.js app/src/main.js app/src/renderer/App.vue app/src/renderer/views/SettingsPage.vue core/agent/service.py tests/test_agent_approval_screenshot.py tests/agent-browser-security.test.js
git commit -m "fix(agent): narrow renderer runtime status"
```

### Task 2: Implement Exact-target Approval Evidence and Protected Delivery

**Files:**
- Modify: `core/cdp_bridge.py`
- Modify: `core/browser_workspace/service.py`
- Modify: `core/api_server.py`
- Modify: `app/src/main.js`
- Modify: `app/src/preload.js`
- Modify: `app/src/renderer/components/AgentApprovalCard.vue`
- Modify: `tests/test_cdp_bridge.py`
- Modify: `tests/test_agent_approval_screenshot.py`
- Modify: `tests/test_browser_runtime_service.py`
- Modify: `tests/agent-workbench-navigation.test.js`

**Interfaces:**
- Produces: `CDPBridge.capture_screenshot(target_id: str) -> bytes` and `CDPBridge.target_url(target_id: str) -> str` bound to one exact page target.
- Produces: authenticated Main IPC `agent:read-approval-evidence` returning a blob-safe byte DTO; no public unauthenticated evidence prefix.

- [ ] **Step 1: Write failing exact-target and authentication tests**

Use a fake WebSocket/CDP transport with two page targets. Assert screenshot and URL commands are sent only to the requested target. Add FastAPI tests: evidence GET without renderer token is `401`; valid token returns `200`; wrong binding/filename is `404`. Add an Electron contract test that the approval card loads evidence through preload rather than embedding a naked localhost URL.

- [ ] **Step 2: Verify RED**

```bash
PYTHONPATH=. python3 -m unittest tests.test_cdp_bridge tests.test_agent_approval_screenshot tests.test_browser_runtime_service -v
node --test tests/agent-workbench-navigation.test.js
```

Expected: missing CDP methods and current public URL behavior fail the new assertions.

- [ ] **Step 3: Implement production evidence path**

Resolve the requested target by exact ID, open its page WebSocket, enable Page, call `Page.captureScreenshot` with PNG output, decode base64, and return its URL without fallback. Remove the evidence path from public API prefixes. Have Main fetch it with `x-crawshrimp-token`, transfer bytes/MIME through a narrow preload method, and have the approval card create/revoke an object URL.

- [ ] **Step 4: Verify GREEN**

Run the RED commands and:

```bash
PYTHONPATH=. python3 -m unittest tests.test_agent_browser_binding -v
node --test tests/browser-screencast-ipc.test.js
```

Expected: exact-target, auth, and UI contract tests pass.

- [ ] **Step 5: Commit**

```bash
git add core/cdp_bridge.py core/browser_workspace/service.py core/api_server.py app/src/main.js app/src/preload.js app/src/renderer/components/AgentApprovalCard.vue tests/test_cdp_bridge.py tests/test_agent_approval_screenshot.py tests/test_browser_runtime_service.py tests/agent-workbench-navigation.test.js
git commit -m "fix(agent): protect exact-target approval evidence"
```

### Task 3: Preserve Provider Configuration and Select a Proxy-aware Network Route

**Files:**
- Create: `core/agent/provider_network.py`
- Create: `tests/test_agent_provider_network.py`
- Modify: `core/agent/providers.py`
- Modify: `core/api_server.py`
- Modify: `app/src/main.js`
- Modify: `app/src/renderer/views/SettingsPage.vue`
- Modify: `tests/test_agent_providers.py`
- Modify: `tests/test_agent_api.py`
- Modify: `tests/agent-workbench-navigation.test.js`

**Interfaces:**
- Produces: `ProviderNetworkRoute(mode, proxy_url, proxy_origin, target_origin)` and `resolve_provider_route(base_url, network_profile, environ)`, rejecting direct private/loopback/link-local routes while allowing a validated loopback proxy route for an HTTPS public hostname.
- Produces: provider upsert HTTP semantics using only explicitly set fields and Settings round-tripping `compat` unchanged.

- [ ] **Step 1: Write failing HTTP overlay and Fake-IP route tests**

Add a two-request API test: create custom provider with `compat.tool_choice_style`, update name while omitting `compat`, then assert compat remains. Add route tests for: direct `198.18.1.10` rejection; `https://api.1xm.ai/v1` resolving to `198.18.1.10` with `HTTPS_PROXY=http://127.0.0.1:29758` accepted as proxy mode; private literal target rejected even with proxy; non-loopback unauthenticated proxy rejected; redirect target cross-origin rejected.

- [ ] **Step 2: Verify RED**

```bash
PYTHONPATH=. python3 -m unittest tests.test_agent_provider_network tests.test_agent_providers tests.test_agent_api -v
node --test tests/agent-workbench-navigation.test.js
```

Expected: HTTP update clears compat and Fake-IP proxy route fails under the old direct-DNS validation.

- [ ] **Step 3: Implement shared route selection**

Use `model_dump(exclude_unset=True)` for provider updates. Keep full compat in Settings edit/save DTOs. Centralize target-origin, HTTPS, DNS class, proxy URL, and proxy-origin checks in `provider_network.py`; return route metadata used by credential save, connection test, model refresh, and worker bootstrap. Never special-case the `198.18.0.0/15` CIDR outside the fact that a validated proxy route does not directly connect to the target address.

- [ ] **Step 4: Verify GREEN and live unauthenticated reachability**

Run the RED commands. With no key in command output, run:

```bash
HTTPS_PROXY=http://127.0.0.1:29758 curl -sS -o /dev/null -w '%{http_code}\n' https://api.1xm.ai/v1/models
```

Expected: tests pass and curl returns an HTTP response such as `401`, proving the proxy route reaches the provider without disclosing credentials.

- [ ] **Step 5: Commit**

```bash
git add core/agent/provider_network.py tests/test_agent_provider_network.py core/agent/providers.py core/api_server.py app/src/main.js app/src/renderer/views/SettingsPage.vue tests/test_agent_providers.py tests/test_agent_api.py tests/agent-workbench-navigation.test.js
git commit -m "fix(agent): preserve provider config and proxy route"
```

### Task 4: Enforce Provider Egress for Real Worker Streaming and Redact Diagnostics

**Files:**
- Create: `app/agent-worker/src/providerFetch.mjs`
- Create: `app/agent-worker/src/providerFetch.test.mjs`
- Modify: `app/agent-worker/src/providerRegistry.mjs`
- Modify: `app/agent-worker/src/index.mjs`
- Modify: `app/src/agentWorkerSupervisor.js`
- Modify: `app/src/agentWorkerSupervisor.test.js`
- Modify: `app/package.json`
- Modify: `app/package-lock.json`
- Modify: `tests/test_agent_api.py`

**Interfaces:**
- Produces: `installProviderFetch(route)` wrapping the Worker process fetch before Pi creates its OpenAI client; direct and proxy modes share target-origin/redirect rules and proxy mode uses a pinned explicit `undici` dependency.
- Produces: `redactSecret(value, knownSecrets)` used both in Worker public errors and Gateway/Supervisor checkpoint settlement.

- [ ] **Step 1: Write failing egress and secret tests**

Assert Worker rejects credential origin/base URL mismatch, blocks cross-origin redirect, sends direct traffic only to validated origin, and uses the selected proxy dispatcher in proxy mode. Test JSON `"apiKey":"sk-short"`, `api_key=short-secret`, Bearer, and a known short credential through Worker error → Supervisor settle → public checkpoint; none may retain the source secret.

- [ ] **Step 2: Verify RED**

```bash
node --test app/agent-worker/src/providerFetch.test.mjs app/src/agentWorkerSupervisor.test.js
PYTHONPATH=. python3 -m unittest tests.test_agent_api -v
```

Expected: controlled fetch module is absent and JSON/short-key redaction assertions fail.

- [ ] **Step 3: Implement controlled transport and defense-in-depth scrub**

Install the fetch wrapper before `configureProviders()`. Validate every request URL against bootstrap target origin, set redirect to manual, accept only same-origin redirect hops, and select the validated ProxyAgent when route mode is proxy. Include route metadata but no proxy credentials in bootstrap. Scrub known credential values plus structured key fields in Worker, Supervisor, and checkpoint ingestion.

- [ ] **Step 4: Verify GREEN with worker build/self-test**

```bash
node --test app/agent-worker/src/providerFetch.test.mjs app/src/agentWorkerSupervisor.test.js
PYTHONPATH=. python3 -m unittest tests.test_agent_api -v
cd app && node scripts/build-agent-worker.mjs && node dist/agent-worker/index.cjs --self-test
```

Expected: all tests pass and self-test reports protocol `agent-worker.v1`.

- [ ] **Step 5: Commit**

```bash
git add app/agent-worker/src/providerFetch.mjs app/agent-worker/src/providerFetch.test.mjs app/agent-worker/src/providerRegistry.mjs app/agent-worker/src/index.mjs app/src/agentWorkerSupervisor.js app/src/agentWorkerSupervisor.test.js app/package.json app/package-lock.json tests/test_agent_api.py
git commit -m "fix(agent): enforce worker provider egress"
```

### Task 5: Authorize Browser Binding Mutations and Seal Target Ownership

**Files:**
- Modify: `core/api_server.py`
- Modify: `core/browser_workspace/store.py`
- Modify: `core/browser_workspace/service.py`
- Modify: `core/js_runner.py`
- Modify: `tests/test_browser_binding_store.py`
- Modify: `tests/test_browser_runtime_service.py`
- Modify: `tests/test_browser_run_binding.py`
- Modify: `tests/test_js_runner_binding_ownership.py`

**Interfaces:**
- Produces: Main-only allocate/release HTTP mutations; internal cleanup calls service methods directly with owning run identity.
- Produces: global uniqueness for active primary/child target ownership and owner-scoped orphan cleanup on terminal release.

- [ ] **Step 1: Write failing authorization and ownership tests**

Assert renderer API token alone gets `403` for allocate/release; Main token plus wrong owner gets `409`; public binding DTO provides no lease secret. Registering a child target already active under another binding must fail transactionally. Normal run terminal cleanup must close owned orphan targets but never another binding's targets.

- [ ] **Step 2: Verify RED**

```bash
PYTHONPATH=. python3 -m unittest tests.test_browser_binding_store tests.test_browser_runtime_service tests.test_browser_run_binding tests.test_js_runner_binding_ownership -v
```

Expected: current public release succeeds and duplicate/orphan assertions fail.

- [ ] **Step 3: Implement the mutation boundary**

Require Main token on public allocate/release routes. Preserve in-process run cleanup without HTTP token coupling. Add one transactional active-target ownership check spanning primary and child registries, and close only targets recorded to the releasing binding/run.

- [ ] **Step 4: Verify GREEN**

Run the RED command plus:

```bash
PYTHONPATH=. python3 -m unittest tests.test_agent_browser_binding tests.test_browser_session_binding -v
```

Expected: all ownership and lifecycle tests pass.

- [ ] **Step 5: Commit**

```bash
git add core/api_server.py core/browser_workspace/store.py core/browser_workspace/service.py core/js_runner.py tests/test_browser_binding_store.py tests/test_browser_runtime_service.py tests/test_browser_run_binding.py tests/test_js_runner_binding_ownership.py
git commit -m "fix(browser): authorize binding ownership lifecycle"
```

### Task 6: Complete Prepared Intent and Approval State Semantics

**Files:**
- Modify: `core/agent/service.py`
- Modify: `core/agent/store.py`
- Modify: `core/agent/approvals.py`
- Modify: `tests/test_agent_approval_orchestration.py`
- Modify: `tests/test_agent_approvals.py`
- Modify: `tests/test_browser_run_binding.py`

**Interfaces:**
- Produces: post-dispatch exceptions always terminalize prepared intent exactly once and consume/release capability deterministically.
- Produces: consumed approvals remain consumed; session grants match session + canonical tool + adapter/task + args hash + browser binding/generation and are never allowed for irreversible effects.

- [ ] **Step 1: Write failing state-machine tests**

Cover approved dispatch followed by wait failure, attach-reserved-ref failure, cancellation after consume, repeated terminalization, and restart recovery. Assert one terminal event, no zombie intent, one runtime stop/release, capability cannot be reclaimed, and consumed approval remains `consumed`. Add same-session strict-match reuse and mismatched args/capability/binding rejection.

- [ ] **Step 2: Verify RED**

```bash
PYTHONPATH=. python3 -m unittest tests.test_agent_approval_orchestration tests.test_agent_approvals tests.test_browser_run_binding -v
```

Expected: post-dispatch exception and consumed-state assertions fail; prepared allow-session reuse is absent or over-broad.

- [ ] **Step 3: Implement transactional terminalization and strict grants**

Route every exception after approval through idempotent `_terminalize_prepared_intent`. Update approval state only from pending/approved, never consumed. Claim/consume a strict session grant during prepare using the same complete invocation identity as the ticket; reject irreversible reuse.

- [ ] **Step 4: Verify GREEN**

Run the RED command twice, once normally and once with repeated cleanup/recovery tests selected, to prove idempotency.

- [ ] **Step 5: Commit**

```bash
git add core/agent/service.py core/agent/store.py core/agent/approvals.py tests/test_agent_approval_orchestration.py tests/test_agent_approvals.py tests/test_browser_run_binding.py
git commit -m "fix(agent): seal prepared approval state machine"
```

### Task 7: Send Cloneable Workbench DTOs and Preserve Backend Event/Binding Authority

**Files:**
- Modify: `app/src/renderer/views/AgentWorkbench.vue`
- Modify: `app/src/renderer/utils/agentWorkbenchState.js`
- Modify: `app/src/renderer/utils/agentWorkbenchState.test.js`
- Modify: `tests/agent-workbench-navigation.test.js`

**Interfaces:**
- Produces: `buildStartTurnDto(state, text, attachmentIds)` returning only plain primitives/arrays.
- Produces: local optimistic UI events that never consume backend sequence numbers or advance polling cursors.
- Produces: session-level `browser_binding_id` retained until terminal/released/invalid event.

- [ ] **Step 1: Write failing clone/sequence/binding tests**

Assert `structuredClone(buildStartTurnDto(reactiveState,...))` succeeds. Reproduce backend cursor N, local decision, then backend `turn_status` N+1; assert N+1 applies and cursor advances only on backend event. Feed `approval_required(browser_binding_id)`, then approval decision; assert binding remains until a terminal/released event.

- [ ] **Step 2: Verify RED**

```bash
cd app && node --test src/renderer/utils/agentWorkbenchState.test.js
cd .. && node --test tests/agent-workbench-navigation.test.js
```

Expected: reactive model clone, cursor collision, and lost binding tests fail.

- [ ] **Step 3: Implement explicit plain DTOs and authoritative event handling**

Copy `provider_id`, `model_id`, `mode`, message text, and opaque attachment IDs into a new plain object before IPC. After approval decision, poll backend immediately or apply a sequence-zero UI-only event that does not touch cursor/seen sets. Store binding on the session and clear only on authoritative terminal/binding lifecycle events.

- [ ] **Step 4: Verify GREEN**

Run the RED commands plus:

```bash
cd app && npm test
```

Expected: all App tests pass with no `DataCloneError` reproduction.

- [ ] **Step 5: Commit**

```bash
git add app/src/renderer/views/AgentWorkbench.vue app/src/renderer/utils/agentWorkbenchState.js app/src/renderer/utils/agentWorkbenchState.test.js tests/agent-workbench-navigation.test.js
git commit -m "fix(agent): preserve workbench event authority"
```

### Task 8: Make Screencast Handoff and Real-window Focus Race-safe

**Files:**
- Modify: `app/src/screencastPump.js`
- Modify: `app/src/screencastPump.test.js`
- Modify: `app/src/browserMediaManager.js`
- Modify: `app/src/browserMediaManager.test.js`
- Modify: `app/src/main.js`
- Modify: `app/src/renderer/views/BrowserWorkspace.vue`
- Modify: `app/src/renderer/utils/browserViewport.js`
- Modify: `app/src/renderer/utils/browserViewport.test.js`
- Modify: `tests/browser-screencast-ipc.test.js`

**Interfaces:**
- Produces: early ports buffered by `subscriptionId` until invoke result claims them.
- Produces: `open-real-window` authorization independent of a still-running pump, then pause bound run and activate the exact binding target before stopping media.

- [ ] **Step 1: Write failing timing/handoff tests**

Simulate MessagePort arrival before `start-watch` resolves and assert it attaches later. Simulate valid watch → open real window → stop and assert owner validation succeeds, bound run pause is requested, and exact target activation/focus occurs. Add a timeout test asserting CONNECTING WebSocket is explicitly closed/terminated.

- [ ] **Step 2: Verify RED**

```bash
node --test app/src/screencastPump.test.js app/src/browserMediaManager.test.js app/src/renderer/utils/browserViewport.test.js tests/browser-screencast-ipc.test.js
```

Expected: early port is discarded, stop/open contract fails, exact focus is absent, and CONNECTING socket survives timeout.

- [ ] **Step 3: Implement buffered claim and binding-scoped handoff**

Register listener before invoke, retain unknown ports for a bounded timeout keyed by subscription ID, attach once claimed, and close stale entries. Authorize real-window from sender-bound short-lived ownership/bootstrap rather than active pump existence. Pause the owning run through Gateway, activate exact target using Main-only CDP bootstrap, then stop media and expose Chrome. Close sockets on every connect timeout/abort path.

- [ ] **Step 4: Verify GREEN**

Run the RED command plus:

```bash
node --test tests/browser-workspace-ui.test.js
```

Expected: all race, focus, and workspace contract tests pass.

- [ ] **Step 5: Commit**

```bash
git add app/src/screencastPump.js app/src/screencastPump.test.js app/src/browserMediaManager.js app/src/browserMediaManager.test.js app/src/main.js app/src/renderer/views/BrowserWorkspace.vue app/src/renderer/utils/browserViewport.js app/src/renderer/utils/browserViewport.test.js tests/browser-screencast-ipc.test.js
git commit -m "fix(browser): make media handoff race safe"
```

### Task 9: Add Secure Attachment Staging, Persistence, and Worker References

**Files:**
- Create: `core/agent/attachments.py`
- Create: `tests/test_agent_attachments.py`
- Modify: `core/agent/store.py`
- Modify: `core/agent/service.py`
- Modify: `core/api_server.py`
- Modify: `app/src/main.js`
- Modify: `app/src/preload.js`
- Modify: `app/agent-worker/src/runtimeAdapter.mjs`
- Create: `app/agent-worker/src/runtimeAdapter.test.mjs`
- Modify: `tests/test_agent_api.py`

**Interfaces:**
- Produces: staged attachment record `{attachment_id, session_id, sanitized_name, media_type, size, sha256, relative_path, state}`.
- Produces: Main IPC file picker/stager returning renderer-safe DTOs and turn request field `attachment_ids: string[]`.
- Produces: Worker attachment references containing safe metadata and Gateway read capability, never absolute paths or arbitrary file-read power.

- [ ] **Step 1: Write failing limits/security/lifecycle tests**

Test all allowed extensions/MIME pairs and reject executable/disguised files, folders, more than 10 files, and any file over 20 MiB. Test sanitized filenames, content hash, traversal/symlink rejection, session ownership, duplicate IDs, terminal cleanup, restart persistence, and public DTO serialization without absolute paths. Test Worker receives only attachment refs/capabilities.

- [ ] **Step 2: Verify RED**

```bash
PYTHONPATH=. python3 -m unittest tests.test_agent_attachments tests.test_agent_api -v
node --test app/agent-worker/src/runtimeAdapter.test.mjs
```

Expected: attachment routes/store/capabilities do not exist.

- [ ] **Step 3: Implement the attachment pipeline**

Copy selected files into a runtime-root staging directory using generated IDs and `O_NOFOLLOW`/resolved containment checks where available. Persist metadata transactionally. Bind IDs to session/turn, validate count/size/type before enqueue, and expose only narrowly-scoped content access to the Worker for the referenced turn. Make cancellation/terminal retention policy deterministic and covered by tests.

- [ ] **Step 4: Verify GREEN**

Run the RED command plus:

```bash
node --test tests/agent-workbench-navigation.test.js
```

Expected: backend and IPC attachment contracts pass.

- [ ] **Step 5: Commit**

```bash
git add core/agent/attachments.py tests/test_agent_attachments.py core/agent/store.py core/agent/service.py core/api_server.py app/src/main.js app/src/preload.js app/agent-worker/src/runtimeAdapter.mjs app/agent-worker/src/runtimeAdapter.test.mjs tests/test_agent_api.py
git commit -m "feat(agent): add secure turn attachments"
```

### Task 10: Rebuild the Composer Rail and Attachment Preview UX

**Files:**
- Create: `app/src/renderer/components/AgentAttachmentTray.vue`
- Create: `app/src/renderer/utils/agentAttachments.js`
- Create: `app/src/renderer/utils/agentAttachments.test.js`
- Modify: `app/src/renderer/views/AgentWorkbench.vue`
- Create: `app/src/renderer/components/AgentComposer.vue`
- Create: `app/src/renderer/components/AgentThread.vue`
- Modify: `app/src/renderer/components/AgentApprovalCard.vue`
- Modify: `tests/agent-workbench-navigation.test.js`
- Modify: `tests/browser-workspace-ui.test.js`

**Interfaces:**
- Consumes: Task 9 safe attachment IPC and DTOs.
- Produces: centered `.agent-conversation-rail` shared by thread/composer and a footer containing attach, `auto`, combined provider/model, and send controls.

- [ ] **Step 1: Write failing component/state contracts**

Assert top header has no mode/provider/model selectors; composer footer has attachment, mode, combined model selector, and send in that order. Assert collapsed workspace rail max width is between 820 and 900 px and is bottom-centered. Test image thumbnails, document/sheet file cards, name/type/size/remove, 10-file/20-MiB messages, picker cancel, remove, retry, and successful send clearing staged UI state.

- [ ] **Step 2: Verify RED**

```bash
node --test app/src/renderer/utils/agentAttachments.test.js tests/agent-workbench-navigation.test.js tests/browser-workspace-ui.test.js
```

Expected: disabled placeholder button, header selectors, missing preview tray, and current full-width alignment fail.

- [ ] **Step 3: Implement Codex-referenced layout and interactions**

Use one 860 px max-width rail for empty, active, approval, and attachment states. Keep composer sticky/bottom-centered without covering messages. Render object-URL image thumbnails and compact document cards, revoke previews on removal/unmount, and show per-file errors without discarding valid files. Put `auto` and `provider · model` below the textarea; keep new session in header.

- [ ] **Step 4: Verify GREEN and build**

```bash
node --test app/src/renderer/utils/agentAttachments.test.js tests/agent-workbench-navigation.test.js tests/browser-workspace-ui.test.js
cd app && npm test && npm run vite:build
```

Expected: tests and Vite build pass.

- [ ] **Step 5: Commit**

```bash
git add app/src/renderer/components/AgentAttachmentTray.vue app/src/renderer/utils/agentAttachments.js app/src/renderer/utils/agentAttachments.test.js app/src/renderer/views/AgentWorkbench.vue app/src/renderer/components/AgentComposer.vue app/src/renderer/components/AgentThread.vue app/src/renderer/components/AgentApprovalCard.vue tests/agent-workbench-navigation.test.js tests/browser-workspace-ui.test.js
git commit -m "feat(agent): add centered attachment composer"
```

### Task 11: Close Remaining Minor and Build-gate Findings

**Files:**
- Modify: `app/src/renderer/App.vue`
- Modify: `app/src/renderer/components/AgentApprovalCard.vue`
- Modify: `app/src/renderer/components/BrowserViewport.vue`
- Modify: `app/scripts/agent-build-gates.js`
- Modify: `app/scripts/agent-build-gates.test.js`
- Modify: `app/THIRD_PARTY_NOTICES.txt`
- Modify: `core/agent/capabilities/scripts.py`
- Modify: `core/browser_workspace/concurrency.py`
- Modify: `tests/test_agent_c1_tools.py`
- Modify: `tests/test_browser_concurrency.py`
- Modify: `tests/test_agent_api.py`
- Modify: `tests/browser-workspace-ui.test.js`

**Interfaces:**
- Produces: split preference updates that do not overwrite the last expanded width; approval actions have one in-flight state; user copy avoids CDP engineering terms.
- Produces: build gates that fail when renderer output is absent, use executable performance assertions, and label notices as a smoke inventory rather than legal completeness.

- [ ] **Step 1: Write failing regression tests for each Minor group**

Add tests for real bootstrap secret exclusion using an exact known key; direct-start rejection and `params_schema_hash` revalidation; site-lock acquisition before global slot retention; split-width preservation; approval double-click suppression; human-readable browser errors; missing `dist/renderer` hard failure; executable queue/frame budget checks; and accurate notice wording.

- [ ] **Step 2: Verify RED**

```bash
PYTHONPATH=. python3 -m unittest tests.test_agent_c1_tools tests.test_browser_concurrency tests.test_agent_api -v
node --test app/scripts/agent-build-gates.test.js tests/browser-workspace-ui.test.js
```

Expected: at least one assertion fails for every listed Minor group before implementation.

- [ ] **Step 3: Implement minimal hardening**

Remove the library direct-run escape, verify schema hash at claim/run, avoid holding a global slot while waiting on a site lock, preserve expanded split preference, disable all approval buttons while a decision is pending, translate CDP errors to browser-preview language, and make build gates inspect real output/runtime behavior. Keep notice scope explicit.

- [ ] **Step 4: Verify GREEN and package gates**

```bash
PYTHONPATH=. python3 -m unittest tests.test_agent_c1_tools tests.test_browser_concurrency tests.test_agent_api -v
node --test app/scripts/agent-build-gates.test.js tests/browser-workspace-ui.test.js
cd app && node scripts/agent-build-gates.js
```

Expected: tests and gates pass without empty renderer scans.

- [ ] **Step 5: Commit**

```bash
git add app/src/renderer/App.vue app/src/renderer/components/AgentApprovalCard.vue app/src/renderer/components/BrowserViewport.vue app/scripts/agent-build-gates.js app/scripts/agent-build-gates.test.js app/THIRD_PARTY_NOTICES.txt core/agent/capabilities/scripts.py core/browser_workspace/concurrency.py tests/test_agent_c1_tools.py tests/test_browser_concurrency.py tests/test_agent_api.py tests/browser-workspace-ui.test.js
git commit -m "fix(agent): close clean-room hardening debt"
```

### Task 12: Run Full Gates, Live Electron Acceptance, and Whole-branch Review

**Files:**
- Modify: `docs/superpowers/verification/2026-07-12-agent-browser-workspace.md`
- Create: `.superpowers/sdd/clean-room-remediation-live-acceptance.md` (ignored evidence)
- Modify: `.superpowers/sdd/progress.md` (ignored ledger)

**Interfaces:**
- Produces: fresh automated gate output, live Electron evidence, final review package, and explicit G1/G2 verdicts.

- [ ] **Step 1: Run repository-wide automated verification**

```bash
PYTHONPATH=. python3 -m unittest discover -s tests -p 'test_*.py' -v
node --test tests/*.test.js
cd app && npm audit --omit=dev && npm test && npm run vite:build
cd app && node scripts/build-agent-worker.mjs && node dist/agent-worker/index.cjs --self-test && node scripts/agent-build-gates.js
git diff --check "$(git merge-base main HEAD)"..HEAD
```

Expected: zero failures, zero production audit vulnerabilities, Worker protocol `agent-worker.v1`, and clean diff check.

- [ ] **Step 2: Run focused real-path regressions**

In the isolated development data/userData roots, launch the current branch backend, Vite, and Electron shell. Without printing a key, verify provider save/test/model refresh and a real 1XM streaming turn. Verify the turn no longer throws `An object could not be cloned`, approval status advances from backend events, and BrowserBinding remains visible after approval.

- [ ] **Step 3: Run visual and attachment acceptance**

At expanded 40/60 and collapsed/narrow states, capture evidence showing the centered 860 px rail, bottom composer, footer selectors, browser-panel state restoration, image thumbnail, PDF/TXT/MD/CSV/XLSX cards, remove/retry, 10-file limit, and 20-MiB rejection. Confirm Renderer DevTools contains no absolute path, key, target ID/generation, or CDP WebSocket.

- [ ] **Step 4: Run browser handoff/performance checks**

Verify early watch/start churn, task switching, collapse/reopen, and “在真实 Chrome 中打开” pause/focus the exact target. Run the 30-minute local macOS CPU/RSS/frames/drops capture if the environment is stable; record actual values and do not fabricate Windows/notarization evidence.

- [ ] **Step 5: Dispatch final whole-branch review and resolve findings**

Generate:

```bash
MERGE_BASE=$(git merge-base main HEAD)
/Users/xingyicheng/.codex/plugins/cache/openai-curated-remote/superpowers/6.1.1/skills/subagent-driven-development/scripts/review-package "$MERGE_BASE" HEAD
```

Use the most capable reviewer with the full constraints and outstanding Minor ledger. Return every Critical/Important to a fix implementer and re-review until both spec and quality verdicts approve. Re-run Step 1 after the final fix.

- [ ] **Step 6: Update durable verification and commit only tracked documentation changes**

Record exact commands/counts, live evidence path, G1 verdict, and remaining real G2 blockers. Never stage ignored evidence/runtime directories.

```bash
git add docs/superpowers/verification/2026-07-12-agent-browser-workspace.md
git commit -m "docs(agent): record clean-room remediation evidence"
```

## Plan Self-review Checklist

- Every Critical/Important finding and user-reported defect maps to a task in the coverage table.
- Provider Fake-IP behavior uses an explicit proxy route, not CIDR whitelisting, and the real Worker streaming path uses the same route.
- Approval evidence is exact-target and authenticated; no focused-tab fallback or public bearer URL remains.
- Attachments enforce the confirmed formats, count, size, folder rejection, opaque IDs, and safe previews.
- Frontend fixes cover cloneability, backend sequence authority, persistent binding, centered collapsed layout, composer footer placement, and Codex-like preview cards.
- Each implementation task contains explicit RED/GREEN commands, file scope, interface boundary, and commit command.
- No task authorizes push/PR/merge or claims G2 without real Windows/notarization evidence.
