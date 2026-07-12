# Crawshrimp Agent and Screencast Browser Workspace Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add a real Pi-powered intelligent agent and a read-only CDP Screencast browser workspace to 抓虾, with two task runs sharing one managed login profile without crossing targets.

**Architecture:** FastAPI remains the only authority for sessions, turns, approvals, browser bindings, task completion, and side effects. A minified CommonJS Node worker runs `pi-agent-core`/`pi-ai`; Electron Main supervises that worker and owns the high-frequency CDP Screencast media path, while the Renderer receives only normalized events, binding metadata, and transferable JPEG frames.

**Tech Stack:** Python 3.12, FastAPI, SQLite, Pydantic 2, `cryptography`, Electron 43 / Node CommonJS, Vue 3, CDP, MessageChannelMain, `@earendil-works/pi-agent-core@0.80.6`, `@earendil-works/pi-ai@0.80.6`, esbuild, Node test runner, Python unittest.

## Global Constraints

- Product navigation copy is exactly `智能体`; the default mode is exactly `auto`.
- The desktop/worker Node runtime must satisfy Pi's `>=22.19.0` engine floor, and one turn is capped at 12 tool rounds.
- P0 providers are `1xm` and user-defined `openai_compatible`; every persisted model reference is `{provider_id, model_id}`.
- The current default model candidate is `1xm/gpt-5.6-terra`; it remains a release configuration, not a permanent architecture constant.
- Pin `@earendil-works/pi-agent-core` and `@earendil-works/pi-ai` to exactly `0.80.6`; do not install `pi-coding-agent` or copy Pi source.
- Build the worker as minified CommonJS; do not ship the rejected single-file ESM/ASAR path.
- Register at most 15 canonical tools and never register shell/read/write/edit or arbitrary filesystem tools.
- Execute model-requested business tools sequentially.
- Gateway/SQLite is the only authority for state, approval, browser binding, checkpoint, and side-effect completion; model prose and Screencast pixels never advance authority state.
- Agent-generated adapters write only under the agent artifact root; validation is static; installation is copy plus content hash and never link.
- Agent provider keys are separate from `ai.1xm.*`; GET APIs return only `configured` and a mask, and secrets must never appear in events, logs, sessions, or tool results.
- The managed browser is the dedicated port `9222` runtime with an isolated persistent profile; do not attach the user's daily Chrome as the product path.
- Managed browser/profile identity must pass PID + profile path + port checks; bind CDP to `127.0.0.1`, harden the profile to the current OS user, and fail closed if port 9222 belongs to a non-managed process.
- P0/P1 Browser Workspace is view-only. “人工处理” pauses the run and focuses the real managed Chrome window; canvas input/control lease is outside this plan.
- Browser task concurrency is fixed at 2 for P1. One focused binding owns the only live Screencast; background bindings keep only the last in-memory frame.
- Browser preview is expanded by default. Collapsing it is a window-only preference: it stops the hidden WatchSubscription/Screencast and lets the Agent pane fill the content area, but never changes Run, approval, focused binding, or BrowserBinding authority; reopening restores the same focused binding and prior split width.
- `browser_binding_id` is the cross-layer public identifier. `target_id`, CDP/WS URLs, PID, profile paths, and runtime secrets never reach the Renderer.
- A browser restart changes `runtime_generation` and invalidates all previous bindings; no write run automatically reattaches.
- Unreviewed adapters are `exclusive`; the initial same-profile parallel acceptance pair is `temu/goods_data` plus `temu/activity_data`, and both must pass the audit in Task 11 before receiving `read_safe` metadata.
- UI follows the existing dark blue-black/orange design tokens and a 40/60 left-control/right-browser split. Functional implementation begins only after this plan is approved.
- M1 cannot merge until the G1 provider/IPC gates in Task 16 pass. Desktop release cannot proceed until the real Windows checks in Task 16 pass.

---

## Approved Visual Implementation Anchors

Task 14 must use these branch-local assets as implementation inputs:

| Reference | Role |
|---|---|
| [Expanded 1440×1024 PNG](../assets/agent-browser-workspace-ui-anchor-grok.png) | Visual authority for the default 40/60 Agent + browser state |
| [Collapsed 1440×1024 PNG](../assets/agent-browser-workspace-ui-anchor-grok-collapsed.png) | Visual authority for the Agent-full-width state and persistent titlebar toggle |
| [Reproducible HTML source](../assets/agent-browser-workspace-ui-anchor.html) | Measurement, spacing, token, and DOM grouping reference; open with `?state=expanded` or `?state=collapsed` |
| [UI brief v1.2](../specs/2026-07-12-agent-browser-workspace-ui-brief.md) | Copy, accessibility, responsive, state, and interaction requirements |

Precedence is explicit: Agent Runtime/Browser Workspace specs and the UI brief own behavior, security, accessibility, and state semantics; the two PNGs own the 1440×1024 visual target; the HTML is a non-production implementation aid. Do not copy its hard-coded 1440px canvas, inline CSS/SVG, mock Temu data, always-visible tooltip, or query-only state script into production. Reuse Crawshrimp's real Vue shell, CSS variables, icon library, Gateway state, and Screencast components.

---

## Delivery Shape and File Map

### Agent Runtime

| Path | Responsibility |
|---|---|
| `core/agent/models.py` | Normalized ModelRef, risk, turn, event, approval, and tool-call types |
| `core/agent/store.py` | SQLite schema and transactional session/turn/event/checkpoint operations |
| `core/agent/credential_store.py` | Encrypted provider credential persistence and masked read model |
| `core/agent/providers.py` | Provider catalog, base-URL network policy, model refresh/test metadata |
| `core/agent/policy.py` | Tool allowlist, dual-axis risk, egress decisions, canonical argument hashes |
| `core/agent/approvals.py` | Approval issue/consume/reject/expire state machine |
| `core/agent/capabilities/` | Thin C1/C2/C3 wrappers over existing scripts/data/chrome/author APIs |
| `core/agent/service.py` | Turn lifecycle, worker bootstrap, tool execution, recovery orchestration |
| `app/agent-worker/src/` | Pi provider registry, runtime adapter, Gateway client, tool proxy, stdio entrypoint |
| `app/src/agentWorkerSupervisor.js` | Main-process worker handshake, restart, abort, and drain lifecycle |
| `app/src/renderer/views/AgentWorkbench.vue` | Session/task switcher, conversation, approval card, composer |

### Browser Workspace

| Path | Responsibility |
|---|---|
| `core/browser_workspace/models.py` | ManagedBrowserRuntime and BrowserBinding public/state types |
| `core/browser_workspace/store.py` | Runtime/binding/child-target/lock SQLite operations |
| `core/browser_workspace/service.py` | Binding allocation saga, runtime invalidation, safe release, media bootstrap |
| `core/browser_workspace/concurrency.py` | Global-2 semaphore, site lock, foreground lock policy |
| `app/src/screencastPump.js` | Persistent CDP connection, immediate Ack, latest-frame queue |
| `app/src/browserMediaManager.js` | One focused watch, MessagePort transfer, reconnect and stop |
| `app/src/renderer/components/BrowserPanelToggle.vue` | Accessible titlebar control for window-only preview collapse/expand |
| `app/src/renderer/components/BrowserViewport.vue` | `createImageBitmap` canvas rendering and read-only/error states |
| `app/src/renderer/components/BrowserSessionStrip.vue` | Two task bindings and focused-watch switching |
| `app/src/renderer/views/BrowserWorkspace.vue` | Resizable 40/60 composition, collapsed state, and watch lifecycle shared by AgentWorkbench and TaskRunner |

---

### Task 1: Prove the Production Screencast Path Before Formal P0 Code

**Files:**
- Create: `app/scripts/screencast-spike.js`
- Create: `app/scripts/screencast-spike.test.js`
- Modify: `app/package.json`

**Interfaces:**
- Consumes: managed Chrome at `http://127.0.0.1:9222` and a page `target_id`.
- Produces: `runScreencastSpike({ cdpBaseUrl, durationMs, slowConsumerMs }): Promise<SpikeResult>` where `SpikeResult` contains `frames`, `acks`, `maxQueuedFrames`, `reloadRecovered`, `secondClientEvaluate`, and `rssGrowthBytes`.

- [ ] **Step 1: Write the failing contract test**

```js
test('acks every frame, keeps one queued frame, and permits a second CDP client', async () => {
  const result = await runScreencastSpike({
    connect: fakeCdpWithReloadAndSecondClient(),
    durationMs: 100,
    slowConsumerMs: 20,
  })
  assert.equal(result.frames, result.acks)
  assert.equal(result.maxQueuedFrames, 1)
  assert.equal(result.reloadRecovered, true)
  assert.equal(result.secondClientEvaluate, 2)
})
```

- [ ] **Step 2: Run the focused test and verify the missing module failure**

Run: `cd app && node --test scripts/screencast-spike.test.js`

Expected: FAIL with `Cannot find module './screencast-spike'`.

- [ ] **Step 3: Implement the spike pump with immediate acknowledgements**

```js
async function runScreencastSpike({ connect, cdpBaseUrl, durationMs = 30_000, slowConsumerMs = 0 }) {
  const session = await connect(cdpBaseUrl)
  let queued = null
  let drawing = false
  let frames = 0
  let acks = 0
  let maxQueuedFrames = 0
  session.on('Page.screencastFrame', async ({ data, sessionId }) => {
    frames += 1
    await session.send('Page.screencastFrameAck', { sessionId })
    acks += 1
    queued = Buffer.from(data, 'base64')
    maxQueuedFrames = Math.max(maxQueuedFrames, queued ? 1 : 0)
    if (drawing) return
    drawing = true
    while (queued) {
      queued = null
      if (slowConsumerMs) await new Promise(resolve => setTimeout(resolve, slowConsumerMs))
    }
    drawing = false
  })
  await session.send('Page.enable')
  await session.send('Page.startScreencast', { format: 'jpeg', quality: 55, maxWidth: 1280, maxHeight: 720, everyNthFrame: 1 })
  const result = await exerciseReloadAndSecondClient(session, durationMs)
  await session.send('Page.stopScreencast')
  await session.close()
  return { frames, acks, maxQueuedFrames, ...result }
}
```

