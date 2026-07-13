# Agent Browser Workspace Dual Review Remediation Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Close every validated Critical/Important and selected Minor from the Codex + Grok full-branch reviews without weakening Gateway authority, exact-target authorization, Renderer DTO isolation, or attachment path isolation.

**Architecture:** Keep Gateway authoritative for approval, prepared intent, provider, attachment, and BrowserBinding state; keep Electron Main authoritative for privileged local process/CDP operations and opaque legacy-tab translation; keep Renderer on product DTOs only. Package and spawn the Worker from one exact real filesystem path, and treat every child-process, IPC, API, and storage boundary as an explicit allowlist.

**Tech Stack:** Python 3.12, FastAPI, SQLite, Node.js test runner, Electron, Vue 3, electron-builder, Pi AI Worker CJS bundle.

## Global Constraints

- Preserve `.crawshrimp-dev-agent-browser/` and `.electron-user-data-agent-browser/`; never stage, delete, clean, or commit them.
- No API key, token, credential, CDP websocket, raw target id, absolute attachment path, PID, or browser profile may reach Renderer DTOs, logs, reports, or committed fixtures.
- Gateway remains the sole authority for sessions, turns, approvals, prepared intents, attachments, providers, and BrowserBinding ownership/generation.
- Renderer trust is never sufficient to authorize a binding or target; `open-real-window` must still pass the Gateway main-token exact-binding checks.
- Session grants keep `browser_binding_id`, `runtime_generation`, and `target_generation`; only volatile screenshot bytes/hash are excluded from stable identity.
- Attachment deletion is attachment-id + session scoped and limited to `state='staged'` under the managed attachment root; no generic delete-path API.
- Provider routing remains fail-closed: proxy must be credential-free loopback HTTP; direct mode rejects private/reserved/Fake-IP targets and cross-origin redirects.
- `author.install_adapter` remains development-zone only, copy-only, static-validated, exact-hash-bound, and no-overwrite; human approval is additive.
- M7/M9 remain accurately documented smoke gates; do not claim semantic forbidden-tool proof or complete license audit.
- Every task follows RED → verify RED → minimal GREEN → focused regression → task commit → independent spec/quality review.

---

### Task 1: Package the Worker at the exact runtime path

**Files:**
- Modify: `app/build.yml`
- Modify: `app/scripts/after-pack.js`
- Modify: `app/scripts/agent-build-gates.js`
- Test: `app/scripts/after-pack.test.js`
- Test: `app/scripts/agent-build-gates.test.js`

**Interfaces:**
- Consumes: built Worker at `app/dist/agent-worker/index.cjs`.
- Produces: packaged real file `${resourcesPath}/agent-worker/index.cjs`, which is the path returned by `getAgentWorkerEntryPath()` in packaged Main.

- [ ] **Step 1: Write the failing packaged-path tests**

Add fixtures that contain `app.asar/dist/agent-worker/index.cjs` but lack `Resources/agent-worker/index.cjs`; assert the post-pack and packaged-artifact gates fail with an exact missing runtime-resource error. Add a green-shape fixture with the extra resource and assert its exact entry can run `--self-test` through the configured Electron/Node executable.

- [ ] **Step 2: Run RED**

Run: `cd app && node --test scripts/after-pack.test.js scripts/agent-build-gates.test.js`

Expected: FAIL because current gates accept ASAR membership without the real spawn path.

- [ ] **Step 3: Implement the minimal packaging alignment**

Add only `dist/agent-worker/**/*` as `extraResources` destination `agent-worker`; keep the ASAR copy if existing supply-chain scans require it. Export a focused `requireAgentWorkerResource(resourcesPath, { selfTest })` helper from `after-pack.js`, call it from afterPack after resources are present, and make `assertPackagedAsarArtifacts` also validate the actual resource path. Do not unpack unrelated application files.

- [ ] **Step 4: Run GREEN and build Worker**

Run: `cd app && node scripts/build-agent-worker.mjs && node --test scripts/after-pack.test.js scripts/agent-build-gates.test.js && node scripts/agent-build-gates.js`

Expected: all pass; the gate names the same path Main spawns.

