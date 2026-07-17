# Task 7 Report: Atomic Workspace Checkpoints and Rollback

Worktree: `/Users/xingyicheng/Documents/crawshrimp/.worktrees/agent-browser-workspace`
Branch: `codex/agent-browser-workspace`
Starting HEAD: `ae9bbb132e3480a1e182ccf460e779f090c6a696`

## Implemented

- Added v1 private preimage snapshots under `data_root/agent-workspace-checkpoints/{session_id}/{checkpoint_id}` with temp directory staging, raw byte blobs, manifest, fsync best effort, and same-filesystem rename.
- Reworked workspace writes so `apply_patch` and `write_file` preflight all edits before mutation, coalesce repeated edits to one file, reject invalid UTF-8/NUL patch targets, reject symlink/special/denied/private paths, and install via same-directory temp plus `os.replace`.
- Added caught-failure compensation for replace and checkpoint DB failures. This provides validation atomicity, per-file atomic replacement, and ordinary failure rollback; it does not claim cross-file crash atomicity.
- Added checkpoint schema/migration fields for snapshot version, rollback status/result, rollback claim, terminal time, tool call, and event binding. Legacy rows remain `snapshot_version=0`, `rollback_status=unavailable`.
- Added `workspace.rollback` with permission/risk/schema wiring through registry, harness, capability graph, service, and workspace tool dispatch.
- Rollback gates session/root/manifest/blob/path policy, restores only files whose current hash equals recorded `new_hash`, refuses diverged files, persists the first terminal result, audits once, and returns idempotent replay without rewriting or duplicating the event.
- Hard-excluded `agent-workspace-checkpoints` from trust path reads, including the `data_root == workspace_root` case.
- Extended Python/JS DTOs, reducer state, and `AgentDiffCard` so rollback status/counts/hash/disposition fields are preserved only when safe and rendered as status text only. No direct UI rollback button was added.

## Planned Deviation From Brief File List

The brief file list was insufficient for current architecture. I intentionally included:

- `core/agent/service.py`: pass `data_root`, permission-gate rollback, emit/bind first rollback `workspace_diff`, suppress replay duplicate events.
- `core/agent/trust.py`: unconditional private checkpoint-tree exclusion.
- `core/agent/capability_graph.py`: explicit rollback local-write risk.
- `app/src/renderer/utils/agentWorkbenchState.js`: preserve rollback projection through replay/serialize/hydrate.
- Focused tests in `tests/test_agent_api.py`, `tests/test_agent_tool_harness.py`, `tests/test_agent_capability_graph.py`, `app/src/agentEventDto.test.js`, `app/src/renderer/utils/agentWorkbenchState.test.js`, and `app/src/renderer/components/AgentDiffCard.test.js`.

## TDD Evidence

RED was run before production edits:

- `PYTHONPATH=. venv/bin/python -m unittest tests.test_agent_workspace_rollback tests.test_agent_workspace_tools tests.test_agent_tool_harness tests.test_agent_capability_graph tests.test_agent_api -v`
  - Failed as expected on missing `WorkspaceService(data_root=...)`, missing `WorkspaceTools(data_root=...)`, no rollback schema/tool/risk/event, and write results lacking `checkpoint_id`.
- `node --test app/src/agentEventDto.test.js app/src/renderer/utils/agentWorkbenchState.test.js app/src/renderer/components/AgentDiffCard.test.js`
  - Failed as expected because rollback hashes/status/counts were dropped and the diff card had no rollback status projection.

GREEN validation:

- `PYTHONPATH=. venv/bin/python -m unittest tests.test_agent_workspace_rollback tests.test_agent_workspace_tools tests.test_agent_store tests.test_agent_trust tests.test_agent_tool_harness tests.test_agent_capability_graph tests.test_agent_api -v` -> 102 tests OK.
- `node --test app/src/agentEventDto.test.js app/src/renderer/utils/agentWorkbenchState.test.js app/src/renderer/components/AgentDiffCard.test.js` -> 60 tests OK.
- `venv/bin/python -m py_compile core/agent/workspace.py core/agent/store.py core/agent/workspace_tools.py core/agent/service.py core/agent/event_dto.py core/agent/trust.py core/agent/capability_graph.py` -> OK.
- `git diff --check` -> OK.

## Residual Limits

- Multi-file crash atomicity is not claimed. A process or host crash between per-file replaces can still expose partial multi-file state; Task 8 owns restart recovery/orphan reconciliation.
- Snapshot retention/quota is not defined here. Task 7 keeps preimages to make rollback reliable.
- Binary patching remains unsupported by `apply_patch`; invalid UTF-8 and NUL-bearing files are rejected to avoid silent corruption.
- Rollback UI is status-only. A button needs a separate renderer/API command path that creates a permissioned agent tool call.

## Review Remediation

Follow-up review found three gaps: private snapshot paths could follow preseeded symlinks, concurrent rollback claims could return an empty in-progress result, and the private-tree symlink regression needed explicit coverage.

RED remediation run:

- `PYTHONPATH=. venv/bin/python -m unittest tests.test_agent_workspace_rollback -v`
  - Failed as expected on root/session private symlink snapshot writes, symlinked private rollback reads returning `restored`, and second rollback claim missing `checkpoint_id`/`rolling_back`.

Fixes:

- Added lstat-based private component validation for `data_root`, `agent-workspace-checkpoints`, session dir, temp dir, final checkpoint dir, manifest parent/file, and blob parent/file.
- Snapshot creation now rejects pre-existing symlink/special private components before blob or manifest writes and creates missing `data_root` safely when needed.
- Rollback reads now block on private symlink/special components without mutating workspace targets.
- `claim_workspace_rollback()` now returns a stable in-progress result with `checkpoint_id` and `rollback_status='rolling_back'`; only terminal stored results are marked `idempotent_replay`.

GREEN remediation validation:

- `PYTHONPATH=. venv/bin/python -m unittest tests.test_agent_workspace_rollback tests.test_agent_workspace_tools tests.test_agent_store tests.test_agent_trust tests.test_agent_tool_harness tests.test_agent_capability_graph tests.test_agent_api -v` -> 106 tests OK.
- `node --test app/src/agentEventDto.test.js app/src/renderer/utils/agentWorkbenchState.test.js app/src/renderer/components/AgentDiffCard.test.js` -> 60 tests OK.
- `venv/bin/python -m py_compile core/agent/workspace.py core/agent/store.py` -> OK.
