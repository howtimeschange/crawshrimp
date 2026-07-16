# Agent Runtime Reducer Hardening Verification

**Date:** 2026-07-16
**Worktree:** `/Users/xingyicheng/Documents/crawshrimp/.worktrees/agent-browser-workspace`
**Branch:** `codex/agent-browser-workspace`
**Frozen pre-improvement checkpoint:** `01e47cb2a44e588ff7d00c65b96586a381f1a851`
**Grok Build reference:** `/Users/xingyicheng/Documents/grok-build` at `c68e39f60462f28d9be5e683d9cbe2c57b1a5027`

## Result

The hardening plan is implemented and verified locally. Gateway/SQLite remains the only durable authority; Renderer polling and Worker orchestration remain projections. No live frontend/backend service was started, no real-site L2 action was run, and no push, merge, PR, or publication was performed.

The delivery commit message is `fix(agent): serialize runtime state transitions`. The report records the message rather than a self-referential commit hash because this file is part of that commit.

## Grok Build principles adopted

| Grok source | Principle adopted | Crawshrimp boundary |
| --- | --- | --- |
| `crates/codegen/xai-chat-state/src/actor/mod.rs` and `src/commands.rs` | One owner applies typed mutations serially | Immutable `FinishTurnCommand` and a per-turn async finalizer lock |
| `xai-grok-shell` pending interaction/tool-call code | Pending work has explicit phases and terminal cleanup | One finalizer cleans prepared intents, approvals, waiters, Worker tokens, and attachments |
| `xai-grok-shell/src/session/storage/` | Rebuild projections from durable ordered records | Every active turn replays from its own persisted event cursor |
| `xai-grok-shell/src/session/mcp_restart.rs` | Single in-flight restart plus cancellation-aware `1s/4s/16s` backoff | One Electron Worker restart claim, timer, generation, and bounded ladder |
| `xai-grok-workspace/src/session/checkpoint_store.rs` | Rewind is a local checkpoint concern | Deferred to chat/local drafts only; never claims a remote merchant side effect was undone |

The Rust actor runtime, JSONL/session storage, MCP implementation, and checkpoint format were not copied. Crawshrimp keeps Python/FastAPI, SQLite, Electron, Vue, and the existing approval/browser trust boundaries.

## Behavior delivered

### Gateway lifecycle

- `FinishTurnCommand` accepts public terminal statuses plus internal `expired`, trims identifiers/reasons, and snapshots checkpoints immutably.
- `cancel`, `interrupt`, `settle`, prepared-intent failure/expiry, and startup recovery converge on `AgentService.finish_turn()`.
- Completion fails closed while a nonterminal prepared intent, pending approval, or non-success script run remains.
- Failure/cancellation/interruption/expiry and legacy already-terminal repair clean intents, approvals, waiters, tokens, and bound attachments idempotently.
- Turn finalization has one lock order: turn → prepared. A prepared cleanup releases its per-intent lock before calling the turn finalizer.
- `/settle` and startup recovery explicitly await the async lifecycle.

### Renderer replay

- All active sessions are enumerated, not only the selected session.
- Each turn uses `session.turnCursors[turnId]` independently.
- Same-turn requests are deduplicated; sibling turns run concurrently through `Promise.allSettled`; one failed turn does not discard a successful sibling.

### Worker orchestration and restart

- Search/inspect/run progression, tool rounds/results, search token/result, and capability fit are held in one pure reducer with phases `idle → searched → inspected → ran`.
- Existing tool allowlisting, 12-round cap, approval pauses, required-parameter pauses, and search → inspect → run behavior remain in place.
- Supervisor restart defaults are the frozen `[1000, 4000, 16000]` ladder; numeric legacy test delays still work.
- Simultaneous `error` + `exit` signals claim one pending restart. `stop()` cancels it, and drain generation invalidates late crash continuations while retaining fail-closed behavior if Gateway interruption persistence fails.

## RED → GREEN evidence

| Regression | RED evidence | GREEN evidence |
| --- | --- | --- |
| Supervisor backoff/dedupe/stop | 18 tests: 15 pass, 3 fail (`DEFAULT_RESTART_BACKOFF_MS`, duplicate count `2`, missing `restartScheduled`) | 19 tests: 19 pass after adding the drain race case |
| Drain vs late crash continuation | New test produced a second Worker while Gateway interruption was unresolved | Same test keeps one Worker, zero restart claims, and preserves the un-killed Worker on persistence failure |
| Prepared cleanup vs turn finalizer lock order | Focused test timed out after 0.5 s with each task waiting on the opposite lock | Focused test completed in 0.029 s; final lifecycle suite includes the regression |
| Gateway lifecycle cleanup | New lifecycle module originally exposed dangling intent/approval/token/attachment paths | Final lifecycle and cross-layer suites pass with one terminal event and idempotent cleanup |
| Renderer all-active replay | Polling module was absent | Target enumeration, cursor separation, all-settled behavior, and same-turn dedupe pass |
| Worker reducer | Reducer module was absent | Phase, immutability, continuation, and existing runtime routing suites pass |

