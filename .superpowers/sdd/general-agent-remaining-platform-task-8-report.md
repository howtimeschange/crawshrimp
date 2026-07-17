# Task 8 Report: Hooks, Shell Sandbox, and Restart Recovery

## Status

Completed and committed locally.

## Implementation

- Added `core/agent/hooks.py` with trusted-project-only `HookService` for `pre_tool`, `post_tool`, `pre_install`, and `post_review`.
- Command hooks run as argv subprocesses without shell expansion, inherit a scrubbed environment, enforce timeout/output limits, and apply network trust policy.
- HTTP hooks require `allowed_hosts`, validate resolved targets, allow plain HTTP only to loopback, and reject cross-origin redirects.
- Hook audit is written to `agent_audit` without exposing configured command argv or hook URLs.
- `pre_tool` runs after permission and before `begin_tool_call`; `pre_install` gates adapter install before dispatch; `post_tool` and `post_review` are audit-only after persisted state.
- Shell execution now launches through `/usr/bin/sandbox-exec` for `network_policy=deny`; unavailable sandbox support fails closed.
- Shell `network_policy=allowlist` fails closed when hostname allowlists are configured because arbitrary shell host enforcement is not available.
- `agent_shell_tasks` now stores `process_id` and `process_generation`; old schemas are migrated with defaults.
- Service startup marks stale running shell tasks as `orphaned`, emits `shell_task` evidence, and backfills ops review evidence without reporting completion.
- Trust profiles now persist normalized `allowed_hosts` and trusted-project hook config.

## Verification

- RED: `PYTHONPATH=. venv/bin/python -m unittest tests.test_agent_hooks_sandbox_recovery tests.test_agent_shell_tools -v`
  - Failed as expected before implementation: missing HookService, missing sandbox constant/enforcement, allowlist not fail-closed, missing process metadata.
- GREEN: `PYTHONPATH=. venv/bin/python -m unittest tests.test_agent_hooks_sandbox_recovery tests.test_agent_shell_tools tests.test_agent_trust tests.test_agent_author_tools tests.test_agent_turn_lifecycle -v`
  - Passed: 94 tests.
- Syntax: `PYTHONPATH=. venv/bin/python -m py_compile core/agent/hooks.py core/agent/shell.py core/agent/shell_tools.py core/agent/store.py core/agent/service.py core/agent/trust.py tests/test_agent_hooks_sandbox_recovery.py tests/test_agent_shell_tools.py`
  - Passed.
- Diff check: `git diff --check`
  - Passed.

## Notes

- `core/agent/shell_tools.py` is included because it now passes the gateway process generation into shell task creation.
- No browser, Electron, L2, push, merge, or PR actions were run.
- The two protected docs present before work were preserved and left untracked.
