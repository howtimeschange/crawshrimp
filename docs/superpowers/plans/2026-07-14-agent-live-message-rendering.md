# Agent Live Message Rendering Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Restore the real Electron chat contract so a successfully submitted user message remains visible and streamed assistant deltas survive the public DTO boundary without reintroducing structured-clone failures or private-field leaks.

**Architecture:** Keep Gateway events as the durable source of truth and Electron Main as the Renderer security boundary. Extend only the explicit public payload allowlist for the three safe message fields emitted by the production Worker, then append the accepted user prompt locally when the queued turn is projected into the selected session.

**Tech Stack:** Python 3 / FastAPI / `unittest`, Electron Main + preload / Node test runner, Vue 3 Renderer.

## Global Constraints

- Do not read, print, log, persist in reports, or expose any Agent Key or provider credential.
- Do not delete, clean, stage, or otherwise mutate `.crawshrimp-dev-agent-browser/` or `.electron-user-data-agent-browser/`.
- Do not stage or overwrite `.superpowers/sdd/task-1-report.md`, `.superpowers/sdd/task-3-report.md`, or `.superpowers/sdd/task-4-report.md`.
- Public events may expose `message_id`, `delta`, and `content` only through the existing clone-safe and recursive forbidden-key filters; tokens, credentials, paths, CDP/WebSocket data, target IDs, and runtime/target/browser generations remain private.
- The accepted user prompt is appended only after `startTurn` succeeds, is scoped by session and turn, and is not duplicated when queued state is projected more than once.
- Every behavior change follows strict RED -> verify expected failure -> minimal GREEN -> focused regression -> commit.
- G2 remains explicitly blocked until real Windows x64 and macOS notarization/release evidence exists.

---

### Task 1: Preserve the Complete Public Chat Stream

**Files:**
- Modify: `core/agent/event_dto.py`
- Modify: `tests/test_agent_api.py`
- Modify: `app/src/agentEventDto.js`
- Modify: `app/src/agentEventDto.test.js`
- Modify: `app/src/agentEventsMain.test.js`
- Modify: `app/src/renderer/utils/agentWorkbenchState.js`
- Modify: `app/src/renderer/utils/agentWorkbenchState.test.js`
- Modify: `app/src/renderer/views/AgentWorkbench.vue`
- Modify: `tests/agent-workbench-navigation.test.js`

**Interfaces:**
- Consumes: production Worker `message_delta` payload `{ message_id: string, role: "assistant", delta: string }` and successful `agent:start-turn` result `{ turn_id, status }`.
- Produces: public clone-safe message events retaining `message_id`, `role`, `delta`, optional `content`; `applyTurnQueued(state, sessionId, turn, userContent?)` projecting one local user message with id `user-<turn_id>`.

- [ ] **Step 1: Write failing public DTO regressions**

Add JavaScript and Python tests using the exact production Worker payload:

```javascript
const event = {
  event_id: 'assistant-turn-live-delta-1',
  type: 'message_delta',
  payload: {
    message_id: 'assistant-turn-live',
    role: 'assistant',
    delta: 'LIVE-IPC-OK',
    token: 'must-not-cross',
  },
}

assert.deepEqual(normalizeAgentEventForRenderer(event), {
  event_id: 'assistant-turn-live-delta-1',
  type: 'message_delta',
  payload: {
    message_id: 'assistant-turn-live',
    role: 'assistant',
    delta: 'LIVE-IPC-OK',
  },
})
```

The Python API regression must POST the same payload through the Worker event route, GET it through `/agent/turns/<turn_id>/events`, and assert the three public fields survive while the forbidden token does not. The Main joined regression must pass the event through `createProtectAgentEventsForRenderer()` and then `reduceAgentEvents()`, proving the final assistant message is `LIVE-IPC-OK` and `structuredClone()` succeeds.

- [ ] **Step 2: Write failing accepted-user-message regressions**

Extend the queued-turn state test:

```javascript
let next = applyTurnQueued(state, 'session-a', { turn_id: 'turn-a', status: 'queued' }, '只回复：LIVE-IPC-OK')
next = applyTurnQueued(next, 'session-a', { turn_id: 'turn-a', status: 'queued' }, '只回复：LIVE-IPC-OK')

assert.deepEqual(next.sessions['session-a'].messages, [{
  id: 'user-turn-a',
  role: 'user',
  text: '只回复：LIVE-IPC-OK',
  sequence: 0,
}])
```

Add a component contract assertion that `submitTurn()` passes `content` into `applyTurnQueued()` only after `window.cs.agent.startTurn()` resolves. A rejected start must continue to leave the message absent.

- [ ] **Step 3: Run RED and confirm the observed failures**

Run:

```bash
node --test \
  app/src/agentEventDto.test.js \
  app/src/agentEventsMain.test.js \
  app/src/renderer/utils/agentWorkbenchState.test.js \
  tests/agent-workbench-navigation.test.js
PYTHONPATH=. python3 -m unittest tests.test_agent_api -v
```

Expected: production `message_delta` loses `message_id` and `delta`; the queued turn contains no user message; private-field and clone-safety assertions remain green.

- [ ] **Step 4: Implement the narrow DTO and queued-state changes**

Add exactly these generic message payload keys to both Python and JavaScript public allowlists:

```text
message_id
delta
content
```

Extend `applyTurnQueued` with an optional fourth argument. After setting the accepted turn id/status, append this exact local message only when trimmed content and turn id are non-empty and no message with the same id already exists:

```javascript
{
  id: `user-${current.turnId}`,
  role: 'user',
  text: String(userContent).trim(),
  sequence: 0,
}
```

Change `AgentWorkbench.vue` to call:

```javascript
ObjectAssign(state, applyTurnQueued(state, sessionId, turn, content))
```

Do not relax `isForbiddenPublicKey`, `toCloneSafeValue`, `_clone_safe`, evidence rules, or approval-specific allowlists.

- [ ] **Step 5: Run GREEN and focused chat/IPC suites**

Run the RED commands again, then:

```bash
node --test \
  tests/browser-workspace-ui.test.js \
  tests/browser-screencast-ipc.test.js \
  app/agent-worker/test/runtimeAdapter.test.mjs
cd app && npm test
```

Expected: all pass; the joined event produces one assistant message, the accepted prompt produces one user message, and no structured-clone/private-field regression appears.

- [ ] **Step 6: Commit**

```bash
git add \
  core/agent/event_dto.py tests/test_agent_api.py \
  app/src/agentEventDto.js app/src/agentEventDto.test.js \
  app/src/agentEventsMain.test.js \
  app/src/renderer/utils/agentWorkbenchState.js \
  app/src/renderer/utils/agentWorkbenchState.test.js \
  app/src/renderer/views/AgentWorkbench.vue \
  tests/agent-workbench-navigation.test.js
git commit -m "fix(agent): render live chat messages"
```

- [ ] **Step 7: Verify in the real Electron Renderer**

Restart only the current worktree Electron process so its Python backend and Main code use the new commit; keep the worktree-owned managed Chrome on `9222` running. In the real Renderer, send `只回复：LIVE-IPC-OK` and require all of:

```text
one visible user message
one visible assistant message containing LIVE-IPC-OK
terminal completed state
no "An object could not be cloned"
no 198.18.1.10 forbidden-address error
no preload/module-not-found or dev-token fallback error
```

Record only safe counts/statuses in the verification document; do not record credentials, runtime targets, CDP/WebSocket values, or attachment contents.