## Fresh verification commands

| Command | Exit | Exact result |
| --- | ---: | --- |
| `CRAWSHRIMP_DATA=<isolated-tmp> ./venv/bin/python -m unittest tests.test_agent_turn_lifecycle tests.test_agent_approval_orchestration tests.test_agent_author_tools tests.test_agent_c1_tools tests.test_agent_api tests.test_api_task_lifecycle -v` | 0 | `Ran 188 tests in 30.853s` — `OK` |
| `cd app && node --test src/renderer/utils/agentTurnPolling.test.js src/renderer/utils/agentWorkbenchState.test.js agent-worker/src/orchestrationState.test.mjs agent-worker/src/runtimeAdapter.test.mjs agent-worker/test/runtimeAdapter.test.mjs src/agentWorkerSupervisor.test.js` | 0 | 94 tests, 94 pass, 0 fail |
| Seed checked-in adapters + initialize SQLite under `CRAWSHRIMP_DATA=<isolated-tmp>`, then `./venv/bin/python -m unittest discover -s tests -p 'test*.py' -q` | 0 | `Ran 975 tests in 116.147s` — `OK (skipped=1)` |
| `cd app && npm test` | 0 | 548 tests, 548 pass, 0 fail |
| `git diff --check` | 0 | No whitespace errors |
| `cd app && npm run build` | 0 | Vite build, `dist/agent-worker/index.cjs`, arm64/x64 Electron packaging and signing completed |

Both Python commands used disposable `/tmp` data roots and never reused the running development backend's database. The full suite copied only the worktree's checked-in adapter catalog into that root and initialized a separate `crawshrimp.db`; the directory was removed automatically on exit. The run emitted expected fixture/failure-path warnings but no test failure. Its catalog test rewrote the historical 2026-07-14 matrix from the isolated 20-adapter fixture; that generated change was explicitly restored and is not part of this delivery.

The first full Node attempt had one transient 1-second Worker-message timeout in `bootstrap can be aborted before Gateway responds` (547/548). The exact test then passed alone in 209.831 ms, and a fresh full rerun passed 548/548 with exit 0. Node also emitted existing module-type and bundle-size warnings.

## Changed-file map

| Area | Files | Purpose |
| --- | --- | --- |
| Gateway command/finalizer | `core/agent/turn_lifecycle.py`, `core/agent/service.py`, `core/api_server.py` | Typed terminal command, serialized lifecycle/cleanup, awaited API and recovery |
| Gateway regressions | `tests/test_agent_turn_lifecycle.py`, `tests/test_agent_api.py`, `tests/test_agent_c1_tools.py`, `tests/test_api_task_lifecycle.py` | Lifecycle concurrency/cleanup, async settle, completion guard, health dependency isolation |
| Renderer replay | `app/src/renderer/utils/agentTurnPolling.js`, `.test.js`, `app/src/renderer/views/AgentWorkbench.vue` | All-active per-turn cursor polling with dedupe and all-settled isolation |
| Worker reducer | `app/agent-worker/src/orchestrationState.mjs`, `.test.mjs`, `runtimeAdapter.mjs` | Explicit orchestration phase and state ownership |
| Worker supervisor | `app/src/agentWorkerSupervisor.js`, `.test.js` | Single restart claim, default ladder, stop/drain cancellation and race coverage |
| Durable delivery docs | `docs/superpowers/plans/2026-07-16-agent-runtime-reducer-hardening.md`, this report | Grok mapping, executed checklist, evidence, boundaries |

## Scope and isolation audit

- No conversation rewind implementation was added.
- A future rewind may truncate chat messages, cached prompt text, local adapter drafts, or unsubmitted orchestration state.
- It may not delete or alter an already submitted run record to pretend a merchant operation did not happen.
- Any compensating remote action requires a separately designed and approved tool with its own idempotency and evidence.
- No new browser control path, model provider, durable store, or IPC privilege was introduced.
- No live service was launched. If a later live verification is required, it must use distinct frontend/backend ports, a distinct `data_root`, and a distinct Electron user-data directory, then prove `/health` and process cwd ownership before use.
- `.electron-user-data-agent-browser-electron-l2-live/` remains untracked; no file contents were opened, and nothing under it was staged, deleted, or committed.
- Local build artifacts remain ignored. The branch remains local and unpushed.
