# Agent Browser Workspace Final Dual-Review Closure Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Close every valid finding from the independent Codex and Grok whole-branch reviews at `cd3d0076`, then restore a reviewable G1 state without weakening the existing security boundaries.

**Architecture:** Keep FastAPI `AgentService` as the only approval orchestration authority, keep Electron Main as the privileged bridge, and expose only explicitly safe approval fields to Renderer. Internet-provider direct routes must target global unicast addresses, while preload HTTP fallback must remain loopback-only even when query/localStorage is attacker-controlled.

**Tech Stack:** Python 3 / FastAPI / SQLite / `unittest`, Electron Main + preload / Node test runner, Vue 3 Renderer.

## Global Constraints

- Do not read, print, log, persist in reports, or expose any Agent Key or provider credential.
- Do not delete, clean, stage, or otherwise mutate `.crawshrimp-dev-agent-browser/` or `.electron-user-data-agent-browser/`.
- `browser_binding_id` is a public opaque cross-layer identifier; `target_id`, CDP/WebSocket data, runtime/target/browser generations, nonce, credentials, tokens, and local paths remain private.
- `author.install_adapter` remains development-zone only, copy-only, exact-server-hash-bound, no-overwrite, and human `allow_once` only; reject, expiry, cancel, interrupt, late allow, duplicate decision, and `allow_session` must not install.
- Public adapter approval may expose only `adapter_id`, `version`, relative `files`, and the server-computed `content_hash`; generic `artifact_hash` and `evidence_hash` remain filtered.
- Internet-profile direct egress may use only global unicast IP addresses; loopback proxy mode remains independent of target DNS.
- Preload token-bearing HTTP fallback may target only `http://127.0.0.1:<port>`, `http://localhost:<port>`, or `http://[::1]:<port>` and may not accept absolute request URLs.
- Every behavior change follows strict RED -> verify expected failure -> minimal GREEN -> focused regression -> commit.
- G2 remains explicitly blocked until real Windows x64 and macOS notarization/release evidence exists; local G1 work must not claim those external gates.

---

### Task 1: Route Adapter Installation Decisions Through AgentService

**Files:**
- Modify: `core/api_server.py:7084-7104`
- Modify: `tests/test_agent_author_tools.py:310-505`

**Interfaces:**
- Consumes: `AgentService.decide_approval(approval_id: str, decision: str) -> dict`.
- Produces: one product decision path for generic, prepared, and `author.install_adapter` approvals.

- [ ] **Step 1: Write failing product-route regression tests**

Add async tests that start a real `author_install_adapter` tool, wait for its pending ticket, set `api_server.agent_service` to the test service, and decide through `api_server.decide_agent_approval`:

```python
async def _decide_through_product_route(self, approval_id: str, decision: str):
    from core import api_server
    original = api_server.agent_service
    api_server.agent_service = self.service
    try:
        return await api_server.decide_agent_approval(
            approval_id,
            api_server.AgentApprovalDecisionRequest(decision=decision),
        )
    finally:
        api_server.agent_service = original
```

Cover `allow_once` completing and installing, `reject` failing the pending tool with `approval_rejected` and no adapter directory, and `allow_session` raising the route's invalid-decision error without a grant or install. Assert the waiter is actually completed/failed rather than relying only on ticket state.

- [ ] **Step 2: Run RED and confirm the real failure**

Run:

```bash
PYTHONPATH=. python3 -m unittest \
  tests.test_agent_author_tools.AgentAuthorInstallApprovalTests.test_product_route_allow_once_wakes_install_waiter \
  tests.test_agent_author_tools.AgentAuthorInstallApprovalTests.test_product_route_reject_fails_install_waiter \
  tests.test_agent_author_tools.AgentAuthorInstallApprovalTests.test_product_route_rejects_allow_session -v
```

Expected: the current route leaves allow/reject waiters unfinished and accepts `allow_session` through raw `ApprovalService`.

- [ ] **Step 3: Make the API route use the orchestration authority**

Replace the prepared-intent/raw-service split with the single delegation:

```python
service = _get_agent_service()
return await service.decide_approval(approval_id, req.decision)
```

Keep the existing HTTP error mapping for missing, conflict, expired, runtime, and invalid decisions.

- [ ] **Step 4: Run GREEN and focused approval suites**

Run the RED command again, then:

```bash
PYTHONPATH=. python3 -m unittest \
  tests.test_agent_author_tools.AgentAuthorInstallApprovalTests \
  tests.test_agent_approvals \
  tests.test_agent_approval_orchestration -v
```

Expected: all pass, with no installation on reject/allow-session and no new warnings.