- [ ] **Step 5: Commit**

Commit message: `fix(agent): package worker at runtime resource path`

### Task 2: Allowlist the Agent Worker process environment

**Files:**
- Modify: `app/src/agentWorkerProcess.js`
- Modify: `app/src/agentWorkerProcess.test.js`

**Interfaces:**
- Consumes: `baseEnv` and Gateway URL.
- Produces: cross-platform execution essentials plus `ELECTRON_RUN_AS_NODE=1` and `AGENT_WORKER_GATEWAY_URL`; no application/proxy/provider secrets.

- [ ] **Step 1: Write the poisoned-environment regression**

Populate `baseEnv` with `CRAWSHRIMP_API_TOKEN`, `CRAWSHRIMP_MAIN_TOKEN`, `AGENT_WORKER_TOKEN`, upper/lowercase proxy variables, provider key lookalikes, and safe Windows/POSIX execution/locale variables. Assert only the documented safe names survive.

- [ ] **Step 2: Run RED**

Run: `cd app && node --test src/agentWorkerProcess.test.js`

Expected: FAIL because secrets and proxy variables are currently copied.

- [ ] **Step 3: Implement a named allowlist**

Build a new object from required process variables (`PATH`, `Path`, `SystemRoot`, `WINDIR`, `ComSpec`, `PATHEXT`, `TEMP`, `TMP`, locale variables and Node certificate variables only if already required by production tests), then inject the two Worker-owned variables. Never copy keys by secret/proxy denylist alone.

- [ ] **Step 4: Run GREEN**

Run: `cd app && node --test src/agentWorkerProcess.test.js`

Expected: all tests pass and poisoned values are absent.

- [ ] **Step 5: Commit**

Commit message: `fix(agent): isolate worker child environment`

### Task 3: Decouple real-window handoff from the media pump

**Files:**
- Modify: `app/src/browserMediaManager.js`
- Modify: `app/src/main.js`
- Modify: `app/src/browserMediaManager.test.js`
- Modify: `tests/browser-screencast-ipc.test.js`

**Interfaces:**
- Consumes: trusted Renderer sender and opaque `browser_binding_id`.
- Produces: Gateway-validated pause + exact-target activation even when no watch exists; stops only a matching active subscription after successful handoff.

- [ ] **Step 1: Replace the old positive expectation with failing recovery tests**

Add tests for trusted sender + valid binding + no active watch; collapsed/stopped watch; mismatched active watch; destroyed/untrusted sender. The first three must reach the Gateway handoff path, while sender failures must stop before it.

- [ ] **Step 2: Run RED**

Run: `cd app && node --test src/browserMediaManager.test.js && cd .. && node --test tests/browser-screencast-ipc.test.js`

Expected: valid no-watch handoff fails with `no active watch subscription`.

- [ ] **Step 3: Implement source authorization and optional media cleanup**

Replace active-watch-derived authorization with `assertTrusted(senderFrame)` at Main entry. Call the main-token Gateway handoff route with the requested binding, activate the private target returned by Gateway, then ask `BrowserMediaManager` to stop a matching active watch if present. Do not return private bootstrap fields.

- [ ] **Step 4: Run GREEN**

Run the same focused commands and expect all pass.

- [ ] **Step 5: Commit**

Commit message: `fix(browser): allow handoff without active screencast`

### Task 4: Make approval decisions transactional and risk-aware

**Files:**
- Modify: `core/agent/service.py`
- Modify: `core/agent/store.py`
- Modify: `core/agent/policy.py`
- Modify: `app/src/renderer/components/AgentApprovalCard.vue`
- Modify: `tests/test_agent_approval_orchestration.py`
- Modify: `tests/test_agent_policy.py`
- Modify: `tests/browser-workspace-ui.test.js`

**Interfaces:**
- Consumes: stored pending approval, awaiting prepared intent, adapter task risk, exact binding/generations.
- Produces: exactly one approval decision; stable session-grant identity for the current exact target; declared risk in ticket/public payload.

- [ ] **Step 1: Write three focused failing regressions**

