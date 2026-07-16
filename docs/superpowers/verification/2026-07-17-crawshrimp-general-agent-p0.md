# Crawshrimp General Agent P0 Verification

Branch: `codex/agent-browser-workspace`

Verified:

- TrustProfile and PermissionRequest contracts.
- Workspace read/list/grep/apply_patch/write/diff contracts.
- Shell foreground execution contract.
- Gateway dispatch for workspace and shell tools.
- Conversation reducer/cards for permission, shell, and diff events.
- P0 contract path for `developer_workspace`.

Commands:

- `PYTHONPATH=. venv/bin/python -m unittest tests.test_agent_trust tests.test_agent_workspace_tools tests.test_agent_shell_tools tests.test_agent_goals_skills_trace tests.test_agent_tool_harness tests.test_agent_store tests.test_agent_api tests.test_agent_author_tools tests.test_agent_browser_binding tests.test_agent_general_p0_contract -v`
- `node --test app/agent-worker/src/runtimeAdapter.test.mjs app/agent-worker/src/capabilityBroker.test.mjs app/agent-worker/src/intentPlanner.test.mjs app/src/renderer/utils/agentWorkbenchState.test.js app/src/renderer/components/AgentPermissionCard.test.js app/src/renderer/components/AgentShellCard.test.js app/src/renderer/components/AgentDiffCard.test.js app/src/agentEventDto.test.js`

Results:

- Backend targeted bundle: 112 tests passed.
- Worker/renderer targeted bundle: 85 tests passed.

Environment note:

- The plan template used `.venv/bin/python`, but this worktree has `venv/` and no `.venv/`; validation used `venv/bin/python`.

Live L2:

- Not run.
- Requires explicit user authorization, independent ports, independent `data_root`, independent Electron user-data, and a temporary repo/worktree for shell/workspace tasks.