- [ ] **Step 4: Run automated and live gates**

Run: `cd app && node --test scripts/screencast-spike.test.js`

Expected: PASS.

Run with the dedicated browser open: `cd app && node scripts/screencast-spike.js --cdp http://127.0.0.1:9222 --duration 600000 --slow-consumer 120`

Expected: exit 0; `frames === acks`, `maxQueuedFrames === 1`, reload continues, second-client `Runtime.evaluate` succeeds, and RSS does not grow monotonically during the ten-minute run. A failure blocks Task 13.

- [ ] **Step 5: Commit the gate harness**

```bash
git add app/package.json app/scripts/screencast-spike.js app/scripts/screencast-spike.test.js
git commit -m "test: add browser screencast production gate"
```

### Task 2: Add Transactional Agent Session, Turn, Event, and Checkpoint Storage

**Files:**
- Create: `core/agent/__init__.py`
- Create: `core/agent/models.py`
- Create: `core/agent/store.py`
- Create: `tests/test_agent_store.py`
- Modify: `core/api_server.py`

**Interfaces:**
- Produces: `AgentStore.create_session(mode, model_ref)`, `create_turn(session_id, content, mode, model_ref)`, `append_event(turn_id, event_type, payload)`, `transition_turn(turn_id, expected, target, checkpoint)`, `list_events(turn_id, after_sequence)`, and `recover_interrupted_turns()`.
- Guarantees: event `sequence` is monotonic per turn and a turn state transition plus its event commit in the same SQLite transaction.

- [ ] **Step 1: Write failing persistence and reopen tests**

```python
def test_transition_and_event_are_atomic_and_reopenable(self):
    store = AgentStore(self.db_path)
    session = store.create_session("auto", ModelRef(provider_id="1xm", model_id="gpt-5.6-terra"))
    turn = store.create_turn(session["session_id"], "导出 Temu 流量", "auto", session["model_ref"])
    store.transition_turn(turn["turn_id"], {"queued"}, "running", {"worker_generation": "w1"})
    store.close()

    reopened = AgentStore(self.db_path)
    self.assertEqual(reopened.get_turn(turn["turn_id"])["status"], "running")
    self.assertEqual([e["sequence"] for e in reopened.list_events(turn["turn_id"], 0)], [1, 2])
```

- [ ] **Step 2: Run the focused test and verify it fails**

Run: `PYTHONPATH=. python3 -m unittest tests.test_agent_store -v`

Expected: FAIL because `core.agent.store` does not exist.

- [ ] **Step 3: Implement normalized types and transactional tables**

```python
class ModelRef(BaseModel):
    provider_id: str
    model_id: str

class AgentStore:
    def append_event(self, turn_id: str, event_type: str, payload: dict, conn=None) -> dict:
        owned = conn is None
        conn = conn or self._connect()
        sequence = conn.execute(
            "SELECT COALESCE(MAX(sequence), 0) + 1 FROM agent_events WHERE turn_id=?",
            (turn_id,),
        ).fetchone()[0]
        conn.execute(
            "INSERT INTO agent_events(turn_id, sequence, event_type, payload_json, created_at) VALUES(?,?,?,?,?)",
            (turn_id, sequence, event_type, json.dumps(payload, ensure_ascii=False), now_iso()),
        )
        if owned:
            conn.commit()
            conn.close()
        return {"turn_id": turn_id, "sequence": sequence, "type": event_type, "payload": payload}

    def transition_turn(self, turn_id: str, expected: set[str], target: str, checkpoint: dict) -> dict:
        with self._connect() as conn:
            row = conn.execute("SELECT status FROM agent_turns WHERE turn_id=?", (turn_id,)).fetchone()
            if not row or row[0] not in expected:
                raise AgentStateConflict(turn_id, row[0] if row else "missing", expected)
            conn.execute(
                "UPDATE agent_turns SET status=?, checkpoint_json=?, updated_at=? WHERE turn_id=?",
                (target, json.dumps(checkpoint), now_iso(), turn_id),
            )
            self.append_event(turn_id, "turn_status", {"status": target}, conn=conn)
        return self.get_turn(turn_id)
```

Create `agent_sessions`, `agent_turns`, `agent_events`, `agent_tool_calls`, and `agent_audit` with unique IDs, foreign keys, `UNIQUE(turn_id, sequence)`, normalized `provider_id/model_id`, and JSON payload columns. Never use JSONL for recovery.

- [ ] **Step 4: Add session/turn/event read APIs and pass tests**

```python
@app.post("/agent/sessions")
def create_agent_session(req: AgentSessionCreateRequest):
    return agent_service.create_session(req.mode, req.model)

@app.get("/agent/turns/{turn_id}/events")
def list_agent_events(turn_id: str, after: int = 0):
    return {"events": agent_service.list_events(turn_id, after)}
```

Run: `PYTHONPATH=. python3 -m unittest tests.test_agent_store -v`

Expected: PASS, including close/reopen and interrupted-turn recovery.

- [ ] **Step 5: Commit the storage boundary**

```bash
git add core/agent core/api_server.py tests/test_agent_store.py
git commit -m "feat: add transactional agent runtime store"
```

### Task 3: Add Provider Catalog, Network Policy, and Encrypted Credential APIs

**Files:**
- Create: `core/agent/credential_store.py`
- Create: `core/agent/providers.py`
- Create: `tests/test_agent_providers.py`
- Create: `tests/test_agent_credentials.py`
- Modify: `core/agent/store.py`
- Modify: `core/config.py`
- Modify: `core/api_server.py`
- Modify: `core/requirements.txt`
- Modify: `app/scripts/after-pack.js`

**Interfaces:**
- Produces: `ProviderService.list_public()`, `upsert(config)`, `store_credential(provider_id, api_key)`, `credential_for_worker(provider_id, expected_origin)`, `refresh_models(provider_id)`, and `test_provider(provider_id)`.
- Security: internet profile requires HTTPS and rejects private/link-local/metadata addresses; local profile allows explicit loopback. Credentials bind to exact normalized origin.

- [ ] **Step 1: Write failing masked-key, origin, and SSRF tests**

```python
def test_public_provider_never_returns_plaintext_key(self):
    self.service.store_credential("1xm", "sk-unit-secret")
    public = self.service.list_public()[0]
    self.assertNotIn("sk-unit-secret", json.dumps(public))
    self.assertEqual(public["credential"], {"configured": True, "mask": "sk-…cret"})

def test_internet_profile_rejects_private_resolution(self):
    with self.assertRaises(ProviderNetworkError):
        validate_provider_base_url(
            "https://proxy.example/v1",
            "internet",
            resolver=lambda *_: [(None, None, None, None, ("169.254.169.254", 443))],
        )

def test_redirect_never_carries_authorization_to_a_new_origin(self):
    with self.assertRaises(CredentialOriginMismatch):
        self.service.follow_provider_redirect(
            "1xm",
            "https://api.1xm.ai/v1/chat/completions",
            "https://proxy.example/v1/chat/completions",
        )
```

- [ ] **Step 2: Run focused tests and verify missing implementations**

Run: `PYTHONPATH=. python3 -m unittest tests.test_agent_providers tests.test_agent_credentials -v`

Expected: FAIL because provider and credential modules do not exist.

- [ ] **Step 3: Implement encrypted-at-rest credentials and origin binding**

```python
class AgentCredentialStore:
    def put(self, provider_id: str, api_key: str, origin: str) -> dict:
        nonce = os.urandom(12)
        ciphertext = AESGCM(self._master_key()).encrypt(nonce, api_key.encode(), origin.encode())
        self.store.upsert_agent_credential(provider_id, origin, nonce + ciphertext)
        return {"configured": True, "mask": mask_api_key(api_key)}

    def read_for_worker(self, provider_id: str, expected_origin: str) -> str:
        row = self.store.get_agent_credential(provider_id)
        if not row or row["origin"] != normalize_origin(expected_origin):
            raise CredentialOriginMismatch(provider_id)
        blob = row["encrypted_blob"]
        return AESGCM(self._master_key()).decrypt(blob[:12], blob[12:], row["origin"].encode()).decode()
```

Store the random 32-byte master key at `CRAWSHRIMP_DATA/agent-master.key`, use mode `0600` on POSIX, never include it in settings export, and add `cryptography>=42.0` plus bundled-import verification.

- [ ] **Step 4: Implement provider endpoints and the public response contract**

```python
@app.get("/agent/providers")
def list_agent_providers():
    return {"providers": provider_service.list_public(), "default_model": provider_service.default_model_ref()}

@app.post("/agent/providers/{provider_id}/credentials")
def save_agent_provider_credential(provider_id: str, req: AgentCredentialRequest):
    return provider_service.store_credential(provider_id, req.api_key)

@app.post("/agent/providers/{provider_id}/refresh-models")
def refresh_agent_provider_models(provider_id: str):
    return provider_service.refresh_models(provider_id)
```

Seed `1xm` with the seven verified models, base URL `https://api.1xm.ai/v1`, `tool_choice_style=flat_name`, and no credential fallback to the image settings domain.
Disable automatic cross-origin redirects in the provider test/refresh client; a same-origin redirect may be followed, while a new origin must be rejected before an `Authorization` header is constructed.

Run: `PYTHONPATH=. python3 -m unittest tests.test_agent_providers tests.test_agent_credentials tests.test_ai_settings_config -v`

Expected: PASS; serialized API fixtures contain no plaintext secrets.