Add: (a) allow then reject while dispatching/dispatched returns conflict and does not stop the run; concurrent allow/reject yields exactly one winner, (b) different screenshot hash with identical adapter/task/params/binding/generations reuses the session grant, while any binding/generation change does not, and (c) declared `irreversible` task risk rejects `allow_session` but permits `allow_once`.

- [ ] **Step 2: Run RED**

Run: `PYTHONPATH=. python3 -m unittest tests.test_agent_approval_orchestration tests.test_agent_policy -v`

Expected: the new cases fail on broad reject claim, evidence hash identity, and hardcoded risk.

- [ ] **Step 3: Implement the state and identity fixes**

Add one `BEGIN IMMEDIATE` store method that transitions reject only when approval is `pending` and intent is `awaiting_approval`; report `ApprovalStateConflict` otherwise. Keep dispatching/dispatched claims only for cancel/interrupt/expiry/recovery. Obtain task risk from the claimed catalog task via `task_risk`, persist it in approval and public payload, and remove only `evidence_hash` from `_prepared_session_grant_identity` while retaining binding/runtime/target generation.

- [ ] **Step 4: Tighten the product copy**

Change the secondary action text and matching UI spec assertion to `本会话允许当前目标同类操作`, making the exact-target scope visible.

- [ ] **Step 5: Run GREEN**

Run: `PYTHONPATH=. python3 -m unittest tests.test_agent_approval_orchestration tests.test_agent_policy -v && node --test tests/browser-workspace-ui.test.js`

Expected: all pass; explicit cancel-after-dispatch tests remain green.

- [ ] **Step 6: Commit**

Commit message: `fix(agent): serialize approval decisions and risk policy`

### Task 5: Close staged attachment retention

**Files:**
- Modify: `core/agent/attachments.py`
- Modify: `core/agent/store.py`
- Modify: `core/agent/service.py`
- Modify: `core/api_server.py`
- Modify: `app/src/main.js`
- Modify: `app/src/preload.js`
- Modify: `app/src/renderer/components/AgentComposer.vue`
- Modify: `app/src/renderer/utils/agentAttachments.js`
- Modify: `tests/test_agent_attachments.py`
- Modify: `tests/test_agent_api.py`
- Modify: `app/src/renderer/utils/agentAttachments.test.js`

**Interfaces:**
- Consumes: session id + opaque attachment ids.
- Produces: idempotent staged-only delete and bounded TTL GC; bound-turn cleanup semantics unchanged.

- [ ] **Step 1: Write failing service/API/UI tests**

Cover single tray removal, clear/unmount of unsent selections, retry after already deleted, cross-session id rejection, bound attachment refusal, TTL cleanup of old staged rows, and terminal cleanup isolation.

- [ ] **Step 2: Run RED**

Run: `PYTHONPATH=. python3 -m unittest tests.test_agent_attachments tests.test_agent_api -v && cd app && node --test src/renderer/utils/agentAttachments.test.js`

Expected: delete/GC calls do not exist and files remain.

- [ ] **Step 3: Implement staged-only lifecycle APIs**

Add store/service methods that verify session ownership and `state='staged'` before deleting managed bytes and marking rows deleted. Add a main-token DELETE endpoint using attachment ids only, run TTL GC at bounded Agent service initialization/recovery, expose a narrow preload API, and have composer remove/clear/unmount delete only currently staged server ids before revoking preview URLs. Failed cleanup may be reported locally but must not resurrect tray entries.

- [ ] **Step 4: Run GREEN**

Run the same focused commands and expect all pass.

- [ ] **Step 5: Commit**

Commit message: `fix(agent): clean abandoned staged attachments`

### Task 6: Replace public CDP target ids with opaque tab references

**Files:**
- Create: `app/src/opaqueTabRefs.js`
- Create: `app/src/opaqueTabRefs.test.js`
- Modify: `app/src/main.js`
- Modify: `app/src/renderer/views/TaskRunner.vue`
- Modify: `core/agent/capabilities/chrome.py`
- Modify: `tests/test_agent_c1_tools.py`
- Modify: `tests/agent-browser-security.test.js`

