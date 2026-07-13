# Agent Browser Workspace Final Review Hardening Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development to implement this final-review fix wave. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Close the three valid Minor findings from the independent Grok clean-room review at `5d9b741f` without widening product scope or weakening existing G1 security boundaries.

**Architecture:** Keep the existing Provider route, preload fallback, and approval state-machine boundaries. Tighten each at its owning layer: Provider direct routes require global unicast rather than the broader Python `is_global` category, preload test hooks exist only in an explicit test process, and expired pending approvals transition atomically to `expired` before any human decision can approve or grant them.

**Tech Stack:** Python 3 / `ipaddress` / SQLite / `unittest`, Electron CommonJS preload, Node test runner / VM harness.

## Global Constraints

- Do not read, print, log, persist in reports, or expose any Agent Key, provider credential, API token, CDP WebSocket, runtime target, or protected runtime-directory content.
- Do not delete, clean, stage, or otherwise mutate `.crawshrimp-dev-agent-browser/` or `.electron-user-data-agent-browser/`.
- Internet-profile direct egress may use only global unicast IP addresses; loopback proxy mode remains independent of target DNS.
- Preload token-bearing HTTP fallback remains loopback-only, and production Renderer must not gain a test-only `apiCall` surface.
- Expired pending approvals must be atomically terminalized as `expired`; no allow/reject decision may create an approval grant, wake an allow waiter, or produce a side effect after expiry.
- Every behavior change follows strict RED -> verify expected failure -> minimal GREEN -> focused regression -> commit.
- G2 remains explicitly blocked until real Windows x64 and macOS notarization/release evidence exists.

---

### Task 1: Close Final Review Minor Hardening Wave

**Files:**
- Modify: `core/agent/provider_network.py`
- Modify: `tests/test_agent_provider_network.py`
- Modify: `app/src/preload.js`
- Modify: `app/src/preloadApiSecurity.test.js`
- Modify: `core/agent/approvals.py`
- Modify if needed for immediate install-waiter cleanup: `core/agent/service.py`
- Modify: `tests/test_agent_approvals.py`
- Modify: `tests/test_agent_author_tools.py`

**Interfaces:**
- Preserves: `is_forbidden_internet_ip(address: str) -> bool` and proxy-before-target-DNS ordering.
- Preserves: Renderer `window.cs` API and `normalizeLocalApiBase` / `buildLocalApiUrl` contracts.
- Preserves: `ApprovalService.decide(approval_id, decision) -> dict` for usable pending tickets; expired decisions raise `ApprovalExpired("approval_expired")` and persist `expired`.

- [ ] **Step 1: Write failing Provider global-unicast regressions**

Add literal and resolver cases proving IPv4 multicast `224.0.0.1`, administratively scoped multicast `239.255.255.250`, and global-scope IPv6 multicast `ff0e::1` are rejected for internet direct routes. Keep positive controls for `8.8.8.8` and `2606:4700:4700::1111`, and keep a loopback-proxy test proving target multicast DNS is not resolved locally.

- [ ] **Step 2: Run Provider RED**

```bash
PYTHONPATH=. python3 -m unittest tests.test_agent_provider_network -v
```

Expected: the new multicast literal/resolver assertions fail because CPython reports these addresses as both `is_global=True` and `is_multicast=True`.

- [ ] **Step 3: Implement minimal global-unicast predicate and run GREEN**

Use the parsed address once and reject multicast in addition to every non-global address:

```python
def is_forbidden_internet_ip(address: str) -> bool:
    ip = ipaddress.ip_address(address)
    return not ip.is_global or ip.is_multicast
```

Do not move target DNS ahead of the loopback-proxy return. Run:

```bash
PYTHONPATH=. python3 -m unittest \
  tests.test_agent_provider_network \
  tests.test_agent_providers \
  tests.test_agent_api -v
```

- [ ] **Step 4: Write failing production preload test-hook regressions**

Extend the existing VM harness so one evaluation has no test flag and one has `CRAWSHRIMP_PRELOAD_TEST=1`. Assert production evaluation leaves `module.exports.__test` undefined, while the explicit test evaluation exposes the existing internal hooks and still proves unsafe request paths fail before token lookup, body serialization, or fetch.

