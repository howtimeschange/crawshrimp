# Agent Planner Capability Broker Verification

| Gate | Status | Evidence |
|---|---|---|
| L0 Planner/Broker unit tests | Pass | `node --test app/agent-worker/src/intentPlanner.test.mjs app/agent-worker/src/capabilityBroker.test.mjs` passed 9 tests. |
| L1 Worker Semir plan-first regression | Pass | `node --test app/agent-worker/src/runtimeAdapter.test.mjs --test-name-pattern "plan-first|pending awaiting|auto execute|semir style-code"` passed 22 tests. |
| L1 Gateway atom coverage | Pass | `python -m unittest tests.test_agent_capability_atoms tests.test_semir_cloud_drive_manifest tests.test_agent_full_catalog_matrix` passed 17 tests, including all catalog rows carrying capability atoms. |
| L1 UI reducer progress | Pass | `node --test app/src/renderer/utils/agentWorkbenchState.test.js --test-name-pattern "intent_plan|tool_call steps"` passed 30 tests. |
| L2 real Electron Browser Workspace | Blocked until explicit safe account, allowlist, active session, browser binding, and Electron window identity are confirmed | `python scripts/agent-l2-experience-smoke.py --scenario semir-planner-broker --item-code 208326102205 --require-events intent_plan,capability_match,approval_required,browser_workspace,result_files` |

L2 must not be marked green from fake runtime or fixture evidence.