- [ ] **Step 5: Commit**

```bash
git add core/api_server.py tests/test_agent_author_tools.py
git commit -m "fix(agent): route install decisions through service"
```

---

### Task 2: Preserve Public Approval Binding and Adapter Audit Details

**Files:**
- Modify: `core/agent/event_dto.py:40-130`
- Modify: `tests/test_agent_api.py`
- Modify: `app/src/agentEventsMain.js:5-36`
- Modify: `app/src/agentEventDto.js:36-115`
- Modify: `app/src/agentEventsMain.test.js`
- Modify: `app/src/agentEventDto.test.js`
- Modify: `app/src/renderer/components/AgentApprovalCard.vue`
- Modify: `tests/browser-workspace-ui.test.js`

**Interfaces:**
- Consumes: Gateway `approval_required` payloads and `reduceAgentEvents()`.
- Produces: Renderer-safe approval payload containing opaque binding plus bounded adapter descriptor fields.

- [ ] **Step 1: Write failing joined and DTO regressions**

Add tests proving:

```javascript
const protectedEvents = await protect([approvalEvent])
const state = reduceAgentEvents(emptyAgentWorkbenchState(), protectedEvents)
assert.equal(protectedEvents[0].payload.browser_binding_id, 'bb-public')
assert.equal(state.sessions['local-agent-session'].browser_binding_id, 'bb-public')
```

The test must flow through `createProtectAgentEventsForRenderer()` and `reduceAgentEvents()` rather than feeding a raw event directly to the reducer. Also assert an `author.install_adapter` event preserves `adapter_id`, `version`, relative `files`, and `content_hash`, while stripping `artifact_hash`, `evidence_hash`, `target_id`, generations, nonce, credentials, paths, and CDP/WebSocket fields. Add the matching Python public-event test.

- [ ] **Step 2: Write failing approval-card contract tests**

Require neutral fallbacks and a visible adapter review block:

```text
需要确认的操作
范围未提供
影响未提供
适配器 / 版本 / 文件 / 内容哈希
```

Require the file preview to show at most 20 entries plus an overflow count, and require the hash to be text-only (never used as a URL or filesystem path).

- [ ] **Step 3: Run RED**

Run:

```bash
node --test \
  app/src/agentEventsMain.test.js \
  app/src/agentEventDto.test.js \
  app/src/renderer/utils/agentWorkbenchState.test.js \
  tests/browser-workspace-ui.test.js
PYTHONPATH=. python3 -m unittest tests.test_agent_api -v
```

Expected: the binding and adapter descriptor assertions fail; current Temu/Excel fallback assertions fail.

- [ ] **Step 4: Implement the narrow public field policy**

Stop deleting `browser_binding_id` in Main. Add exactly these approval allowlist entries in Python and JavaScript:

```text
browser_binding_id, adapter_id, version, files, content_hash
```

Do not weaken the recursive forbidden-key policy and do not allow `artifact_hash` or `evidence_hash`.

- [ ] **Step 5: Render a bounded, neutral approval card**

Use computed values equivalent to:

```javascript
const adapterFiles = computed(() => (
  Array.isArray(props.approval?.files)
    ? props.approval.files.map(String).filter(Boolean).slice(0, 20)
    : []
))
const adapterFileOverflowCount = computed(() => Math.max(0, (props.approval?.files?.length || 0) - 20))
```

Render adapter id, version, file entries, overflow count, and `content_hash` only when `canonical_tool === 'author.install_adapter'`. Replace the Temu/Excel defaults with the exact neutral Chinese fallbacks from Step 2.

- [ ] **Step 6: Run GREEN and UI-focused suites**

Run the RED commands again, then:

```bash
node --test tests/agent-workbench-navigation.test.js tests/browser-screencast-ipc.test.js
cd app && npm test
```

Expected: all pass and structured-clone assertions remain green.

- [ ] **Step 7: Commit**

```bash
git add core/agent/event_dto.py tests/test_agent_api.py \
  app/src/agentEventsMain.js app/src/agentEventDto.js \
  app/src/agentEventsMain.test.js app/src/agentEventDto.test.js \
  app/src/renderer/components/AgentApprovalCard.vue tests/browser-workspace-ui.test.js
git commit -m "fix(agent): preserve auditable approval context"
```

---

### Task 3: Reject Non-Global Internet Provider Targets

**Files:**
- Modify: `core/agent/provider_network.py:39-41`
- Modify: `tests/test_agent_provider_network.py`

**Interfaces:**
- Consumes: `ipaddress.ip_address(address)`.
- Produces: `is_forbidden_internet_ip(address)` that is true for every non-global address.

