# Agent Runtime Reducer Hardening Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task in the current session. Steps use checkbox (`- [ ]`) syntax for tracking. The user explicitly prohibited subagents for this execution.

**Goal:** Make turn completion, event replay, Worker orchestration, and Worker restart recovery deterministic and restart-safe while preserving the existing Gateway/SQLite authority and every approval/browser trust boundary.

**Architecture:** Keep Python `AgentService` + `AgentStore` as the only durable authority and Electron/Renderer as projections. Borrow Grok Build's state-management ideas—not its Rust stack—by introducing typed commands, serialized mutation boundaries, pure reducers, replay from durable cursors, and one in-flight bounded restart loop. No chat rewind may claim to undo a real merchant-platform side effect.

**Tech Stack:** Python 3.11+, FastAPI, SQLite, `unittest`, JavaScript ESM/CommonJS, Node test runner, Vue 3, Electron.

## Global Constraints

- Execute only in `/Users/xingyicheng/Documents/crawshrimp/.worktrees/agent-browser-workspace` on `codex/agent-browser-workspace`.
- Execute serially in this session; do not start subagents.
- Preserve `.electron-user-data-agent-browser-electron-l2-live/` as untracked runtime state; never stage, inspect for credentials, delete, or commit it.
- The frozen pre-improvement checkpoint is local commit `01e47cb2`.
- Every production behavior change requires a witnessed failing regression before implementation and a focused GREEN after implementation.
- Gateway/SQLite remains authoritative for turn, approval, prepared-intent, token, attachment, and event state.
- Renderer and Worker reducers are projections/orchestration state only; they do not become a second durable authority.
- Preserve approval, attachment, capability-ref, browser binding, and Electron IPC trust boundaries.
- Do not run a real-site/business-mutating L2 test.
- Do not reuse or disturb the already-running development frontend/backend. This execution starts no live service; any later live verification must use distinct ports, `data_root`, and Electron user-data, then verify `/health` plus process cwd ownership.
- Do not push, merge, create a PR, or publish.

---

## Source Study and Design Mapping

The implementation deliberately maps these Grok Build mechanisms into existing Crawshrimp boundaries:

| Grok Build source | Reusable principle | Crawshrimp implementation |
| --- | --- | --- |
| `crates/codegen/xai-chat-state/src/actor/mod.rs` and `crates/codegen/xai-chat-state/src/commands.rs` | One owner processes typed mutations serially | `FinishTurnCommand` plus a per-turn async lock in `AgentService` |
| `crates/codegen/xai-grok-shell/src/session/acp_session_impl/tool_calls.rs` and `pending_interaction.rs` | Pending interaction/tool execution has explicit phases and terminal cleanup | One `finish_turn()` path cleans prepared intents, approvals, waiters, tokens, and attachments |
| `crates/codegen/xai-grok-shell/src/session/storage/` | Rebuild projections by replaying durable append-only records | Poll every active turn from its own persisted `turnCursors[turnId]` |
| `crates/codegen/xai-grok-shell/src/session/mcp_restart.rs` | One in-flight restart, cancellation-aware backoff `1s/4s/16s` | Deduplicated Electron Worker restart timer with the same default ladder |
| `crates/codegen/xai-grok-workspace/src/session/checkpoint_store.rs` | Atomic checkpoints support local rewind | Deferred: chat/local-draft rewind only; never represent remote business effects as reverted |

The plan does not port Grok's actor runtime, JSONL store, MCP stack, or checkpoint format. SQLite already supplies Crawshrimp's durable ordering and idempotency contracts.

## File Structure