- [ ] **Step 5: Commit the provider boundary**

```bash
git add core/agent core/config.py core/api_server.py core/requirements.txt app/scripts/after-pack.js tests/test_agent_providers.py tests/test_agent_credentials.py
git commit -m "feat: add secure agent provider configuration"
```

### Task 4: Implement Dual-Axis Policy and Single-Use Approval Tickets

**Files:**
- Create: `core/agent/policy.py`
- Create: `core/agent/approvals.py`
- Create: `tests/test_agent_policy.py`
- Create: `tests/test_agent_approvals.py`
- Modify: `core/agent/models.py`
- Modify: `core/agent/store.py`
- Modify: `core/api_server.py`

**Interfaces:**
- Produces: `canonical_args_hash(tool_name, schema_version, args)`, `PolicyDecision`, `ApprovalService.issue(invocation, expires_in, scope)`, `decide(approval_id, decision)`, and `consume(approval_id, invocation)`.
- Ticket binding: session, turn, tool call, canonical tool, schema version, exact args hash, artifact hash, risk, scope, expiry, nonce, and browser generation fields when present.

- [ ] **Step 1: Write failing approve/reject/expire/single-use/change-args tests**

```python
def test_ticket_is_single_use_and_rejects_changed_args(self):
    ticket = self.approvals.issue(self.invocation(args={"path": "a.xlsx"}), expires_in=60)
    self.approvals.decide(ticket["approval_id"], "allow_once")
    self.approvals.consume(ticket["approval_id"], self.invocation(args={"path": "a.xlsx"}))
    with self.assertRaises(ApprovalAlreadyConsumed):
        self.approvals.consume(ticket["approval_id"], self.invocation(args={"path": "a.xlsx"}))
    with self.assertRaises(ApprovalBindingMismatch):
        self.approvals.consume(ticket["approval_id"], self.invocation(args={"path": "b.xlsx"}))

def test_provider_switch_rechecks_business_detail_egress(self):
    grant = self.policy.authorize_egress("turn-1", "1xm", "business_detail", row_count=50)
    self.assertTrue(grant.allowed)
    switched = self.policy.authorize_egress("turn-1", "custom_proxy", "business_detail", row_count=50)
    self.assertTrue(switched.requires_approval)
    self.assertNotEqual(grant.provider_id, switched.provider_id)
```

- [ ] **Step 2: Run focused tests and verify failure**

Run: `PYTHONPATH=. python3 -m unittest tests.test_agent_policy tests.test_agent_approvals -v`

Expected: FAIL because the policy modules do not exist.

- [ ] **Step 3: Implement canonical hashing and conservative risk defaults**

```python
def canonical_args_hash(tool_name: str, schema_version: int, args: dict) -> str:
    body = json.dumps(
        {"tool": tool_name, "schema_version": schema_version, "args": args},
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode()
    return hashlib.sha256(body).hexdigest()

def task_risk(task) -> Risk:
    declared = getattr(task, "risk", None)
    if not declared:
        return Risk(effect_level="remote_mutate", egress_level="business_detail")
    return Risk.model_validate(declared)

def authorize_egress(self, turn_id: str, provider_id: str, level: str, row_count: int) -> PolicyDecision:
    if level == "sensitive_forbidden":
        return PolicyDecision(allowed=False, reason="sensitive data cannot leave the device")
    if level == "business_detail" and row_count > self.max_detail_rows:
        return PolicyDecision(allowed=False, reason="business detail row limit exceeded")
    previous = self.store.last_egress_provider(turn_id)
    return PolicyDecision(
        allowed=level in {"none", "metadata", "business_summary"} and previous in {None, provider_id},
        requires_approval=level == "business_detail" or previous not in {None, provider_id},
        provider_id=provider_id,
    )
```

- [ ] **Step 4: Implement atomic consume and approval endpoints**

```python
def consume(self, approval_id: str, invocation: ToolInvocation) -> dict:
    with self.store.transaction(immediate=True) as conn:
        ticket = self.store.get_approval(approval_id, conn=conn)
        self._assert_binding(ticket, invocation)
        if ticket["state"] != "approved":
            raise ApprovalNotUsable(ticket["state"])
        if parse_iso(ticket["expires_at"]) <= utc_now():
            self.store.expire_approval(approval_id, conn=conn)
            raise ApprovalExpired(approval_id)
        self.store.mark_approval_consumed(approval_id, conn=conn)
        return ticket
```

Run: `PYTHONPATH=. python3 -m unittest tests.test_agent_policy tests.test_agent_approvals -v`

Expected: PASS for pause, allow, reject, expiry, changed args, changed artifact, and concurrent double-consume.

- [ ] **Step 5: Commit policy and approval state**

```bash
git add core/agent core/api_server.py tests/test_agent_policy.py tests/test_agent_approvals.py
git commit -m "feat: enforce agent policy and approval tickets"
```

### Task 5: Implement C1 Script, Run, Chrome, and Data Capabilities with Opaque State

**Files:**
- Create: `core/agent/capabilities/__init__.py`
- Create: `core/agent/capabilities/scripts.py`
- Create: `core/agent/capabilities/data.py`
- Create: `core/agent/capabilities/chrome.py`
- Create: `core/agent/tool_registry.py`
- Create: `tests/test_agent_c1_tools.py`
- Modify: `core/agent/store.py`
- Modify: `core/api_server.py`

**Interfaces:**
- Produces exactly 10 C1 tools: `scripts.search`, `scripts.inspect`, `scripts.run`, `scripts.get_run`, `scripts.control`, `chrome.health`, `chrome.list_tabs`, `data.list_outputs`, `data.preview_table`, `data.summarize_output`.
- Wire names replace dots with underscores; schema version is part of registry identity.
- Enforces `search_token -> capability_ref -> scripts.run`.

- [ ] **Step 1: Write failing registry and opaque-transition tests**

```python
def test_execution_mode_contains_only_ten_c1_tools(self):
    tools = build_tool_specs(mode="执行", development_zone=False)
    self.assertEqual([t.canonical_id for t in tools], EXPECTED_C1_IDS)
    self.assertTrue(all("." not in t.wire_name for t in tools))

def test_run_requires_capability_ref_from_same_session(self):
    token = self.scripts.search(self.session_a, "temu")["search_token"]
    ref = self.scripts.inspect(self.session_a, token, "temu", "goods_data")["capability_ref"]
    with self.assertRaises(CapabilityBindingError):
        self.scripts.run(self.session_b, ref, {"time_range": "近7日"})
```

- [ ] **Step 2: Run tests and verify failure**

Run: `PYTHONPATH=. python3 -m unittest tests.test_agent_c1_tools -v`

Expected: FAIL because the C1 registry is absent.

- [ ] **Step 3: Implement the versioned registry and opaque state records**

```python
EXPECTED_C1_IDS = (
    "scripts.search", "scripts.inspect", "scripts.run", "scripts.get_run", "scripts.control",
    "chrome.health", "chrome.list_tabs",
    "data.list_outputs", "data.preview_table", "data.summarize_output",
)

TOOL_MODES = {
    "执行": EXPECTED_C1_IDS,
    "auto": EXPECTED_C1_IDS + ("browser.observe", "knowledge.search"),
    "编写": EXPECTED_C1_IDS + ("browser.observe", "knowledge.search", "author.draft_adapter", "author.validate_adapter", "author.install_adapter"),
}

def issue_search_token(store, session_id: str, result_ids: list[str], catalog_revision: str) -> str:
    token = secrets.token_urlsafe(32)
    store.save_capability_token(token, session_id, "search", catalog_revision, result_ids, expires_in=600)
    return token
```

Use existing `adapter_loader`, `data_sink`, `/files/read-excel` helpers, and `cdp_bridge`; do not call the HTTP server from inside the same process.
Before `data.preview_table` or `data.summarize_output` returns model-visible content, pass the selected provider, egress level, field list, and row count through `authorize_egress`; local file opening remains separate and does not imply permission to send rows to a model.

- [ ] **Step 4: Enforce policy and idempotent execution through the Gateway endpoint**

```python
@app.post("/agent/tools/execute")
async def execute_agent_tool(req: AgentToolExecuteRequest):
    return await agent_service.execute_tool(
        turn_id=req.turn_id,
        tool_call_id=req.tool_call_id,
        wire_name=req.name,
        args=req.args,
        idempotency_key=req.idempotency_key,
    )
```

Persist tool call before dispatch; return the stored result on a repeated idempotency key. `scripts.run` is the only business execution entrypoint.

Run: `PYTHONPATH=. python3 -m unittest tests.test_agent_c1_tools tests.test_api_task_lifecycle -v`

Expected: PASS; registry contains 10 tools in execution mode and no forbidden tool names.

- [ ] **Step 5: Commit C1 tools**

```bash
git add core/agent core/api_server.py tests/test_agent_c1_tools.py
git commit -m "feat: add guarded agent core capabilities"
```

### Task 6: Implement C2 Observe and C3 Adapter Authoring in the Isolated Development Zone

**Files:**
- Create: `core/agent/capabilities/browser.py`
- Create: `core/agent/capabilities/knowledge.py`
- Create: `core/agent/capabilities/author.py`
- Create: `core/agent/adapter_validator.py`
- Create: `tests/test_agent_author_tools.py`
- Modify: `core/agent/tool_registry.py`
- Modify: `core/adapter_loader.py`

**Interfaces:**
- Produces `browser.observe`, `knowledge.search`, `author.draft_adapter`, `author.validate_adapter`, and `author.install_adapter`.
- Author root: `CRAWSHRIMP_DATA/agent-artifacts/{session_id}/{artifact_id}`.
- Validation is static and returns `{valid, errors, content_hash, files}`; install accepts the approved artifact hash and hard-codes copy mode.