**Interfaces:**
- Consumes: raw target id inside Main only.
- Produces: short-lived, sender-scoped `tab_ref` for legacy Renderer; Main resolves it immediately before `/tasks/.../probe|run`; Agent `chrome.list_tabs` exposes only type/title/url.

- [ ] **Step 1: Write failing leak and scope tests**

Assert `getCurrentChromeTab` returns `tab_ref` without `id/target_id`; the ref cannot be used by another sender, after expiry, or twice if configured one-shot; probe/run translate it to the original raw id only in Main. Assert `chrome.list_tabs` output contains no target id or CDP-looking value.

- [ ] **Step 2: Run RED**

Run: `cd app && node --test src/opaqueTabRefs.test.js && cd .. && PYTHONPATH=. python3 -m unittest tests.test_agent_c1_tools -v && node --test tests/agent-browser-security.test.js`

Expected: public DTOs still contain raw ids.

- [ ] **Step 3: Implement the opaque translation**

Use random `tabref_` tokens stored only in Main with target id, sender identity, and short expiry; purge on expiry/window close. Return `{tab_ref,title,url}` to Renderer. Rename local variables to `currentTabRef`; resolve before backend calls and never place the ref in logs. Remove `id` from the canonical Agent tool output because no Agent tool accepts it as a selector.

- [ ] **Step 4: Run GREEN**

Run the same focused commands and expect all pass; legacy current-tab task execution tests must still prove the backend receives the exact internal target.

- [ ] **Step 5: Commit**

Commit message: `fix(browser): hide target ids behind opaque tab refs`

### Task 7: Normalize every Renderer/API public DTO

**Files:**
- Create: `app/src/agentEventDto.js`
- Create: `app/src/agentEventDto.test.js`
- Modify: `app/src/main.js`
- Modify: `core/agent/approvals.py`
- Modify: `core/api_server.py`
- Modify: `tests/test_agent_api.py`
- Modify: `tests/agent-workbench-navigation.test.js`

**Interfaces:**
- Consumes: stored worker events and internal approval tickets.
- Produces: clone-safe public event/approval/diagnostic results with explicit allowed fields.

- [ ] **Step 1: Write failing DTO poison tests**

Inject nested `path`, `target_id`, generation, websocket, token, api-key and credential-like keys into non-approval worker events; assert Renderer output excludes them while known text/status/progress/tool fields survive. Assert `/agent/approvals` omits nonce/private generation/evidence binding, and diagnostic IPC omits absolute path.

- [ ] **Step 2: Run RED**

Run: `cd app && node --test src/agentEventDto.test.js && cd .. && PYTHONPATH=. python3 -m unittest tests.test_agent_api -v && node --test tests/agent-workbench-navigation.test.js`

Expected: poison fields and raw ticket/path are visible.

- [ ] **Step 3: Implement public shaping**

Add explicit known-event payload allowlists and a recursive forbidden-key fallback for unknown events, preserving only JSON/structured-clone primitives. Keep full payloads in SQLite for server-side audit. Add `ApprovalService.public_ticket()` and return it only at the generic issue endpoint. Change diagnostic IPC to `{ok:true}`.

- [ ] **Step 4: Run GREEN**

Run the same focused commands and expect all pass.

- [ ] **Step 5: Commit**

Commit message: `fix(agent): normalize renderer and approval DTOs`

### Task 8: Fix provider IPv6, compat, and disabled-state edges

**Files:**
- Modify: `core/agent/provider_network.py`
- Modify: `core/agent/providers.py`
- Modify: `app/agent-worker/src/runtimeAdapter.mjs`
- Modify: `app/agent-worker/src/index.mjs`
- Modify: `tests/test_agent_providers.py`
- Modify: `app/agent-worker/test/runtimeAdapter.test.mjs`

**Interfaces:**
- Consumes: validated provider config and proxy environment.
- Produces: bracket-correct IPv6 proxy route, compat-driven tool-choice payload, disabled-provider fail closed.

- [ ] **Step 1: Write failing edge-case tests**

Cover `[::1]` proxy success, non-loopback IPv6 rejection, IPv4 unchanged, custom `flat_name`, custom `openai_nested`, 1XM unchanged, and disabled provider bootstrap failure without fallback.