| File | Responsibility after this plan |
| --- | --- |
| `core/agent/turn_lifecycle.py` | Typed immutable `FinishTurnCommand` contract and terminal status/reason validation |
| `core/agent/service.py` | Single async turn-finalization owner, serialized per turn, with idempotent resource cleanup and one-way turn → prepared lock ordering |
| `core/api_server.py` | Async `/settle` endpoint and explicit awaited startup recovery |
| `tests/test_agent_turn_lifecycle.py` | Focused command, concurrency, fail-closed completion, and legacy-cleanup regressions |
| `app/src/renderer/utils/agentTurnPolling.js` | Pure active-target enumeration and per-turn in-flight polling coordinator |
| `app/src/renderer/utils/agentTurnPolling.test.js` | Multi-session replay, cursor, all-settled, and dedupe regressions |
| `app/src/renderer/views/AgentWorkbench.vue` | Uses the coordinator to replay every active turn instead of only the selected turn |
| `app/agent-worker/src/orchestrationState.mjs` | Pure explicit Worker orchestration reducer and selectors |
| `app/agent-worker/src/orchestrationState.test.mjs` | Phase, immutability, counter, and continuation-selector regressions |
| `app/agent-worker/src/runtimeAdapter.mjs` | Consumes the reducer without changing search → inspect → run or approval behavior |
| `app/src/agentWorkerSupervisor.js` | One restart in flight, cancellation-aware bounded exponential backoff |
| `app/src/agentWorkerSupervisor.test.js` | Backoff, duplicate crash signal, and stop-cancellation regressions |

## Task 1: Restore a Deterministic Green Baseline

**Files:**

- Modify: `tests/test_api_task_lifecycle.py`

**Interfaces:**

- Consumes: `core.api_server.health()` calling the shared `get_bridge()` instance.
- Produces: health tests isolated from the real Chrome process on port 9222.

- [x] **Step 1: Re-run the two existing regressions as RED**

Run:

```bash
./venv/bin/python -m unittest \
  tests.test_api_task_lifecycle.ApiTaskLifecycleTests.test_health_uses_short_chrome_probe_timeout \
  tests.test_api_task_lifecycle.ApiTaskLifecycleTests.test_health_remains_ready_when_config_is_invalid -v
```

Expected RED: both tests observe the real shared bridge and fail their mocked `chrome`/constructor assertions.

- [x] **Step 2: Patch the dependency boundary used by production**

Replace patches of `core.api_server.CDPBridge` with a fake object returned by `core.api_server.get_bridge`:

```python
bridge = Mock()
bridge.is_available.return_value = False
with patch("core.api_server.get_bridge", return_value=bridge):
    result = api_server.health()
bridge.is_available.assert_called_once_with(timeout=0.2)
```

For the invalid configuration case, set `bridge.is_available.side_effect = ValueError("invalid chrome config")` and retain the existing assertion that health remains `status == "ok"` with `chrome is False` and a warning.

- [x] **Step 3: Run the focused tests as GREEN**

Run the Step 1 command again.

Expected GREEN: `Ran 2 tests ... OK` without consulting the machine's live Chrome.

- [x] **Step 4: Re-establish the full Python baseline**

Run:

```bash
./venv/bin/python -m unittest discover -s tests -p 'test*.py' -q
```

Expected GREEN: all discovered Python tests pass, with only the existing intentional skip.

## Task 2: Make Turn Finalization a Typed, Serialized Gateway Command

**Files:**

- Create: `core/agent/turn_lifecycle.py`
- Create: `tests/test_agent_turn_lifecycle.py`
- Modify: `core/agent/service.py`
- Modify: `core/api_server.py`
- Modify: `tests/test_agent_c1_tools.py`
- Modify: `tests/test_agent_api.py`
- Modify: `tests/test_agent_author_tools.py`

**Interfaces:**

- Produces: `FinishTurnCommand(turn_id: str, status: TerminalTurnStatus, reason: str, checkpoint: Mapping[str, object])`, where `TerminalTurnStatus` includes public `completed` / `failed` / `cancelled` / `interrupted` and internal `expired`.
- Produces: `await AgentService.finish_turn(command) -> dict`.
- Preserves: `await cancel_turn(turn_id)`, `await interrupt_turn(turn_id, reason)`, and `await settle_turn(turn_id, status, checkpoint)` as public service adapters.
- Preserves: SQLite `transition_turn()` as the atomic durable status/event/token write.

- [x] **Step 1: Add the typed command tests as RED**

Create `tests/test_agent_turn_lifecycle.py` with direct contract tests:

```python
from core.agent.turn_lifecycle import FinishTurnCommand

def test_finish_turn_command_rejects_nonterminal_status(self):
    with self.assertRaisesRegex(ValueError, "terminal"):
        FinishTurnCommand(turn_id="turn-1", status="running")

def test_finish_turn_command_normalizes_reason_and_copies_checkpoint(self):
    source = {"toolRounds": 2}
    command = FinishTurnCommand("turn-1", "failed", " provider failed ", source)
    source["toolRounds"] = 99
    self.assertEqual(command.reason, "provider failed")
    self.assertEqual(dict(command.checkpoint), {"toolRounds": 2})
```

Run:

```bash
./venv/bin/python -m unittest tests.test_agent_turn_lifecycle -v
```

Expected RED: `core.agent.turn_lifecycle` does not exist.

- [x] **Step 2: Implement the minimal immutable command**

Create the module with:

```python
from dataclasses import dataclass, field
from types import MappingProxyType
from typing import Literal, Mapping

TerminalTurnStatus = Literal["completed", "failed", "cancelled", "interrupted", "expired"]
TERMINAL_TURN_STATUSES = frozenset({"completed", "failed", "cancelled", "interrupted", "expired"})

@dataclass(frozen=True, slots=True)
class FinishTurnCommand:
    turn_id: str
    status: TerminalTurnStatus
    reason: str = ""
    checkpoint: Mapping[str, object] = field(default_factory=dict)

    def __post_init__(self) -> None:
        turn_id = str(self.turn_id or "").strip()
        status = str(self.status or "").strip()
        if not turn_id:
            raise ValueError("turn id is required")
        if status not in TERMINAL_TURN_STATUSES:
            raise ValueError("turn status must be terminal")
        object.__setattr__(self, "turn_id", turn_id)
        object.__setattr__(self, "status", status)
        object.__setattr__(self, "reason", str(self.reason or "").strip())
        object.__setattr__(self, "checkpoint", MappingProxyType(dict(self.checkpoint or {})))
```

Run the focused command tests and expect GREEN.

- [x] **Step 3: Add lifecycle cleanup/concurrency regressions as RED**

Extend the new test module using a temporary `AgentStore`, `AgentService`, and the existing fake runtime patterns to prove these behaviors independently:

1. Two concurrent `finish_turn()` commands for one turn write exactly one terminal `turn_status` event and return the same authoritative terminal status.
2. `completed` raises `AgentStateConflict` while any prepared intent is in `awaiting_input`, `awaiting_approval`, `dispatching`, `dispatched`, or `terminal_cleanup`.
3. `failed` terminalizes a pending prepared-intent approval to `failed`, marks the intent/run/tool terminal, releases its waiter, revokes Worker tokens, and deletes bound staged attachments.
4. Calling `finish_turn()` for an already-terminal turn still repairs a legacy pending approval, revokes a legacy token, and removes a bound attachment without writing a second turn-status event.
5. Startup recovery calls the same finalizer and retains `recovered_from_status` plus `recovery_reason=backend_restarted` in the checkpoint.
6. A prepared-intent terminalizer racing the turn finalizer completes without lock inversion: prepared cleanup releases its per-intent lock before entering the per-turn finalizer.

The completion assertion must be explicit:

```python
with self.assertRaises(AgentStateConflict):
    await self.service.settle_turn(turn_id, "completed", {})
self.assertEqual(self.store.get_turn(turn_id)["status"], "awaiting_approval")
```

Run the new module. Expected RED: completion accepts a dangling intent, failed approval remains pending, and the separate settle/recovery paths do not satisfy the common command assertions.

- [x] **Step 4: Implement one serialized finalizer**

In `AgentService.__init__`, create a per-turn lock registry. Implement:

```python
async def finish_turn(self, command: FinishTurnCommand) -> dict:
    lock = self._finish_lock_for(command.turn_id)
    async with lock:
        return await self._finish_turn_locked(command)
```

`_finish_turn_locked()` must perform this exact order:

1. Read the current turn.
2. If requested status is `completed`, reject when any nonterminal prepared intent or pending approval remains, then call `_assert_turn_script_runs_terminal_success()`.
3. For `failed`, `cancelled`, or `interrupted`, claim and finish every nonterminal prepared intent with `_terminalize_prepared_intent(..., finalize_turn=False)`.
4. Terminalize all remaining pending approvals and resolve/reject their in-memory waiters.
5. If the turn is active, call `store.transition_turn(..., revoke_worker_tokens=True)` once with redacted merged checkpoint/reason metadata.
6. If it was already terminal, preserve that SQLite status and still revoke Worker tokens.
7. Always call `attachments.cleanup_terminal_turn()` after terminal state is authoritative.
8. Return `store.get_turn(turn_id)`.

Map the reason field into `cancel_reason`, `interrupt_reason`, or `error`; preserve a caller checkpoint only after `_redact_secret()`.

Update `_terminalize_prepared_intent()` so target `failed` also terminalizes a pending/approved approval to `failed`. Its default path may invoke `finish_turn()` after intent cleanup; the finalizer's internal cleanup must pass `finalize_turn=False` to avoid recursive locking.

Never acquire the per-turn lock while holding a per-intent cleanup lock. `_terminalize_prepared_intent()` must release the prepared lock before invoking `finish_turn()`, while `_finish_turn_locked()` may acquire prepared locks in the turn → prepared direction.

Keep `cancel_turn()`, `interrupt_turn()`, and `settle_turn()` as thin command constructors. Change `settle_turn()` to `async def`.

- [x] **Step 5: Route recovery and FastAPI through the finalizer**

Implement `recover_interrupted_turns()` as an ordered loop over `store.list_active_turns()`:

```python
for turn in self.store.list_active_turns():
    recovered.append(await self.finish_turn(FinishTurnCommand(
        turn_id=turn["turn_id"],
        status="interrupted",
        reason="backend_restarted",
        checkpoint={
            **turn.get("checkpoint", {}),
            "recovered_from_status": turn["status"],
            "recovery_reason": "backend_restarted",
        },
    )))
```

Change `/agent/turns/{turn_id}/settle` to `async def` and `await service.settle_turn(...)`. In lifespan, explicitly `await agent.recover_interrupted_turns()` instead of testing for `__await__`.

Update direct test calls to await the async settle contract; HTTP API tests keep using the existing request helper.

- [x] **Step 6: Run lifecycle suites as GREEN**

Run:

```bash
./venv/bin/python -m unittest \
  tests.test_agent_turn_lifecycle \
  tests.test_agent_approval_orchestration \
  tests.test_agent_author_tools \
  tests.test_agent_c1_tools \
  tests.test_agent_api \
  tests.test_api_task_lifecycle -v
```

Expected GREEN: all selected tests pass; each turn has at most one terminal event; no pending approval/token/attachment remains after a failure terminal.

## Task 3: Replay Events for Every Active Turn

**Files:**

- Create: `app/src/renderer/utils/agentTurnPolling.js`
- Create: `app/src/renderer/utils/agentTurnPolling.test.js`
- Modify: `app/src/renderer/views/AgentWorkbench.vue`

**Interfaces:**

- Produces: `listActiveTurnPollingTargets(state) -> Array<{sessionId, turnId, after}>`.
- Produces: `createTurnPollCoordinator(fetchTarget) -> { poll(targets), inFlightCount() }`.
- Consumes: existing per-turn `session.turnCursors[turnId]` and `window.cs.agent.listEvents(turnId, after)`.

- [x] **Step 1: Add pure target-enumeration tests as RED**

Create tests proving:

```javascript
const targets = listActiveTurnPollingTargets({
  selectedSessionId: 'session-a',
  sessionOrder: ['session-a', 'session-b', 'session-done'],
  sessions: {
    'session-a': { turnId: 'turn-a', runStatus: 'running', turnCursors: { 'turn-a': 4 } },
    'session-b': { turnId: 'turn-b', runStatus: 'awaiting_approval', turnCursors: { 'turn-b': 8 } },
    'session-done': { turnId: 'turn-c', runStatus: 'completed', turnCursors: { 'turn-c': 12 } },
  },
})
assert.deepEqual(targets, [
  { sessionId: 'session-a', turnId: 'turn-a', after: 4 },
  { sessionId: 'session-b', turnId: 'turn-b', after: 8 },
])
```