- [ ] **Step 1: Write failing zone, traversal, dynamic-execution, and link-install tests**

```python
def test_author_tools_exist_only_in_development_zone(self):
    self.assertEqual(len(build_tool_specs("编写", development_zone=True)), 15)
    self.assertNotIn("author_install_adapter", [t.wire_name for t in build_tool_specs("编写", development_zone=False)])

def test_agent_install_refuses_link_even_when_requested(self):
    with self.assertRaises(AgentInstallPolicyError):
        self.author.install_adapter(self.artifact_ref, approved_hash=self.hash, install_mode="link")
```

- [ ] **Step 2: Run tests and verify failure**

Run: `PYTHONPATH=. python3 -m unittest tests.test_agent_author_tools -v`

Expected: FAIL because author capabilities do not exist.

- [ ] **Step 3: Implement sandboxed writes and static validation**

```python
def resolve_artifact_path(root: Path, relative_path: str) -> Path:
    if Path(relative_path).is_absolute() or ".." in Path(relative_path).parts:
        raise ArtifactPathError(relative_path)
    target = (root / relative_path).resolve()
    target.relative_to(root.resolve())
    return target

def validate_adapter(artifact_dir: Path) -> ValidationReport:
    manifest = adapter_loader.read_manifest_for_validation(artifact_dir / "manifest.yaml")
    errors = scan_forbidden_javascript_apis(artifact_dir, {"child_process", "require('fs')", "process.env"})
    return ValidationReport(valid=not errors, errors=errors, content_hash=hash_tree(artifact_dir), files=list_files(artifact_dir))
```

Do not import or execute generated JavaScript during validation.

- [ ] **Step 4: Implement approval-bound copy installation**

```python
def install_adapter(self, artifact_ref: str, approved_hash: str, install_mode: str = "copy") -> dict:
    if install_mode != "copy":
        raise AgentInstallPolicyError("Agent installation only supports copy")
    report = self.validate_adapter(artifact_ref)
    if not report.valid or report.content_hash != approved_hash:
        raise ArtifactHashMismatch(approved_hash, report.content_hash)
    manifest = adapter_loader.install_from_dir(str(report.root), install_mode="copy")
    return {"adapter_id": manifest.id, "version": manifest.version, "content_hash": report.content_hash}
```

Run: `PYTHONPATH=. python3 -m unittest tests.test_agent_author_tools tests.test_adapter_loader -v`

Expected: PASS; mode counts are 10/12/15 and install never links the mutable artifact tree.

- [ ] **Step 5: Commit C2/C3 tools**

```bash
git add core/agent core/adapter_loader.py tests/test_agent_author_tools.py
git commit -m "feat: add isolated agent authoring capabilities"
```

### Task 7: Build the Pinned Pi Worker and 1XM Compatibility Adapter

**Files:**
- Create: `app/agent-worker/src/protocol.mjs`
- Create: `app/agent-worker/src/gatewayClient.mjs`
- Create: `app/agent-worker/src/providerRegistry.mjs`
- Create: `app/agent-worker/src/runtimeAdapter.mjs`
- Create: `app/agent-worker/src/index.mjs`
- Create: `app/agent-worker/test/runtimeAdapter.test.mjs`
- Create: `app/scripts/build-agent-worker.mjs`
- Modify: `app/package.json`
- Modify: `app/package-lock.json`
- Modify: `app/build.yml`

**Interfaces:**
- Produces `configureProviders(configs)`, `startTurn({turnId})`, `abortTurn(turnId)`, and newline-delimited stdio messages `hello`, `start_turn`, `abort_turn`, `turn_settled`.
- Worker calls Gateway bootstrap/tool/event endpoints with a short-lived worker token and never receives more than the selected Turn credential.

- [ ] **Step 1: Write failing Faux-provider loop, sequential-tool, forbidden-tool, and 1XM payload tests**

```js
test('1xm payload adapter flattens only a named tool choice', () => {
  assert.deepEqual(adaptProviderPayload('1xm', {
    tool_choice: { type: 'function', function: { name: 'scripts_search' } },
  }).tool_choice, { type: 'function', name: 'scripts_search' })
})

test('worker bootstrap rejects forbidden tool names', () => {
  assert.throws(() => validateBootstrap({ tools: [{ name: 'bash' }] }), /forbidden tool/i)
})
```

- [ ] **Step 2: Pin dependencies and verify tests initially fail**

Run: `cd app && npm install --save-exact @earendil-works/pi-agent-core@0.80.6 @earendil-works/pi-ai@0.80.6 && npm install --save-dev --save-exact esbuild@0.25.5`

Run: `cd app && node --test agent-worker/test/runtimeAdapter.test.mjs`

Expected: FAIL because the worker modules do not exist.

- [ ] **Step 3: Implement provider registration and payload compatibility**

```js
export function adaptProviderPayload(providerId, payload) {
  if (providerId !== '1xm') return payload
  const choice = payload?.tool_choice
  if (!choice?.function?.name) return payload
  return { ...payload, tool_choice: { type: choice.type, name: choice.function.name } }
}

export function makeRuntime({ models, gateway }) {
  let toolRounds = 0
  return new Agent({
    streamFn: (model, context, options) => models.streamSimple(model, context, {
      ...options,
      onPayload: payload => adaptProviderPayload(model.provider, payload),
    }),
    toolExecution: 'sequential',
    beforeToolCall: async ({ toolCall, args }) => toolRounds >= 12
      ? { block: true, reason: 'Turn tool-round limit reached' }
      : gateway.preflight(toolCall.id, toolCall.name, args),
    afterToolCall: async () => {
      toolRounds += 1
      return toolRounds >= 12 ? { terminate: true } : undefined
    },
  })
}
```

Register only providers received from the Gateway bootstrap. Construct `1xm` and custom compatible providers with `createProvider` and the `openai-completions` API subpath; never import the all-provider registry.

- [ ] **Step 4: Build a minified CommonJS bundle and pass worker tests**

```js
await build({
  entryPoints: ['agent-worker/src/index.mjs'],
  outfile: 'dist/agent-worker/index.cjs',
  bundle: true,
  minify: true,
  platform: 'node',
  format: 'cjs',
  target: 'node22',
  banner: { js: '/* Pi packages are MIT licensed; see THIRD_PARTY_NOTICES.txt */' },
})
```

Run: `cd app && node --test agent-worker/test/runtimeAdapter.test.mjs && node scripts/build-agent-worker.mjs && node dist/agent-worker/index.cjs --self-test`

Expected: PASS; self-test emits a protocol-version `hello`, contains no dynamic-require error, and reports only the supplied tools.

- [ ] **Step 5: Commit the Worker**

```bash
git add app/package.json app/package-lock.json app/build.yml app/agent-worker app/scripts/build-agent-worker.mjs
git commit -m "feat: add pinned pi agent worker"
```

### Task 8: Supervise Worker Lifecycle and Complete Gateway Turn Orchestration

**Files:**
- Create: `app/src/agentWorkerSupervisor.js`
- Create: `app/src/agentWorkerSupervisor.test.js`
- Create: `tests/test_agent_api.py`
- Modify: `app/src/main.js`
- Modify: `app/src/preload.js`
- Modify: `core/agent/service.py`
- Modify: `core/api_server.py`
- Modify: `core/runtime_install_guard.py`

**Interfaces:**
- Main: `createAgentWorkerSupervisor({spawnWorker, postGateway, restartMax: 3})` with `startTurn`, `abortTurn`, `drain`, `stop`, and `diagnostics`.
- Gateway: `POST /agent/worker/turns/{turn_id}/bootstrap`, `POST /agent/worker/turns/{turn_id}/events`, and idempotent `/agent/tools/execute` authenticated by a short-lived worker token.
- Renderer: `window.cs.agent.createSession`, `startTurn`, `cancelTurn`, `listEvents`, and `decideApproval`.

- [ ] **Step 1: Write failing version-handshake, abort, crash, and duplicate-event tests**

```js
test('worker crash interrupts the turn and restarts at most three times', async () => {
  const supervisor = createAgentWorkerSupervisor(fakeOptions({ exitCode: 23 }))
  await supervisor.startTurn('turn-1')
  await once(supervisor, 'interrupted')
  assert.equal(supervisor.diagnostics().restartCount, 1)
  assert.equal(fakeGateway.lastCheckpoint.status, 'interrupted')
})
```

```python
def test_duplicate_worker_event_is_idempotent(self):
    first = self.client.post("/agent/worker/turns/t1/events", json=self.event, headers=self.worker_headers)
    second = self.client.post("/agent/worker/turns/t1/events", json=self.event, headers=self.worker_headers)
    self.assertEqual(first.json()["sequence"], second.json()["sequence"])
```

- [ ] **Step 2: Run tests and verify failure**

Run: `cd app && node --test src/agentWorkerSupervisor.test.js`

Run: `PYTHONPATH=. python3 -m unittest tests.test_agent_api -v`

Expected: FAIL because supervisor and worker APIs do not exist.

- [ ] **Step 3: Implement the stdio supervisor and exact protocol handshake**

```js
function handleHello(message) {
  if (message.protocolVersion !== AGENT_WORKER_PROTOCOL_VERSION) {
    worker.kill()
    throw new Error(`Agent Worker protocol mismatch: ${message.protocolVersion}`)
  }
  ready.resolve(message)
}

function abortTurn(turnId) {
  send({ type: 'abort_turn', requestId: crypto.randomUUID(), turnId })
  return postGateway(`/agent/turns/${turnId}/cancel`, {})
}
```

Start the Worker only after the backend is ready. On exit code 23 or broken pipe, transition running/awaiting-approval turns to `interrupted`, preserve the checkpoint, restart up to three times, and never replay a tool call whose idempotency record is already complete.

- [ ] **Step 4: Implement bootstrap/event APIs and preload surface**