- [ ] **Step 2: Run RED**

Run: `PYTHONPATH=. python3 -m unittest tests.test_agent_providers -v && cd app && node --test agent-worker/test/runtimeAdapter.test.mjs`

Expected: IPv6 reconstruction, custom flat compat, and disabled bootstrap cases fail.

- [ ] **Step 3: Implement minimal provider fixes**

Centralize host formatting so IPv6 literals are bracketed only when reconstructing URLs. Reject `enabled is False` before credential/network resolution. Change `adaptProviderPayload` to consume `{providerId, compat}` (or the selected model) and flatten only for `compat.tool_choice_style === 'flat_name'`, keeping 1XM seeded compat as data rather than a hardcoded id branch.

- [ ] **Step 4: Run GREEN**

Run the same focused commands and expect all pass.

- [ ] **Step 5: Commit**

Commit message: `fix(agent): harden provider compatibility edges`

### Task 9: Require human approval for Adapter installation

**Files:**
- Modify: `core/agent/capabilities/author.py`
- Modify: `core/agent/service.py`
- Modify: `tests/test_agent_author_tools.py`
- Modify: `tests/test_agent_c1_tools.py`
- Modify: `app/src/renderer/components/AgentApprovalCard.vue`

**Interfaces:**
- Consumes: session-bound artifact ref, server-computed validation report/content hash, development-zone tool call.
- Produces: approval event containing public hash/diff summary; install occurs only after a matching human allow decision.

- [ ] **Step 1: Write failing end-to-end approval tests**

Start `author.install_adapter` in development zone and assert it waits at `approval_required`; verify model-supplied fake `approved_hash` cannot install, reject/expiry/cancel leave adapters unchanged, allow once installs the exact validated hash, and repeated idempotency does not install twice. Assert production development-zone false still hides the tool.

- [ ] **Step 2: Run RED**

Run: `PYTHONPATH=. python3 -m unittest tests.test_agent_author_tools tests.test_agent_c1_tools -v`

Expected: current direct install completes before any approval.

- [ ] **Step 3: Split validate from side effect**

Make `AuthorCapabilities` expose a server-only validated install descriptor and an install method that accepts that descriptor/hash, not an untrusted approval claim. In `AgentService`, issue a generic `ToolInvocation` approval with `local_write/local_only`, exact artifact hash and canonical args; append a public `approval_required` event with file list/diff summary; wait on a bounded in-memory approval waiter backed by persisted ticket state. `decide_approval` for non-prepared tickets wakes the matching waiter only after the store transaction commits. On allow, revalidate the artifact hash immediately before copy/no-overwrite install.

- [ ] **Step 4: Keep the UI scope honest**

For Adapter install approval, disable or reject `allow_session` unless the stored exact-hash grant semantics are explicitly covered by the new tests; `allow_once` must always work and irreversible policy remains unchanged.

- [ ] **Step 5: Run GREEN**

Run the same focused commands and expect all pass.

- [ ] **Step 6: Commit**

Commit message: `fix(agent): require approval before adapter install`

## Final branch verification

- [ ] Run `PYTHONPATH=. python3 -m unittest discover -s tests -p 'test_*.py'`.
- [ ] Run `node --test tests/*.test.js`.
- [ ] Run `cd app && npm test`.
- [ ] Run `cd app && npm audit --omit=dev`.
- [ ] Run `cd app && npm run vite:build`.
- [ ] Run `cd app && node scripts/build-agent-worker.mjs && node dist/agent-worker/index.cjs --self-test && node scripts/agent-build-gates.js`.
- [ ] Build a fresh packaged artifact and run the Worker self-test from the exact packaged `Resources/agent-worker/index.cjs` path.
- [ ] Run `git diff --check "$(git merge-base origin/main HEAD)"..HEAD` and classify all untracked files without touching the two isolated runtime directories.
- [ ] Run a fresh Codex whole-branch review from a new review package.
- [ ] Run a fresh Grok CLI clean-room whole-branch review from the same package but without exposing the Codex report.
- [ ] Adjudicate new findings; Critical/Important return as one fix wave, then repeat verification/review.
