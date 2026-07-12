# Task 15 Report

## Status

DONE_WITH_CONCERNS

## RED

Command:

```bash
PYTHONPATH=. python3 -m unittest tests.test_agent_browser_binding tests.test_agent_approval_screenshot -v
```

Initial result: failed before implementation because the Task15 security interfaces did not exist:

- `BrowserBindingRequired` missing from `core.agent.capabilities.browser`
- `ApprovalEvidenceCaptureError` and `capture_approval_evidence` missing from `core.browser_workspace.service`

## GREEN

Commands:

```bash
PYTHONPATH=. python3 -m unittest tests.test_agent_browser_binding tests.test_agent_approval_screenshot -v
PYTHONPATH=. python3 -m unittest tests.test_agent_browser_binding tests.test_agent_approval_screenshot tests.test_agent_c1_tools tests.test_agent_approvals -v
PYTHONPATH=. python3 -m unittest tests.test_browser_binding_store tests.test_browser_session_binding tests.test_js_runner_binding_ownership tests.test_agent_author_tools -v
PYTHONPATH=. python3 -m unittest tests.test_agent_browser_binding tests.test_agent_approval_screenshot tests.test_agent_c1_tools tests.test_agent_approvals tests.test_browser_binding_store tests.test_browser_session_binding tests.test_js_runner_binding_ownership tests.test_agent_author_tools -v
npm --prefix app test -- --runInBand AgentApprovalCard
git diff --check
```

Results:

- New Task15 modules: 6 tests passed.
- Brief 4-module Python set: 44 tests passed.
- Related browser workspace/agent regression set: 43 tests passed.
- Combined Python set: 87 tests passed.
- App Node test command ran the app test suite: 311 tests passed, with existing module-type warnings only.
- `git diff --check`: passed.

## Design

- Approval tickets now persist and compare `browser_binding_id`, `runtime_generation`, `target_generation`, and `evidence_hash` in addition to the existing canonical args hash, scope, nonce, risk, artifact, and browser generation.
- `browser.observe` now requires an explicit `run_uid` or `browser_binding_id`; it resolves that through `BrowserRuntimeService` and uses the bound target id. `current_tab_id` and focused UI state are no longer sufficient.
- `BrowserRuntimeService.capture_approval_evidence(binding_id)` validates the binding is current, captures screenshot and URL from the exact target, and only then writes a safe relative artifact under `agent-approval-evidence/<binding_id>/<uuid>.png`.
- Public binding DTOs no longer expose private runtime/target generation fields. Private target/runtime data remains available only through private bootstrap paths.
- `AgentApprovalCard.vue` displays a safe approval evidence thumbnail or placeholder plus URL/time metadata without changing the existing three decision buttons.

## Files

- Added `tests/test_agent_browser_binding.py`
- Added `tests/test_agent_approval_screenshot.py`
- Modified `core/agent/models.py`
- Modified `core/agent/store.py`
- Modified `core/agent/approvals.py`
- Modified `core/agent/capabilities/browser.py`
- Modified `core/agent/service.py`
- Modified `core/browser_workspace/service.py`
- Modified `core/browser_workspace/store.py`
- Modified `core/api_server.py`
- Modified `app/src/renderer/components/AgentApprovalCard.vue`
- Updated `tests/test_agent_author_tools.py` for the explicit binding observe contract.

## Self Review / Concerns

- The implemented and tested path covers exact binding/generation/evidence consume, explicit observe binding, evidence artifact safety, DTO field redaction, and UI display.
- I did not rewrite `scripts.run` to block tool success until the Gateway task reaches terminal success. Existing `scripts.run`/C1 tests still assert the current submitted-run-ref behavior, so changing that contract needs a larger agent-worker/runtime design pass.
- I did not add a full end-to-end worker approval flow test that proves the model cannot fabricate the approval invocation payload. The lower-level approval consume comparison now rejects fabricated binding/generation/evidence values.
