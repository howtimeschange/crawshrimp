# Task 8 Report: Worker Lifecycle Supervisor and Gateway Turn Orchestration

## Summary

Implemented Task8 with TDD:

- Added `app/src/agentWorkerSupervisor.js` and focused Node tests for protocol handshake, crash interruption, restart cap, abort dedupe, broken pipe handling, and diagnostics redaction.
- Added worker-token-backed Gateway APIs for bootstrap, idempotent worker events, cancel/interrupted transitions, and Task7 Worker compatibility aliases.
- Added SQLite-backed `agent_worker_tokens`, active-turn listing, and idempotent worker event persistence.
- Wired Electron Main to issue short-lived worker tokens, spawn the built CJS Worker only through Main, orchestrate `startTurn`/`cancelTurn`, and expose only the five preload agent methods.
- Added terminal `turn_settled` handling so Worker settlement maps to one Gateway settle call and emits one terminal supervisor event.
- Included active agent turns in runtime install readiness so update drain blocks while agent turns are active.

## TDD Evidence

RED:

- `cd app && node --test src/agentWorkerSupervisor.test.js`
  - Failed with missing `./agentWorkerSupervisor`.
- `PYTHONPATH=. python3 -m unittest tests.test_agent_api -v`
  - Failed with missing `AgentService.issue_worker_token`.

GREEN / Regression:

- `cd app && node --test src/agentWorkerSupervisor.test.js`
  - PASS: 5 tests.
- `cd app && npm test`
  - PASS: 256 tests.
- `PYTHONPATH=. python3 -m unittest tests.test_agent_api tests.test_agent_store tests.test_agent_approvals tests.test_runtime_install_guard -v`
  - PASS: 35 tests.
- `PYTHONPATH=. python3 -m unittest discover -s tests -v`
  - PASS: 635 tests, 1 skipped.

## Notes

- The bundled Task7 Worker uses `/agent-worker/...` paths and bearer auth, so Task8 keeps the requested `/agent/worker/...` routes and adds compatibility aliases for the existing CJS Worker.
- The supervisor writes `start_turn` before awaiting Worker hello because the Task7 Worker emits hello only after bootstrap/start.
- Worker tokens are never exposed through preload; Main holds them only for Worker process env.
- The final self-review added the `turn_settled` regression to keep supervisor terminal state and Gateway persistence aligned.