Also prove duplicate session-order ids and missing/local turns are excluded.

Run:

```bash
cd app && node --test src/renderer/utils/agentTurnPolling.test.js
```

Expected RED: module is missing.

- [x] **Step 2: Add coordinator all-settled/dedupe tests as RED**

Use deferred promises to prove two target turns start concurrently, one rejected target does not prevent the other from resolving, and two overlapping polls for the same `turnId` call `fetchTarget` once.

Expected RED remains the missing module.

- [x] **Step 3: Implement the pure polling module**

Use the active statuses `queued`, `running`, `awaiting_input`, and `awaiting_approval`. Preserve `sessionOrder`, then append any session omitted from it. Read each cursor only from that session's `turnCursors[turnId]`.

The coordinator must store one promise per `turnId`, delete it in `finally`, and implement batches through `Promise.allSettled`. It must never mutate Renderer state itself.

- [x] **Step 4: Integrate all-active polling into the workbench**

Split the current function into:

```javascript
async function fetchTurnEvents({ sessionId, turnId, after }) {
  const payload = await window.cs.agent.listEvents(turnId, after)
  const events = Array.isArray(payload) ? payload : (payload.events || [])
  ObjectAssign(state, reduceAgentEvents(
    state,
    routeAgentEventsForTurn(events, { sessionId, turnId }),
  ))
}
```

Construct one coordinator. `pollEvents()` with no explicit target must call `listActiveTurnPollingTargets(state)`; an explicit target must construct one target with `currentTurnCursor()`. Set reconnect state from the settled batch without discarding successful turns when a sibling fails. Keep the 1800 ms interval and clear it on unmount.

- [x] **Step 5: Run focused and existing reducer tests as GREEN**

Run:

```bash
cd app && node --test \
  src/renderer/utils/agentTurnPolling.test.js \
  src/renderer/utils/agentWorkbenchState.test.js
```

Expected GREEN: background and selected sessions retain independent cursors and no same-turn request overlaps.

## Task 4: Replace Worker Boolean Drift with an Explicit Orchestration Reducer

**Files:**

- Create: `app/agent-worker/src/orchestrationState.mjs`
- Create: `app/agent-worker/src/orchestrationState.test.mjs`
- Modify: `app/agent-worker/src/runtimeAdapter.mjs`

**Interfaces:**

- Produces: `createOrchestrationState()`.
- Produces: `reduceOrchestrationState(state, action)` with actions `tool_completed` and `search_recorded`.
- Produces selectors: `hasSearchResult`, `didInspect`, `didRun`, `canAutoContinueExecute`, `shouldForceToolChoice`.
- Preserves: public `startTurn()` result field `toolRounds` and existing search → inspect → run behavior.

- [x] **Step 1: Write reducer transition tests as RED**

Cover this exact phase sequence:

```javascript
let state = createOrchestrationState()
state = reduceOrchestrationState(state, {
  type: 'tool_completed', toolCallId: 'search-1', name: 'scripts_search', result: { items: [] },
})
state = reduceOrchestrationState(state, {
  type: 'search_recorded', result: { search_token: 'token-1' }, searchToken: 'token-1', capabilityFit: { fit: 'fully_satisfies' },
})
assert.equal(state.phase, 'searched')
state = reduceOrchestrationState(state, { type: 'tool_completed', toolCallId: 'inspect-1', name: 'scripts_inspect', result: {} })
assert.equal(state.phase, 'inspected')
state = reduceOrchestrationState(state, { type: 'tool_completed', toolCallId: 'run-1', name: 'scripts_run', result: {} })
assert.equal(state.phase, 'ran')
assert.equal(state.toolRounds, 3)
```

Also prove the reducer does not mutate earlier states, a later search cannot regress `ran`, and continuation selectors reject aborted/no-search/already-ran/round-limit states.

Run:

```bash
cd app && node --test agent-worker/src/orchestrationState.test.mjs
```

Expected RED: module is missing.

- [x] **Step 2: Implement the minimal pure reducer**

State shape:

```javascript
{
  phase: 'idle',
  toolRounds: 0,
  toolResults: [],
  lastSearchResult: null,
  lastSearchToken: '',
  lastCapabilityFit: null,
}
```

Phase ordering is `idle < searched < inspected < ran`; transitions may advance but never regress. `tool_completed` appends a fresh tool result and increments once. `search_recorded` stores a normalized token/result/fit. Unknown actions throw so drift is visible in tests.

- [x] **Step 3: Integrate the reducer into `runtimeAdapter.mjs`**

Replace `toolResults`, `toolRounds`, `lastSearchResult`, `lastSearchToken`, `lastCapabilityFit`, `didInspect`, `didRun`, and the never-incremented `executeNudgeCount` with one local reducer state. Both auto-invoked tools and provider-emitted tools must dispatch the same `tool_completed` action. Search result recording must dispatch `search_recorded` before emitting `capability_match`.

Use selectors for force-tools and auto-continuation decisions. Every return object must read `orchestration.toolRounds`. Provider input must receive a shallow copy of `orchestration.toolResults`.

Do not change:

- Gateway-supplied tool allowlisting;
- the 12-round limit;
- approval and required-parameter pauses;
- capability selection or messages;
- error/abort terminal mapping.

- [x] **Step 4: Run reducer and Worker behavior suites as GREEN**

Run:

```bash
cd app && node --test \
  agent-worker/src/orchestrationState.test.mjs \
  agent-worker/src/runtimeAdapter.test.mjs \
  agent-worker/test/runtimeAdapter.test.mjs
```

Expected GREEN: pure transitions pass and all existing routing/approval/analysis behavior remains unchanged.

## Task 5: Add Deduplicated, Cancellation-Aware Worker Restart Backoff

**Files:**

- Modify: `app/src/agentWorkerSupervisor.js`
- Modify: `app/src/agentWorkerSupervisor.test.js`

**Interfaces:**

- Produces: exported immutable `DEFAULT_RESTART_BACKOFF_MS = [1000, 4000, 16000]`.
- Preserves: `createAgentWorkerSupervisor({ restartMax, restartBackoffMs })`, accepting a number for short legacy tests or an array for a custom ladder.
- Adds diagnostics: `restartScheduled: boolean`.

- [x] **Step 1: Add default-backoff and duplicate-signal tests as RED**

Assert the exported default exactly equals `[1000, 4000, 16000]`.

Create a supervisor with `restartBackoffMs: [5, 10, 20]`, start a turn, then emit both `error` and `exit` from the same worker before the first delay expires. Assert:

- `restartCount === 1`;
- `restartScheduled === true`;
- exactly one replacement Worker exists after the first delay;
- interruption is posted at most once for the active turn.

Expected RED: current default is `100`, no schedule diagnostic exists, and duplicate signals can schedule multiple replacements.

- [x] **Step 2: Add stop-cancellation and ladder tests as RED**

Prove `stop()` during a pending 20 ms custom restart prevents any replacement Worker. Separately drive three failures with `[1, 4, 16]` and prove the fourth crash is parked at `restartMax=3`.

- [x] **Step 3: Implement one in-flight restart timer**

Normalize configuration once:

```javascript
const DEFAULT_RESTART_BACKOFF_MS = Object.freeze([1000, 4000, 16000])
const restartDelays = Array.isArray(restartBackoffMs)
  ? restartBackoffMs.map(normalizeDelay)
  : Array.from({ length: restartMax }, () => normalizeDelay(restartBackoffMs))
```

`scheduleRestart()` must return early when stopping, exhausted, or a restart timer is already pending. Select the delay by current attempt index, increment `restartCount` only when scheduling succeeds, set `restartScheduled`, and clear the claim before spawning. `drain()`/`stop()` must clear all timers and the claim. A late cleanup completion must observe `stopping` and never schedule.

- [x] **Step 4: Run Supervisor tests as GREEN**

Run:

```bash
cd app && node --test src/agentWorkerSupervisor.test.js
```

Expected GREEN: existing lifecycle tests plus new backoff/dedupe/cancellation tests pass without real-second sleeps.