```js
agent: Object.freeze({
  createSession: payload => ipcRenderer.invoke('agent:create-session', payload),
  startTurn: (sessionId, payload) => ipcRenderer.invoke('agent:start-turn', sessionId, payload),
  cancelTurn: turnId => ipcRenderer.invoke('agent:cancel-turn', turnId),
  listEvents: (turnId, after = 0) => ipcRenderer.invoke('agent:list-events', turnId, after),
  decideApproval: (approvalId, decision) => ipcRenderer.invoke('agent:decide-approval', approvalId, decision),
}),
```

Run: `cd app && node --test src/agentWorkerSupervisor.test.js && npm test`

Run: `PYTHONPATH=. python3 -m unittest tests.test_agent_api tests.test_agent_store tests.test_agent_approvals -v`

Expected: PASS for handshake, normal settle, Abort, crash recovery, duplicate event, and duplicate tool execute.

- [ ] **Step 5: Commit orchestration**

```bash
git add app/src/main.js app/src/preload.js app/src/agentWorkerSupervisor.js app/src/agentWorkerSupervisor.test.js core/agent core/api_server.py core/runtime_install_guard.py tests/test_agent_api.py
git commit -m "feat: orchestrate agent worker turns"
```

### Task 9: Add Agent Provider Settings and the Intelligent Agent Workbench UI

**Files:**
- Create: `app/src/renderer/views/AgentWorkbench.vue`
- Create: `app/src/renderer/components/AgentTaskStrip.vue`
- Create: `app/src/renderer/components/AgentApprovalCard.vue`
- Create: `app/src/renderer/utils/agentWorkbenchState.js`
- Create: `app/src/renderer/utils/agentWorkbenchState.test.js`
- Create: `tests/agent-workbench-navigation.test.js`
- Modify: `app/src/renderer/App.vue`
- Modify: `app/src/renderer/views/SettingsPage.vue`
- Modify: `app/src/renderer/utils/devCsBridge.js`

**Interfaces:**
- `useAgentWorkbench` consumes normalized events and exposes sessions, selected session, running turns, pending approval, composer state, and provider/model selections.
- UI polls `events?after=sequence`; reconnect resumes from the last rendered sequence.

- [ ] **Step 1: Write failing event-reducer and source-contract tests**

```js
test('event reducer de-duplicates sequence and keeps approval pending', () => {
  const state = reduceAgentEvents(emptyState(), [
    { sequence: 1, type: 'message_delta', payload: { text: '正在' } },
    { sequence: 2, type: 'approval_required', payload: { approval_id: 'ap-1' } },
    { sequence: 2, type: 'approval_required', payload: { approval_id: 'ap-1' } },
  ])
  assert.equal(state.lastSequence, 2)
  assert.equal(state.pendingApproval.approval_id, 'ap-1')
})
```

- [ ] **Step 2: Run tests and verify failure**

Run: `cd app && node --test src/renderer/utils/agentWorkbenchState.test.js`

Run: `node --test tests/agent-workbench-navigation.test.js`

Expected: FAIL because the state utility and `智能体` route are absent.

- [ ] **Step 3: Implement the settings provider domain**

```js
const agentProviderPanel = {
  id: 'agent-providers',
  label: '模型供应商',
  fields: ['provider_id', 'base_url', 'network_profile', 'api_key'],
}

async function saveAgentCredential(providerId, apiKey) {
  await window.cs.agent.saveProviderCredential(providerId, apiKey)
  cfg.value.agent_api_key = ''
  await loadAgentProviders()
}
```

The password field is always blank after save; display only the server mask. Add an explicit “从图片 Key 复制” action that requires a confirmation and performs a one-time server-side copy; never silently fall back.

- [ ] **Step 4: Implement workbench navigation, conversation, approval, and composer**

```vue
<AgentTaskStrip :sessions="sessions" :active-id="activeSessionId" @select="selectSession" />
<section class="agent-thread" aria-live="polite">
  <AgentMessage v-for="message in messages" :key="message.id" :message="message" />
  <AgentApprovalCard v-if="pendingApproval" :approval="pendingApproval" @decide="decideApproval" />
</section>
<AgentComposer v-model="draft" :disabled="turnBusy" @submit="submitTurn" />
```

Run: `cd app && node --test src/renderer/utils/agentWorkbenchState.test.js && npm test && npm run vite:build`

Run: `node --test tests/agent-workbench-navigation.test.js`

Expected: PASS; the sidebar label is exactly `智能体`, default mode is `auto`, and provider/model selection is two-level.

- [ ] **Step 5: Commit Agent UI**

```bash
git add app/src/renderer app/src/preload.js tests/agent-workbench-navigation.test.js
git commit -m "feat: add intelligent agent workbench"
```

### Task 10: Add Managed Runtime and Browser Binding Persistence

**Files:**
- Create: `core/browser_workspace/__init__.py`
- Create: `core/browser_workspace/models.py`
- Create: `core/browser_workspace/store.py`
- Create: `core/browser_workspace/service.py`
- Create: `tests/test_browser_binding_store.py`
- Create: `tests/test_browser_runtime_service.py`
- Modify: `core/data_sink.py`
- Modify: `core/api_server.py`
- Modify: `app/src/managedChrome.js`
- Modify: `app/src/main.js`

**Interfaces:**
- Produces `ensure_runtime(identity)`, `allocate_binding(request)`, `get_public_binding(binding_id)`, `release_binding(binding_id, owner)`, `invalidate_generation(runtime_id, old_generation)`, and Main-only `media_bootstrap(binding_id)`.
- Active uniqueness: `(runtime_id, runtime_generation, target_id)` and one active main binding per `run_uid`.

- [ ] **Step 1: Write failing active-uniqueness, generation-invalidation, and renderer-redaction tests**

```python
def test_same_target_cannot_bind_two_runs(self):
    self.service.allocate_binding(self.request(run_uid="r1", target_id="t1"))
    with self.assertRaises(TargetAlreadyBound):
        self.service.allocate_binding(self.request(run_uid="r2", target_id="t1"))

def test_runtime_restart_invalidates_old_bindings(self):
    binding = self.service.allocate_binding(self.request(runtime_generation="g1"))
    self.service.ensure_runtime(self.identity(runtime_generation="g2"))
    self.assertEqual(self.service.get(binding.id).state, "invalid")
```

- [ ] **Step 2: Run tests and verify failure**

Run: `PYTHONPATH=. python3 -m unittest tests.test_browser_binding_store tests.test_browser_runtime_service -v`

Expected: FAIL because browser workspace modules do not exist.

- [ ] **Step 3: Implement runtime/binding tables and CAS transitions**

```sql
CREATE TABLE browser_runtimes (
  runtime_id TEXT PRIMARY KEY,
  profile_id TEXT NOT NULL,
  runtime_generation TEXT NOT NULL,
  status TEXT NOT NULL,
  identity_hash TEXT NOT NULL,
  last_heartbeat_at TEXT NOT NULL
);
CREATE TABLE browser_bindings (
  binding_id TEXT PRIMARY KEY,
  runtime_id TEXT NOT NULL,
  runtime_generation TEXT NOT NULL,
  target_id TEXT NOT NULL,
  target_generation INTEGER NOT NULL DEFAULT 1,
  run_uid TEXT NOT NULL,
  instance_uid TEXT NOT NULL DEFAULT '',
  adapter_id TEXT NOT NULL,
  task_id TEXT NOT NULL,
  site_scope TEXT NOT NULL,
  state TEXT NOT NULL,
  lease_epoch INTEGER NOT NULL DEFAULT 0,
  created_at TEXT NOT NULL,
  released_at TEXT
);
CREATE UNIQUE INDEX uq_active_browser_target
ON browser_bindings(runtime_id, runtime_generation, target_id)
WHERE state IN ('allocating','bound','paused','human_controlled');
```

- [ ] **Step 4: Add Main-authenticated runtime identity and redacted public APIs**

```python
@app.post("/browser/runtime/ensure")
def ensure_browser_runtime(req: ManagedRuntimeIdentity, _: None = Depends(require_main_token)):
    return browser_workspace.ensure_runtime(req)

@app.get("/browser/bindings/{binding_id}")
def get_browser_binding(binding_id: str):
    return browser_workspace.get_public_binding(binding_id)
```

The public object includes binding/run/task/state/url/title/generations but excludes `target_id`, WS URL, CDP base URL, PID, identity hash, and profile path.

Run: `PYTHONPATH=. python3 -m unittest tests.test_browser_binding_store tests.test_browser_runtime_service -v`

Expected: PASS, including restart invalidation and unauthorized media-bootstrap rejection.

- [ ] **Step 5: Commit binding persistence**

```bash
git add core/browser_workspace core/data_sink.py core/api_server.py app/src/managedChrome.js app/src/main.js tests/test_browser_binding_store.py tests/test_browser_runtime_service.py
git commit -m "feat: add managed browser binding authority"
```

### Task 11: Move Run Creation Ahead of Dispatch and Add Fixed-Two Concurrency Locks

**Files:**
- Create: `core/browser_workspace/concurrency.py`
- Create: `tests/test_browser_run_binding.py`
- Create: `tests/test_browser_concurrency.py`
- Modify: `core/models.py`
- Modify: `core/data_sink.py`
- Modify: `core/api_server.py`
- Modify: `adapters/temu/manifest.yaml`
- Modify: `tests/test_api_task_lifecycle.py`
- Modify: `tests/test_temu_manifest.py`

**Interfaces:**
- `POST /tasks/{adapter}/{task}/run` synchronously returns `{ok, run_uid, run_id, browser_binding_id}` only after the binding reaches `bound`.
- `RunConcurrency.acquire(binding, manifest_policy)` composes global-2, site/exclusive, and foreground locks.

- [ ] **Step 1: Write failing synchronous-return, compensation, and lock tests**