- [ ] **Step 1: Write failing special-address tests**

Add resolver and literal cases for `100.64.1.2`, positive controls for `8.8.8.8` and `2606:4700:4700::1111`, and a proxy-mode test proving target DNS is still skipped.

- [ ] **Step 2: Run RED**

```bash
PYTHONPATH=. python3 -m unittest tests.test_agent_provider_network -v
```

Expected: CGNAT resolver/literal cases are accepted on the current implementation and fail the new assertions.

- [ ] **Step 3: Enforce global-unicast direct egress**

Implement the minimal predicate:

```python
def is_forbidden_internet_ip(address: str) -> bool:
    return not ipaddress.ip_address(address).is_global
```

Do not move target DNS resolution ahead of the loopback-proxy branch.

- [ ] **Step 4: Run GREEN and provider regressions**

```bash
PYTHONPATH=. python3 -m unittest \
  tests.test_agent_provider_network \
  tests.test_agent_providers \
  tests.test_agent_api -v
```

Expected: all pass with proxy and public IPv4/IPv6 controls intact.

- [ ] **Step 5: Commit**

```bash
git add core/agent/provider_network.py tests/test_agent_provider_network.py
git commit -m "fix(agent): require global provider targets"
```

---

### Task 4: Restrict Preload HTTP Fallback to Loopback

**Files:**
- Create: `app/src/preloadApiSecurity.js`
- Create: `app/src/preloadApiSecurity.test.js`
- Modify: `app/src/preload.js:1-90`

**Interfaces:**
- Produces: `normalizeLocalApiBase(value, fallback)` and `buildLocalApiUrl(base, requestPath)` as CommonJS pure helpers.
- Consumes: safe helpers from preload without exposing API tokens to Renderer.

- [ ] **Step 1: Write failing pure boundary tests**

Cover accepted origins:

```text
http://127.0.0.1:18765
http://localhost:18765
http://[::1]:18765
```

Cover rejected bases: HTTPS, remote host, credentials, missing explicit port, path/query/hash suffixes, `0.0.0.0`, subdomains such as `localhost.evil.test`, and malformed URLs. Cover rejected request paths: absolute `http://`/`https://`, scheme-relative `//evil`, and backslash variants. Cover a normal relative API path with query.

- [ ] **Step 2: Run RED**

```bash
node --test app/src/preloadApiSecurity.test.js
```

Expected: module-not-found before the helper exists.

- [ ] **Step 3: Implement the pure safe URL helpers**

`normalizeLocalApiBase` must parse with `new URL`, require protocol `http:`, an explicit valid port, no username/password/path/query/hash, and hostname exactly `127.0.0.1`, `localhost`, or `[::1]`/`::1`; return the normalized origin or the already-safe fallback. `buildLocalApiUrl` must reject absolute/scheme-relative/backslash paths before concatenating with the safe base.

- [ ] **Step 4: Wire preload storage/query/status through the helpers**

Unsafe query/localStorage bases must be ignored. If stored state is unsafe, remove `crawshrimp.apiBase` immediately. Only normalized safe status/query bases may be stored. `apiCall()` must build every token-bearing URL with `buildLocalApiUrl()`.

- [ ] **Step 5: Run GREEN and preload contracts**

```bash
node --test app/src/preloadApiSecurity.test.js app/src/managedChrome.test.js tests/agent-workbench-navigation.test.js
```

Expected: all pass; no request can carry `X-Crawshrimp-Token` or provider body to a non-loopback origin through fallback.

- [ ] **Step 6: Commit**

```bash
git add app/src/preloadApiSecurity.js app/src/preloadApiSecurity.test.js app/src/preload.js
git commit -m "fix(desktop): confine preload fallback to loopback"
```

---

## Closure Gates

After all four tasks have task-scoped spec and quality approval:

1. Generate a fresh `origin/main..HEAD` review package.
2. Run a new Codex clean-room whole-branch review with the change summary and next-agent prompt.
3. Run a new memory-isolated Grok CLI clean-room whole-branch review without showing it the Codex result.
4. If either review finds a valid Critical or Important issue, run one combined Superpowers fix wave and re-review.
5. Run fresh full Python, root Node, App, audit, Vite, Worker build/self-test, agent build gates, arm64 directory package, packaged Worker self-test, strict codesign, and `git diff --check`.
6. On the unlocked current Electron shell, verify provider/key save, message send clone safety, narrow/collapsed centered composer, footer provider/model controls, and attachment select/preview/delete/clear/unmount.
7. Refresh the tracked change summary and next-agent review prompt with final SHAs, exact evidence, unresolved external G2 gates, and no secrets.