## Task 6: Full Verification, Scope Audit, and Local Delivery Commit

**Files:**

- Modify: `docs/superpowers/plans/2026-07-16-agent-runtime-reducer-hardening.md` (mark completed checkboxes)
- Create: `docs/superpowers/verification/2026-07-16-agent-runtime-reducer-hardening.md`

**Interfaces:**

- Produces: fresh full-suite evidence and one local implementation commit after the frozen checkpoint.

- [x] **Step 1: Run focused cross-layer verification**

```bash
./venv/bin/python -m unittest \
  tests.test_agent_turn_lifecycle \
  tests.test_agent_approval_orchestration \
  tests.test_agent_author_tools \
  tests.test_agent_c1_tools \
  tests.test_agent_api \
  tests.test_api_task_lifecycle -v
cd app && node --test \
  src/renderer/utils/agentTurnPolling.test.js \
  src/renderer/utils/agentWorkbenchState.test.js \
  agent-worker/src/orchestrationState.test.mjs \
  agent-worker/src/runtimeAdapter.test.mjs \
  agent-worker/test/runtimeAdapter.test.mjs \
  src/agentWorkerSupervisor.test.js
```

Expected: every focused suite passes.

- [x] **Step 2: Run full Python and app suites**

Use a disposable backend data root, seed it only from this worktree's checked-in adapters, initialize its own SQLite schema, and delete it after the test process exits:

```bash
test_root=$(mktemp -d /tmp/crawshrimp-agent-browser-full.XXXXXX)
trap 'rm -rf "$test_root"' EXIT
cp -R adapters "$test_root/adapters"
CRAWSHRIMP_DATA="$test_root" ./venv/bin/python -c 'from core import data_sink; data_sink.init_db()'
CRAWSHRIMP_DATA="$test_root" ./venv/bin/python -m unittest discover -s tests -p 'test*.py' -q
cd app && npm test
```

Expected: zero failures; report exact discovered counts rather than copying old counts.

- [x] **Step 3: Run static/delivery checks**

```bash
git diff --check
cd app && npm run build
git status --short --branch --untracked-files=normal
```

Expected: diff check and build exit 0; status lists only intentional implementation files plus the preserved runtime-only Electron directory.

- [x] **Step 4: Audit the plan and deferred rewind boundary**

Confirm every completed status can be traced to a fresh command/test result. Confirm the implementation does not add conversation rewind, remote rollback claims, new browser control, new model providers, or a second durable store.

Document the deferred boundary exactly:

- future rewind may truncate chat messages, cached prompt text, local adapter drafts, or unsubmitted orchestration state;
- it may not delete/alter an already submitted run record to pretend the merchant operation did not happen;
- compensating remote actions require a separately designed, approved tool with its own idempotency and evidence.

- [x] **Step 5: Write verification evidence and create the local commit**

The verification document must include command, exit code, exact pass/fail counts, changed-file map, Grok principles adopted, and explicit L2/not-pushed status.

Stage only tracked implementation/plan/verification files—never `.electron-user-data-agent-browser-electron-l2-live/`—and create:

```bash
git commit -m "fix(agent): serialize runtime state transitions"
```

Expected: local commit succeeds; branch remains unpushed.

## Acceptance Criteria

- Python full suite is green from a test process isolated from the live 9222 Chrome.
- Every public terminal path (`cancel`, `interrupt`, `settle`, startup recovery, prepared-intent failure) converges on one async service finalizer.
- A completed turn cannot coexist with a nonterminal prepared intent or pending approval.
- Failed/cancelled/interrupted and already-terminal repair paths clean approvals, waiters, Worker tokens, and bound attachments idempotently.
- Prepared-intent cleanup and turn finalization have one lock order and do not deadlock when they race.
- Renderer polls every active turn with the correct per-turn cursor and never overlaps a request for the same turn.
- Worker orchestration has one reducer state and retains the existing search → inspect → run + approval behavior.
- Worker restart uses exactly 1 s, 4 s, and 16 s by default, deduplicates simultaneous crash signals, and is cancelled by stop/drain.
- No real-site L2 is run; no runtime profile is committed; no push/merge/PR occurs.