```python
async def test_run_returns_its_binding_without_latest_run_polling(self):
    response = await self.client.post("/tasks/temu/goods_data/run", json={"params": {"mode": "new"}})
    payload = response.json()
    self.assertRegex(payload["run_uid"], r"^run_")
    self.assertRegex(payload["browser_binding_id"], r"^bb_")
    self.assertEqual(self.store.get_binding(payload["browser_binding_id"])["state"], "bound")

async def test_target_creation_failure_compensates_only_owned_target(self):
    with self.assertRaises(BindingAllocationError):
        await self.service.allocate_for_run(self.request(), create_target=failing_creator)
    self.assertEqual(self.fake_cdp.closed_targets, ["new-owned-target"])
```

- [ ] **Step 2: Run tests and verify failure**

Run: `PYTHONPATH=. python3 -m unittest tests.test_browser_run_binding tests.test_browser_concurrency -v`

Expected: FAIL because runs still create their numeric ID inside the background coroutine and return no binding.

- [ ] **Step 3: Preallocate the run and implement the binding saga**

```python
async def _start_task_run(adapter_id, task_id, params=None, runtime_options=None):
    run_uid = f"run_{uuid.uuid4().hex}"
    run_id = data_sink.begin_run(adapter_id, task_id, run_uid=run_uid, status="allocating")
    run_control = _build_run_control()
    runtime_operation_token = runtime_install_guard.begin_operation("task", run_uid, run_uid, "allocating")
    try:
        binding = await browser_workspace.allocate_for_run(
            run_uid=run_uid,
            run_id=run_id,
            adapter_id=adapter_id,
            task_id=task_id,
            requested_tab_id=(runtime_options or {}).get("current_tab_id", ""),
        )
        data_sink.mark_run_dispatched(run_id, binding.id)
        task_handle = asyncio.create_task(_run_task_background(
            adapter_id,
            task_id,
            dict(params or {}),
            runtime_options or {},
            run_control,
            runtime_operation_token,
            run_id=run_id,
            run_uid=run_uid,
            binding_id=binding.id,
        ))
        run_control["task"] = task_handle
    except Exception as exc:
        data_sink.fail_run(run_id, str(exc))
        await browser_workspace.compensate_failed_allocation(run_uid)
        runtime_install_guard.end_operation(runtime_operation_token)
        raise
    return {"ok": True, "run_uid": run_uid, "run_id": run_id, "browser_binding_id": binding.id}
```

- [ ] **Step 4: Implement concurrency metadata and audit the two Temu tasks**

```yaml
browser_concurrency:
  mode: read_safe
  site_scope: temu-seller
  requires_foreground: false
```

Add this task-level metadata only to `goods_data` and `activity_data` after source audit confirms they remain on their bound tab, create no popup/download child targets, and perform no remote mutation. Keep every absent declaration `exclusive`. Run two identical-URL negative fixtures plus the real pair. If either task changes a shared site filter visible in the other tab, leave it `exclusive`; Task 11 and P1 remain incomplete rather than weakening the isolation rule.

Run: `PYTHONPATH=. python3 -m unittest tests.test_browser_run_binding tests.test_browser_concurrency tests.test_api_task_lifecycle tests.test_temu_manifest -v`

Expected: PASS; the global third run is rejected/queued by policy, two audited runs can coexist, and same-site mutation remains serialized.

- [ ] **Step 5: Commit atomic run binding and concurrency**

```bash
git add core/models.py core/data_sink.py core/api_server.py core/browser_workspace/concurrency.py adapters/temu/manifest.yaml tests/test_browser_run_binding.py tests/test_browser_concurrency.py tests/test_api_task_lifecycle.py tests/test_temu_manifest.py
git commit -m "feat: bind task runs to isolated browser targets"
```

### Task 12: Make JSRunner Child Targets, Cleanup, and Foreground Operations Owner-Scoped

**Files:**
- Create: `tests/test_js_runner_binding_ownership.py`
- Modify: `core/browser_session.py`
- Modify: `core/cdp_bridge.py`
- Modify: `core/js_runner.py`
- Modify: `core/api_server.py`
- Modify: `tests/test_js_runner.py`
- Modify: `tests/test_cdp_bridge.py`

**Interfaces:**
- `JSRunner(ws_url, timeout, tab_id, tab_url, artifact_dir, binding_id, target_generation, child_target_registry, foreground_lock)`.
- `register_child_target(binding_id, target_id, kind)` and `close_owned_child_targets(binding_id, predicate)` replace global baseline-difference cleanup.

- [ ] **Step 1: Write failing cross-run cleanup and foreground-lock tests**

```python
async def test_run_b_cannot_close_run_a_popup(self):
    registry.register("bb-a", "popup-a", "popup")
    registry.register("bb-b", "popup-b", "popup")
    await runner_b.close_owned_child_targets()
    self.assertEqual(bridge.closed, ["popup-b"])

async def test_bring_to_front_requires_runtime_foreground_lock(self):
    await runner.cdp_mouse_click(10, 20)
    self.assertEqual(lock.events, [("acquire", "bb-a"), ("release", "bb-a")])
```

- [ ] **Step 2: Run focused tests and verify the current global cleanup failure**

Run: `PYTHONPATH=. python3 -m unittest tests.test_js_runner_binding_ownership -v`

Expected: FAIL because `JSRunner` has no owner registry and `_close_new_page_tabs` scans all page tabs.

- [ ] **Step 3: Pass binding identity into every production JSRunner**

```python
runner = JSRunner(
    ws_url=bridge.get_tab_ws_url(tab),
    tab_id=binding.target_id,
    tab_url=str(tab.get("url") or ""),
    artifact_dir=runtime_artifact_dir,
    binding_id=binding.binding_id,
    target_generation=binding.target_generation,
    child_target_registry=browser_workspace,
    foreground_lock=browser_concurrency.foreground_lock,
)
```

Reject a refreshed WS URL if target or generation no longer matches the binding.

- [ ] **Step 4: Replace global tab cleanup and guard foreground operations**

```python
async def _close_owned_child_targets(self, allowed_kinds: set[str]) -> None:
    for child in self.child_target_registry.list_children(self.binding_id):
        if child["kind"] not in allowed_kinds:
            continue
        if self.child_target_registry.claim_for_close(self.binding_id, child["target_id"]):
            await self._bridge_close_tab(child["target_id"])
            self.child_target_registry.mark_closed(self.binding_id, child["target_id"])
```

Wrap `Page.bringToFront`, file chooser, and browser-session download operations in the runtime foreground lock. Remove baseline-difference closing from the parallel path.

Run: `PYTHONPATH=. python3 -m unittest tests.test_js_runner_binding_ownership tests.test_js_runner tests.test_cdp_bridge -v`

Expected: PASS; Run B cannot inspect or close Run A targets.

- [ ] **Step 5: Commit owner-scoped browser execution**

```bash
git add core/browser_session.py core/cdp_bridge.py core/js_runner.py core/api_server.py tests/test_js_runner_binding_ownership.py tests/test_js_runner.py tests/test_cdp_bridge.py
git commit -m "fix: scope browser child targets to run bindings"
```

### Task 13: Implement the Electron Main Screencast Pump and Trusted MessagePort Bridge

**Files:**
- Create: `app/src/screencastPump.js`
- Create: `app/src/screencastPump.test.js`
- Create: `app/src/browserMediaManager.js`
- Create: `app/src/browserMediaManager.test.js`
- Create: `tests/browser-screencast-ipc.test.js`
- Modify: `app/src/main.js`
- Modify: `app/src/preload.js`
- Modify: `core/api_server.py`

**Interfaces:**
- Main `startWatch(bindingId, senderFrame)` returns `{subscriptionId, port}` and enforces one global focused pump.
- MessagePort payload: `{type:'frame', bindingId, frameSeq, viewportRevision, metadata, jpeg:ArrayBuffer}`.
- Gateway Main-only media bootstrap returns target WS URL after runtime/binding identity checks.

- [ ] **Step 1: Write failing Ack, queue, focus-switch, and redaction tests**

```js
test('switching focus stops the old pump without changing either binding', async () => {
  const manager = makeManager()
  await manager.startWatch('bb-a', rendererA)
  await manager.startWatch('bb-b', rendererA)
  assert.deepEqual(manager.calls, [['start', 'bb-a'], ['stop', 'bb-a'], ['start', 'bb-b']])
  assert.deepEqual(fakeGateway.bindingMutations, [])
})
```

- [ ] **Step 2: Run tests and verify failure**

Run: `cd app && node --test src/screencastPump.test.js src/browserMediaManager.test.js`

Run: `node --test tests/browser-screencast-ipc.test.js`

Expected: FAIL because the media modules and IPC contract do not exist.

- [ ] **Step 3: Implement the latest-frame pump**

```js
onFrame(params) {
  this.send('Page.screencastFrameAck', { sessionId: params.sessionId }).catch(this.onError)
  this.latestFrame = {
    seq: ++this.frameSeq,
    metadata: params.metadata,
    bytes: Buffer.from(params.data, 'base64'),
  }
  this.flushLatest()
}

flushLatest() {
  if (!this.latestFrame || this.transferInFlight) return
  const frame = this.latestFrame
  this.latestFrame = null
  this.transferInFlight = true
  this.onFrameReady(frame).finally(() => {
    this.transferInFlight = false
    this.flushLatest()
  })
}
```

- [ ] **Step 4: Expose a trusted MessagePort without CDP details**

```js
secureHandle('browser:start-watch', async (event, bindingId) => {
  const { port1, port2 } = new MessageChannelMain()
  const subscription = await browserMediaManager.startWatch(bindingId, port1, event.senderFrame)
  event.senderFrame.postMessage('browser:watch-port', { subscriptionId: subscription.id }, [port2])
  return { subscriptionId: subscription.id }
})
```