- [ ] **Step 5: Run preload RED**

```bash
node --test app/src/preloadApiSecurity.test.js
```

Expected: the production-eval assertion fails because current preload always assigns `module.exports.__test` whenever CommonJS `module.exports` exists.

- [ ] **Step 6: Gate the preload hook and run GREEN**

Require the explicit test environment before exporting internal hooks:

```javascript
if (
  typeof module !== 'undefined' && module.exports &&
  typeof process !== 'undefined' &&
  process?.env?.CRAWSHRIMP_PRELOAD_TEST === '1'
) {
  module.exports.__test = { apiBase, rememberApiConnectionFromStatus, apiCall }
}
```

The test harness must inject the flag only for tests that need the hook. Run:

```bash
node --test \
  app/src/preloadApiSecurity.test.js \
  app/src/managedChrome.test.js \
  tests/agent-workbench-navigation.test.js
```

- [ ] **Step 7: Write failing expired-decision regressions**

Replace the old consume-only expiry expectation with tests proving an already-expired pending ticket cannot transition to `approved` or `rejected` through `allow_once`, `allow_session`, or `reject`; each decision raises `ApprovalExpired("approval_expired")`, persists `expired`, creates no grant, and leaves `consumed_at` empty. Add product-route coverage for a generic ticket and an Adapter install approval; the Adapter waiter must terminate with `approval_expired` and no adapter directory may appear.

- [ ] **Step 8: Run approval RED**

```bash
PYTHONPATH=. python3 -m unittest \
  tests.test_agent_approvals \
  tests.test_agent_author_tools.AgentAuthorInstallApprovalTests -v
```

Expected: expired tickets currently transition through `approved`/`rejected`, and the product decision route does not immediately terminalize an expired Adapter waiter.

- [ ] **Step 9: Atomically expire before deciding and run GREEN**

Inside the existing immediate transaction in `ApprovalService.decide`, check a pending ticket expiry before irreversible/session-grant or state-update logic. Persist `expired`, leave grant creation untouched, exit the transaction, and raise `ApprovalExpired("approval_expired")`. If the Adapter product path needs explicit waiter cleanup, catch that exact exception in `AgentService.decide_approval`, pop/fail the matching waiter with `approval_expired`, then re-raise without installing.

Run:

```bash
PYTHONPATH=. python3 -m unittest \
  tests.test_agent_approvals \
  tests.test_agent_author_tools.AgentAuthorInstallApprovalTests \
  tests.test_agent_approval_orchestration -v
```

- [ ] **Step 10: Run the combined focused regression and self-review**

```bash
PYTHONPATH=. python3 -m unittest \
  tests.test_agent_provider_network \
  tests.test_agent_providers \
  tests.test_agent_api \
  tests.test_agent_approvals \
  tests.test_agent_author_tools.AgentAuthorInstallApprovalTests \
  tests.test_agent_approval_orchestration -v
node --test \
  app/src/preloadApiSecurity.test.js \
  app/src/managedChrome.test.js \
  tests/agent-workbench-navigation.test.js
git diff --check
```

Expected: all focused suites pass, output contains no new warnings/errors, multicast remains blocked only for direct mode, production preload omits test exports, and every expired decision remains fail-closed.

- [ ] **Step 11: Commit**

```bash
git add \
  core/agent/provider_network.py tests/test_agent_provider_network.py \
  app/src/preload.js app/src/preloadApiSecurity.test.js \
  core/agent/approvals.py core/agent/service.py \
  tests/test_agent_approvals.py tests/test_agent_author_tools.py
git commit -m "fix(agent): close final review hardening gaps"
```

---

## Closure Gates

1. Generate a task review package from `5d9b741f` to the hardening head and run a fresh spec-compliance plus quality review.
2. Re-run a focused Codex/Grok finding closure audit; no open valid Critical, Important, or Minor may remain.
3. Only then run the promised full Python, Root Node, App, audit, Vite, Worker build/self-test, agent build gates, arm64 directory package, packaged Worker self-test, strict codesign, `git diff --check`, and current Electron five-item acceptance.
4. Refresh the tracked change summary and next-agent review prompt with final SHAs and exact fresh evidence.