Validate the trusted sender on start/stop/open-real-window. Stop the pump during update drain and renderer destruction. Never write ordinary frames to disk, logs, SQLite, or events.

Run: `cd app && node --test src/screencastPump.test.js src/browserMediaManager.test.js && npm test`

Run: `node --test tests/browser-screencast-ipc.test.js`

Expected: PASS; queue never exceeds one and the Renderer contract contains no target/WS/PID/profile fields.

- [ ] **Step 5: Commit the media plane**

```bash
git add app/src/screencastPump.js app/src/screencastPump.test.js app/src/browserMediaManager.js app/src/browserMediaManager.test.js app/src/main.js app/src/preload.js core/api_server.py tests/browser-screencast-ipc.test.js
git commit -m "feat: stream managed browser frames into electron"
```

### Task 14: Build the Read-Only Browser Workspace and Two-Task Switcher

**Files:**
- Create: `app/src/renderer/components/BrowserViewport.vue`
- Create: `app/src/renderer/components/BrowserSessionStrip.vue`
- Create: `app/src/renderer/components/BrowserPanelToggle.vue`
- Create: `app/src/renderer/views/BrowserWorkspace.vue`
- Create: `app/src/renderer/utils/browserViewport.js`
- Create: `app/src/renderer/utils/browserViewport.test.js`
- Create: `app/src/renderer/utils/browserWorkspaceState.js`
- Create: `app/src/renderer/utils/browserWorkspaceState.test.js`
- Create: `tests/browser-workspace-ui.test.js`
- Modify: `app/src/renderer/App.vue`
- Modify: `app/src/renderer/views/AgentWorkbench.vue`
- Modify: `app/src/renderer/views/TaskRunner.vue`

**Interfaces:**
- `BrowserViewport` props: `binding`, `watchState`, `lastFrame`; emits `start-watch`, `stop-watch`, `open-real-window`, `retry`.
- `BrowserWorkspace` props: `leftComponent`, `bindings`, `focusedBindingId`, `browserPanelExpanded`; one focus change stops the previous watch before starting the next.
- `BrowserPanelToggle` is mounted in the existing 40px `App.vue` titlebar. It emits only `toggle-browser-panel`, exposes `aria-expanded`, `aria-controls="agent-browser-panel"`, and uses `panel-right-close/open` icons from the selected icon library.
- Closing the panel stops the current WatchSubscription but does not pause/stop a Run, release/rebind a BrowserBinding, clear `focusedBindingId`, or change approval evidence capture. Reopening starts one watch for the same focused binding when it is still watchable.

**Visual references:**
- Expanded target: [agent-browser-workspace-ui-anchor-grok.png](../assets/agent-browser-workspace-ui-anchor-grok.png)
- Collapsed target: [agent-browser-workspace-ui-anchor-grok-collapsed.png](../assets/agent-browser-workspace-ui-anchor-grok-collapsed.png)
- Layout source: [agent-browser-workspace-ui-anchor.html](../assets/agent-browser-workspace-ui-anchor.html), rendered with `?state=expanded` and `?state=collapsed`
- Product requirements: [2026-07-12-agent-browser-workspace-ui-brief.md](../specs/2026-07-12-agent-browser-workspace-ui-brief.md)

- [ ] **Step 1: Write failing contain-layout, stale-frame, and focus tests**

```js
test('computes letterboxed contain rect without stretching', () => {
  assert.deepEqual(computeContainRect(1000, 700, 1280, 720), {
    x: 0, y: 68.75, width: 1000, height: 562.5,
  })
})

test('focus switch changes watch only, not execution binding', () => {
  const next = focusBinding(stateWithRuns('bb-a', 'bb-b'), 'bb-b')
  assert.equal(next.focusedBindingId, 'bb-b')
  assert.deepEqual(next.runs.map(run => run.bindingId), ['bb-a', 'bb-b'])
})

test('collapse is a window-only preference and disables hidden media', () => {
  const before = stateWithRuns('bb-a', 'bb-b')
  before.focusedBindingId = 'bb-a'
  const collapsed = setBrowserPanelExpanded(before, false)
  assert.equal(collapsed.browserPanelExpanded, false)
  assert.equal(collapsed.focusedBindingId, 'bb-a')
  assert.deepEqual(collapsed.runs, before.runs)
  assert.equal(shouldWatchFocusedBinding(collapsed), false)

  const reopened = setBrowserPanelExpanded(collapsed, true)
  assert.equal(reopened.focusedBindingId, 'bb-a')
  assert.equal(shouldWatchFocusedBinding(reopened), true)
})

test('workspace preferences restore the previous split without task state', () => {
  const prefs = loadBrowserWorkspacePreferences(storageWith({
    browserPanelExpanded: false,
    leftPanePercent: 41,
    focusedBindingId: 'must-not-restore',
  }))
  assert.deepEqual(prefs, { browserPanelExpanded: false, leftPanePercent: 41 })
})
```

- [ ] **Step 2: Run tests and verify failure**

Run: `cd app && node --test src/renderer/utils/browserViewport.test.js src/renderer/utils/browserWorkspaceState.test.js`

Run: `node --test tests/browser-workspace-ui.test.js`

Expected: FAIL because the workspace components do not exist.

- [ ] **Step 3: Implement binary frame rendering and robust empty/error states**

```js
export async function drawJpegFrame(canvas, arrayBuffer, metadata) {
  const bitmap = await createImageBitmap(new Blob([arrayBuffer], { type: 'image/jpeg' }))
  const rect = computeContainRect(canvas.clientWidth, canvas.clientHeight, bitmap.width, bitmap.height)
  const ctx = canvas.getContext('2d')
  ctx.clearRect(0, 0, canvas.width, canvas.height)
  ctx.drawImage(bitmap, rect.x, rect.y, rect.width, rect.height)
  bitmap.close()
  return { rect, metadata }
}
```

Render states for browser stopped, CDP unreachable, binding allocating, live, reconnecting with last frame, invalid generation, target closed, and concurrency full.

- [ ] **Step 4: Implement the approved expanded and collapsed compositions**

```vue
<div class="browser-workspace">
  <section class="workspace-control"><slot name="control" /></section>
  <section v-if="browserPanelExpanded" id="agent-browser-panel" class="workspace-browser">
    <BrowserSessionStrip :bindings="bindings" :focused-id="focusedBindingId" @focus="focusBinding" />
    <BrowserViewport :binding="focusedBinding" :watch-state="watchState" @open-real-window="pauseAndOpenRealWindow" />
  </section>
</div>
```

Match the branch-local expanded and collapsed PNG anchors at 1440×1024, using the HTML source only to inspect dimensions, spacing, tokens, and grouping. Use existing CSS variables, orange active state, subtle separators, and a draggable divider constrained to 32–55% left width. Mount a persistent 32×32px minimum `BrowserPanelToggle` in the existing titlebar's right edge. In expanded state it has tooltip/accessible name `收起浏览器预览`; in collapsed state it remains in the same location with `展开浏览器预览`. Preserve visible keyboard focus and do not use an icon-only control without an accessible name. Unlike the static anchor, production tooltips appear only on hover/focus and the control exposes live `aria-expanded`/`aria-controls` state.

Treat collapse as a Renderer window preference, not a task command. Persist only `browserPanelExpanded` and the last valid `leftPanePercent` under a versioned workspace preference key; never persist `run_uid`, `focusedBindingId`, target IDs, BrowserBinding state, or frame pixels in UI preferences. On collapse, emit one idempotent `stop-watch`, retain the last in-memory thumbnail, let the control pane fill all available content width, and leave Gateway/SQLite authority untouched. On expand, restore the prior split and start one watch for the current focused binding. Approval, error, navigation, or new-frame events must not auto-open a user-collapsed panel.

At widths below 960px, reuse the existing “控制 / 浏览器” exclusive view toggle instead of adding a blank collapsed rail. Show `直播中` only as media status; when the Run is awaiting approval, also show `已暂停 · 等待确认` and render `等待确认，尚未执行导出` instead of `Agent 正在读取`. Use a real last-frame thumbnail or a consistent empty thumbnail in the session strip. Keep approval scope/impact, URL, latency, and `拒绝` at readable contrast; group all three approval actions together.

Run: `cd app && node --test src/renderer/utils/browserViewport.test.js src/renderer/utils/browserWorkspaceState.test.js && npm test && npm run vite:build`

Run: `node --test tests/browser-workspace-ui.test.js`

Expected: PASS with no clipped layout at 960×620, 1280×800, and 1440×1024 source-contract fixtures; at 1440×1024 the expanded and collapsed captures preserve the hierarchy, spacing, control placement, and state copy of their linked PNG anchors; closing the panel yields zero active Screencasts without changing Run/Binding/focus authority, and reopening resumes the same focused binding.

- [ ] **Step 5: Commit Browser Workspace UI**

```bash
git add app/src/renderer/App.vue app/src/renderer/components app/src/renderer/views/BrowserWorkspace.vue app/src/renderer/views/AgentWorkbench.vue app/src/renderer/views/TaskRunner.vue app/src/renderer/utils/browserViewport.js app/src/renderer/utils/browserViewport.test.js app/src/renderer/utils/browserWorkspaceState.js app/src/renderer/utils/browserWorkspaceState.test.js tests/browser-workspace-ui.test.js
git commit -m "feat: add read-only browser workspace"
```

### Task 15: Bind Agent Tools, Observe, and Approval Screenshots to the Exact Browser Generation

**Files:**
- Create: `tests/test_agent_browser_binding.py`
- Create: `tests/test_agent_approval_screenshot.py`
- Modify: `core/agent/capabilities/scripts.py`
- Modify: `core/agent/capabilities/browser.py`
- Modify: `core/agent/approvals.py`
- Modify: `core/browser_workspace/service.py`
- Modify: `core/api_server.py`
- Modify: `app/src/renderer/components/AgentApprovalCard.vue`

**Interfaces:**
- `scripts.run` consumes `capability_ref + exact args` and allocates/uses a BrowserBinding before issuing an approval for side effects.
- `browser.observe({run_uid|browser_binding_id})` has no focused-tab fallback.
- `capture_approval_evidence(binding_id)` returns artifact path/hash, URL, runtime generation, target generation, and capture time.

- [ ] **Step 1: Write failing wrong-tab, changed-generation, and focused-fallback tests**

```python
def test_approval_captured_on_a_cannot_execute_on_b(self):
    ticket = self.issue_ticket(binding="bb-a")
    self.bindings.replace_target("bb-a", target_generation=2)
    with self.assertRaises(ApprovalBindingMismatch):
        self.approvals.consume(ticket["approval_id"], self.run_invocation(binding="bb-a"))

def test_observe_requires_explicit_binding(self):
    with self.assertRaises(BrowserBindingRequired):
        self.browser.observe(session_id="s1", focused_binding_id="bb-ui-focus")
```

- [ ] **Step 2: Run tests and verify failure**

Run: `PYTHONPATH=. python3 -m unittest tests.test_agent_browser_binding tests.test_agent_approval_screenshot -v`

Expected: FAIL because approvals and observe do not bind target generations.

- [ ] **Step 3: Implement exact-binding evidence capture**

```python
async def capture_approval_evidence(self, binding_id: str) -> dict:
    binding = self.require_bound(binding_id)
    png = await self.cdp.capture_screenshot(binding.target_id)
    artifact = self.artifacts.write_bytes("approval", png, suffix=".png")
    return {
        "artifact_hash": artifact.sha256,
        "artifact_path": artifact.path,
        "url": await self.cdp.target_url(binding.target_id),
        "runtime_generation": binding.runtime_generation,
        "target_generation": binding.target_generation,
        "captured_at": utc_now_iso(),
    }
```

- [ ] **Step 4: Enforce the full authoritative sequence**

```text
search_token -> capability_ref -> allocate BrowserBinding
-> exact args + binding generations + fresh evidence
-> atomic approval consume -> scripts.run(binding_id)
-> Gateway task state -> tool result -> model summary
```

Reject every model request that skips a state, fabricates an opaque reference, uses UI focus, changes target/generation, or reports success before the existing task engine reaches a terminal state.

Run: `PYTHONPATH=. python3 -m unittest tests.test_agent_browser_binding tests.test_agent_approval_screenshot tests.test_agent_c1_tools tests.test_agent_approvals -v`

Expected: PASS; screenshot pixels are persisted only for explicit approval evidence, not for ordinary Screencast frames.

- [ ] **Step 5: Commit Agent/Browser integration**

```bash
git add core/agent core/browser_workspace core/api_server.py app/src/renderer/components/AgentApprovalCard.vue tests/test_agent_browser_binding.py tests/test_agent_approval_screenshot.py
git commit -m "feat: bind agent approvals to browser generations"
```

### Task 16: Close G1/G2 Packaging, Security, Performance, and Real-Platform Gates

**Files:**
- Create: `app/THIRD_PARTY_NOTICES.txt`
- Create: `app/scripts/agent-build-gates.js`
- Create: `app/scripts/agent-build-gates.test.js`
- Create: `tests/agent-browser-security.test.js`
- Create: `docs/superpowers/verification/2026-07-12-agent-browser-workspace.md`
- Modify: `app/build.yml`
- Modify: `app/scripts/after-pack.js`
- Modify: `app/src/lifecycleController.js`
- Modify: `core/runtime_install_guard.py`
- Modify: `.github/workflows/release.yml`

**Interfaces:**
- `agent-build-gates` verifies exact Pi versions, CJS self-test, license notices, secret scan, forbidden tool scan, ASAR contents, and size budgets.
- Verification document records immutable command/output evidence for G1 integration and G2 real desktop acceptance.

- [ ] **Step 1: Write failing build/security gate tests**

```js
test('production dependencies pin Pi and exclude coding-agent', () => {
  const pkg = JSON.parse(fs.readFileSync('package.json', 'utf8'))
  assert.equal(pkg.dependencies['@earendil-works/pi-agent-core'], '0.80.6')
  assert.equal(pkg.dependencies['@earendil-works/pi-ai'], '0.80.6')
  assert.equal(pkg.dependencies['@earendil-works/pi-coding-agent'], undefined)
})

test('renderer bundle contains no CDP websocket or provider secret fields', () => {
  for (const forbidden of ['webSocketDebuggerUrl', 'agent-master.key', 'encrypted_blob']) {
    assert.equal(scanRenderer(forbidden), false)
  }
})
```

- [ ] **Step 2: Run focused gates and verify missing notices/report failures**

Run: `cd app && node --test scripts/agent-build-gates.test.js`

Run: `node --test tests/agent-browser-security.test.js`

Expected: FAIL until notices, package checks, and security fixtures are wired.

- [ ] **Step 3: Complete G1 integration gates before merge**

Run all of the following and record exact pass output in the verification document:

```bash
cd app && npm audit --omit=dev
cd app && node scripts/build-agent-worker.mjs && node dist/agent-worker/index.cjs --self-test
cd app && node --test src/agentWorkerSupervisor.test.js agent-worker/test/runtimeAdapter.test.mjs
PYTHONPATH=. python3 -m unittest tests.test_agent_providers tests.test_agent_credentials tests.test_agent_api tests.test_agent_c1_tools tests.test_agent_approvals -v
```

Use 1XM plus one custom OpenAI-compatible fixture simultaneously. Each ModelRef must call a tool, credentials must not cross, switching provider must re-run egress policy, 1XM named `tool_choice` must flatten without HTTP 400, and Abort/crash/reconnect/duplicate event behavior must remain idempotent.

- [ ] **Step 4: Complete Browser Workspace, packaging, and real-platform gates**

```bash
PYTHONPATH=. python3 -m unittest tests.test_browser_binding_store tests.test_browser_runtime_service tests.test_browser_run_binding tests.test_browser_concurrency tests.test_js_runner_binding_ownership tests.test_agent_browser_binding tests.test_agent_approval_screenshot -v
cd app && npm test && npm run vite:build && npm run build:mac
node --test tests/browser-screencast-ipc.test.js tests/browser-workspace-ui.test.js tests/agent-browser-security.test.js
PYTHONPATH=. python3 -m unittest discover -s tests -p 'test_*.py' -v
node --test tests/*.test.js
```

On macOS and a real Windows x64 machine, verify cold start, first prompt/tool, two audited task runs, watch switching under 500 ms, collapse-to-zero-active-Screencast, reopen-to-same-focused-binding, preference restoration after window restart, 30-minute CPU/RSS/frames/drops, Abort, Worker exit 23 recovery, browser restart invalidation, installer launch, update drain, and SQLite migration. Confirm that collapse never pauses a Run, consumes/rejects an approval, changes BrowserBinding authority, or persists ordinary frame pixels. Windows cross-packaging alone does not satisfy this gate.

- [ ] **Step 5: Add notices, enforce build budgets, and commit verified release readiness**

```js
const budgets = {
  agentWorkerBundleBytes: 3 * 1024 * 1024,
  maxActiveScreencasts: 1,
  maxQueuedFramesPerPump: 1,
  maxParallelRuns: 2,
}
assertBudgets(readBuildArtifacts(), budgets)
```

The verification document must state Pass/Fail for every G1/G2 item and include the real Windows machine/OS build used. A failed G1 blocks merge; a failed G2 blocks desktop release.

```bash
git add app/THIRD_PARTY_NOTICES.txt app/scripts app/build.yml app/src/lifecycleController.js core/runtime_install_guard.py tests/agent-browser-security.test.js docs/superpowers/verification/2026-07-12-agent-browser-workspace.md .github/workflows/release.yml
git commit -m "test: close agent browser workspace release gates"
```

---

## Execution Order and Review Gates

1. Task 1 is a hard prerequisite for Task 13.
2. Tasks 2–4 establish the Agent authority and may be reviewed independently of Pi.
3. Tasks 5–6 establish the fixed 10/12/15 capability sets.
4. Tasks 7–9 complete the Agent vertical slice.
5. Tasks 10–12 establish persistent target ownership and fixed-two safe concurrency before any multi-task UI claim.
6. Tasks 13–14 complete the view-only Browser Workspace vertical slice.
7. Task 15 joins both subsystems without introducing UI-focused-tab authority.
8. Task 16 is the merge/release gate and cannot be replaced by unit tests alone.

## Explicitly Excluded from This Plan

- Canvas mouse/keyboard control, IME, clipboard, drag-and-drop, and control leases.
- Electron WebContentsView as the ecommerce Adapter runtime.
- User daily-Chrome profile attachment in product UI.
- More than two parallel task runs or two simultaneous live Screencasts.
- Official OpenAI/Anthropic/OpenRouter provider factories; the P0 custom OpenAI-compatible provider covers the second-provider integration gate.
- Cloud browsers, multi-tenant agents, automatic cost routing, schedule tools, AI-image tools, cloud-approval tools, and generic shell/file tools.

## Final Acceptance Story

With one dedicated managed profile logged into Temu, the user opens `智能体`, asks to run two audited read-only exports, receives distinct `run_uid` and `browser_binding_id` values, and sees one live page at a time in the right-hand Screencast view. Switching the task strip changes only the watch subscription; each Adapter continues on its original target, no popup from one run is closed by the other, approvals bind to exact target generations, and model text cannot claim success until the Gateway task state is terminal. The user can collapse the browser preview from the titlebar, continue the same two runs with zero hidden Screencast pumps, and reopen the same focused binding at the previous split width without changing task authority. The same session can switch between 1XM and a custom OpenAI-compatible provider without sharing credentials or reusing egress approval.
