# Task 4 Report: Transactional, Risk-Aware Approval Decisions

STATUS: PASS

## Scope

Implemented Dual Review Remediation Task 4 from `.superpowers/sdd/task-4-brief.md`:

- serialize prepared `allow_once` / `allow_session` / `reject` decisions;
- keep cancellation, interruption, expiry, and recovery able to claim later prepared states;
- make session grants stable across screenshot refreshes without weakening exact-target binding;
- persist and publish the claimed adapter task's declared risk;
- forbid session grants for `irreversible` tasks while retaining `allow_once`;
- expose the exact-target session scope in the approval card copy.

The brief's original file list did not include `core/models.py`. Controller inspection proved that production `adapter_loader` parses manifests through `TaskDefinition`, which previously discarded `risk`. `core/models.py` was therefore added as a necessary scope correction; without it, a dict-only test would pass while real manifest risk remained unavailable.

## Root Cause and Transaction Boundary

### Reject-after-allow race

The allow path already updated the approval (`pending -> approved -> consumed`) and prepared intent (`awaiting_approval -> dispatching`) inside one `BEGIN IMMEDIATE` transaction. Reject did not participate in that decision transaction. Instead, it called the generalized terminalization path whose claimable set was:

```text
awaiting_approval | dispatching | dispatched
```

That set is intentionally correct for cancel/interrupt/expiry/recovery, but it let a late reject terminalize a run that had already been authorized and dispatched.

`AgentStore.reject_pending_prepared_approval()` is now the single reject decision boundary. It starts `BEGIN IMMEDIATE`, re-reads both rows, requires approval=`pending` and intent=`awaiting_approval`, then atomically moves the intent into durable `terminal_cleanup` and the approval to `rejected`. Any other state raises `ApprovalStateConflict`. Runtime/resource cleanup happens only after this durable claim commits. Cancel/interrupt/expiry/recovery continue using their broader state claims.

### Session grant identity

`_prepared_session_grant_identity()` included the screenshot `evidence_hash` as `artifact_hash`. A fresh screenshot therefore changed the supposedly stable invocation hash and prevented legitimate reuse.

Only that volatile evidence component was removed. The reusable identity still binds:

- adapter id and task id;
- normalized params;
- declared effect/egress risk;
- browser binding id;
- runtime generation;
- target generation.

The store query additionally retains the approval ticket's browser generation, binding, runtime generation, target generation, canonical tool, schema version, session, risk, expiry, and active state checks. Exact-target authorization was not relaxed.

### Declared risk

Prepared `scripts.run` previously hardcoded `remote_mutate/business_detail` in the ticket, public event, and session identity. In addition, `TaskDefinition` discarded manifest `risk` before Agent code could inspect it.

`TaskDefinition` now preserves and validates the documented dual-axis risk shape. The prepared run resolves the exact adapter/task selected by the already claimed capability identity and passes it through `task_risk`. Missing risk remains conservatively `remote_mutate/business_detail`. The normalized risk is persisted in the approval ticket, emitted in the public payload, and included in the stable grant identity. Existing irreversible policy now correctly rejects `allow_session` without mutating pending state, while `allow_once` succeeds.

## RED Evidence

Baseline before new regressions:

```bash
PYTHONPATH=. python3 -m unittest tests.test_agent_approval_orchestration tests.test_agent_policy -v
```

Result: 28 tests, 28 pass.

Primary RED:

```bash
PYTHONPATH=. python3 -m unittest tests.test_agent_approval_orchestration tests.test_agent_policy -v
```

Result after adding behavior regressions: 33 tests, 4 failures and 2 errors.

Expected failures proved:

- late reject succeeded in both `dispatching` and `dispatched`;
- concurrent allow/reject returned two successful decisions;
- changed screenshot evidence prevented session-grant reuse;
- declared irreversible risk was persisted as hardcoded `remote_mutate`;
- production `TaskDefinition` omitted `risk` from `model_dump`.

UI RED:

```bash
node --test tests/browser-workspace-ui.test.js
```

Result: 14 tests, 13 pass, 1 expected failure for the old session-action copy.

Self-review RED 1:

```bash
PYTHONPATH=. python3 -m unittest tests.test_agent_approval_orchestration.AgentApprovalOrchestrationTests.test_task_risk_catalog_refresh_failure_releases_capability_claim -v
```

Result: 1 failure; a catalog refresh exception left `claimed_at/claim_owner` occupied. Moving risk resolution inside the existing compensation boundary fixed it.

Self-review RED 2:

```bash
PYTHONPATH=. python3 -m unittest tests.test_agent_policy.AgentPolicyTests.test_manifest_task_model_rejects_unknown_risk_axis -v
```

Result: 1 failure; the temporary unvalidated dict field accepted an undocumented effect axis. The minimal dual-axis validator fixed it.

Compatibility RED from expanded regression:

```bash
PYTHONPATH=. python3 -m unittest tests.test_adapter_loader tests.test_agent_approvals tests.test_agent_store tests.test_agent_approval_screenshot tests.test_temu_manifest tests.test_tmall_ops_manifest tests.test_semir_cloud_drive_manifest tests.test_vipshop_ops_manifest -v
```

First result: 57 tests, 56 pass, 1 error. `_public_approval_payload` had been made to depend implicitly on `self.store`. It was corrected to accept the already normalized claimed risk explicitly and retain conservative defaults for pure-call compatibility.

## GREEN Evidence

Focused Python:

```bash
PYTHONPATH=. python3 -m unittest tests.test_agent_approval_orchestration tests.test_agent_policy -v
```

Result: 35 tests, 35 pass.

Focused renderer:

```bash
node --test tests/browser-workspace-ui.test.js
```

Result: 14 tests, 14 pass.

Expanded approval/manifest regression:

```bash
PYTHONPATH=. python3 -m unittest tests.test_adapter_loader tests.test_agent_approvals tests.test_agent_store tests.test_agent_approval_screenshot tests.test_temu_manifest tests.test_tmall_ops_manifest tests.test_semir_cloud_drive_manifest tests.test_vipshop_ops_manifest -v
```

Result: 57 tests, 57 pass.

Full Python regression:

```bash
PYTHONPATH=. python3 -m unittest discover -s tests -p 'test*.py'
```

Result: 818 tests run, 817 pass, 1 skipped.

## Changes

- `core/agent/store.py`: added the prepared reject dual-row `BEGIN IMMEDIATE` decision CAS.
- `core/agent/service.py`: separated pending reject from broad terminalization; resolved and propagated claimed task risk; stabilized session-grant identity; preserved capability-claim compensation.
- `core/agent/policy.py`: accepts serializable model-shaped declared risk before normalizing through `Risk`.
- `core/models.py`: production manifest `TaskDefinition.risk` preservation and documented axis validation.
- `app/src/renderer/components/AgentApprovalCard.vue`: exact text `本会话允许当前目标同类操作`.
- `tests/test_agent_approval_orchestration.py`: transactional race, screenshot reuse, generation mismatch, irreversible policy, and claim-compensation regressions.
- `tests/test_agent_policy.py`: production manifest risk preservation and invalid-axis regressions.
- `tests/browser-workspace-ui.test.js`: exact product-copy regression.
- `.superpowers/sdd/task-4-report.md`: durable root-cause, RED/GREEN, security, scope, and verification handoff.

## Commit

Commit message: `fix(agent): serialize approval decisions and risk policy`

## Security Reasoning

- Reject is now a decision only while both durable states are undecided; it cannot become a post-authorization stop command.
- Cancel and interrupt remain the explicit post-dispatch stop mechanisms and their existing tests remain green.
- A screenshot refresh is treated as new evidence for the new approval ticket, not as a new exact browser target for session-grant identity.
- Binding/runtime/target generations and declared risk remain authorization inputs.
- Missing risk remains conservative; invalid manifest axes fail validation; irreversible tasks cannot create session grants.
- Public payloads expose risk and safe evidence metadata without private runtime or target identifiers.

## Concerns

- No blocking concern in Task 4 scope.
- The renderer test emits the pre-existing Node `MODULE_TYPELESS_PACKAGE_JSON` warning for `browserViewport.js`; all 14 assertions pass.
- The independent review later invalidated the second-catalog-lookup design; the review-fix section below supersedes that implementation detail.
- The two isolated runtime directories remain untracked and were not staged, deleted, or cleaned.

## Independent Review Fix: Execution Snapshot Binding and Reject Recovery

STATUS: PASS

### Review Findings Closed

1. **Catalog/risk TOCTOU:** `_catalog_revision()` previously ignored risk and execution fields, and `AgentService` performed an unbound second catalog scan for risk. An approval could therefore describe a lower-risk task than the inspected or prepared execution.
2. **Reject cleanup recovery:** a durable `cleanup_target='rejected'` was reused as the turn state after restart, even though `rejected` is not a legal terminal turn status.

### Review-Fix RED Evidence

The prior fixer added the fingerprint/risk-snapshot and reject-cleanup recovery regressions before the production changes. The controller retained and confirmed that the following tests failed for the intended reviewer findings:

- `test_catalog_revision_and_task_fingerprint_bind_execution_definition`
- `test_claimed_task_risk_uses_one_bound_catalog_snapshot`
- `test_risk_only_change_before_prepare_fails_closed_and_compensates_claim`
- `test_prepare_task_run_rejects_risk_only_fingerprint_change_before_side_effects`
- `test_reject_cleanup_failure_recovers_rejected_intent_to_interrupted_turn_idempotently` (actual turn status `rejected`, expected `interrupted`)

The exact original RED shell transcript was not retained, so this report does not invent command-level details that cannot be independently proved. One later single-test rerun used a misspelled test-class selector and errored before collection; the complete 91-test module run below is the authoritative GREEN evidence.

The independent review itself retained concrete baseline reproductions:

- risk-only catalog changes produced the same revision, and a lower-risk second snapshot could persist and consume `allow_session`;
- failed reject cleanup followed by restart finalized the turn as unsupported status `rejected`.

Takeover self-review found one additional execution field omitted from the draft fingerprint: adapter-level `tab_match_prefixes`, which production uses when task-level prefixes are absent.

```bash
PYTHONPATH=. python3 -m unittest tests.test_agent_c1_tools.AgentC1ToolTests.test_catalog_revision_and_task_fingerprint_bind_execution_definition -v
```

RED result: 1 test, 1 expected failure. Changing only adapter-level `tab_match_prefixes` left `task_execution_fingerprint()` unchanged (`d1ac9892...` on both sides).

### Implementation

- `core/agent/capabilities/scripts.py`
  - canonicalizes the task execution definition, including normalized risk, script/probe paths, effective entry URL, task and adapter target prefixes, auth, workspace/concurrency policy, params, and outputs;
  - includes those definitions in `_catalog_revision()` and persists per-task risk/fingerprint in the capability ref;
  - returns risk, task fingerprint, and catalog revision from the same snapshot validated and claimed by `validate_and_claim_run()`.
- `core/agent/service.py`
  - removes the unbound second catalog scan;
  - builds approval risk from the claimed snapshot and passes the expected task fingerprint into runtime preparation;
  - maps non-turn prepared terminal states such as `rejected` to legal turn terminal state `interrupted`, while preserving `prepared_intent_state='rejected'` and the cleanup reason in the checkpoint/event.
- `core/api_server.py`
  - keeps an empty expected fingerprint backward-compatible for existing non-Agent callers;
  - the Agent bridge passes the expected fingerprint into production `_prepare_task_run()`;
  - `_prepare_task_run()` compares the actual freshly scanned task before any run, target, approval, or binding side effect and fails closed on mismatch.
- Tests prove one catalog snapshot in `AgentService`, persisted risk/fingerprint, risk/execution revision changes, production risk-only mismatch before side effects, full compensation without approvals/intents/grants, legacy empty-fingerprint preparation, and idempotent reject cleanup recovery to `turn=interrupted` with intent/approval still `rejected`.

### Review-Fix GREEN Evidence

Focused approval/capability/runtime/policy regression:

```bash
PYTHONPATH=. python3 -m unittest -v tests.test_agent_approval_orchestration tests.test_agent_c1_tools tests.test_browser_run_binding tests.test_agent_policy
```

Result: 91 tests, 91 pass.

Approval/store/manifest compatibility regression:

```bash
PYTHONPATH=. python3 -m unittest -v tests.test_adapter_loader tests.test_agent_approvals tests.test_agent_store tests.test_agent_approval_screenshot tests.test_temu_manifest tests.test_tmall_ops_manifest tests.test_semir_cloud_drive_manifest tests.test_vipshop_ops_manifest
```

Result: 57 tests, 57 pass.

Expanded Agent API and production task-lifecycle regression:

```bash
PYTHONPATH=. python3 -m unittest -v tests.test_agent_api tests.test_api_task_lifecycle
```

Result: 59 tests, 59 pass.

Additional adapter-prefix RED after the minimal fingerprint correction:

```bash
PYTHONPATH=. python3 -m unittest tests.test_agent_c1_tools.AgentC1ToolTests.test_catalog_revision_and_task_fingerprint_bind_execution_definition -v
```

Result: 1 test, 1 pass.

```bash
git diff --check
```

Result: PASS.

Fresh verification total for this review-fix takeover: 207 passing test executions across the three non-overlapping suites above, plus the one focused post-fix rerun.

### Security and Compatibility Result

- Approval risk and session-grant policy are derived from the exact capability snapshot, not a later mutable catalog lookup.
- Any risk or execution-definition change before production preparation fails closed before approval persistence or runtime resource allocation; capability claims and reserved run refs are compensated.
- Existing direct/manual/scheduled preparation remains compatible because an empty expected fingerprint preserves legacy behavior.
- Restart recovery keeps the rejected business decision durable while using the legal `interrupted` turn terminal state; a second recovery performs no work.
- No blocking concern remains in the two independent-review findings. The isolated runtime directories remain untouched and excluded from staging.

Review-fix commit message: `fix(agent): bind approvals to task execution snapshot`.

## Takeover Fix: Runtime Readiness Order-Dependent Failure

STATUS: PASS

### Root Cause

The remaining expanded-suite failure was order-dependent, not a production readiness regression. The single test

```bash
PYTHONPATH=. python3 -m unittest tests.test_api_task_lifecycle.ApiTaskLifecycleTests.test_runtime_install_readiness_and_drain_gate_mutations -v
```

passed by itself. The required expanded order failed with `response.json()["ready"] is False` because the immediately preceding `test_run_task_scans_installed_adapters_before_initial_lookup` patched `_run_task_background` with `fake_background_run(*args)`. The snapshot fix added the production dispatch keyword `execution_snapshot=...`; the test double rejected that keyword with `TypeError` before releasing the runtime install operation token. That leaked token made the next readiness probe report a busy runtime.

### RED Evidence

```bash
PYTHONPATH=. python3 -m unittest -v tests.test_agent_api tests.test_api_task_lifecycle tests.test_js_runner
```

RED result before this patch: 83 tests, 82 pass, 1 failure. The failure was `test_runtime_install_readiness_and_drain_gate_mutations`; the preceding output showed an unhandled `TypeError: fake_background_run() got an unexpected keyword argument 'execution_snapshot'`.

### Implementation

- `tests/test_api_task_lifecycle.py`: widened the patched background coroutine to accept unused keyword arguments and added an assertion that its runtime install guard token is released before the test exits.
- No production code was changed for this order-dependent leak. The production `_run_task_background` already accepts `execution_snapshot` and releases controls/tokens in its `finally` path.

### GREEN Evidence

Targeted order regression:

```bash
PYTHONPATH=. python3 -m unittest -v tests.test_api_task_lifecycle.ApiTaskLifecycleTests.test_run_task_scans_installed_adapters_before_initial_lookup tests.test_api_task_lifecycle.ApiTaskLifecycleTests.test_runtime_install_readiness_and_drain_gate_mutations
```

Result: 2 tests, 2 pass.

Expanded Agent API / task lifecycle / JS runner regression:

```bash
PYTHONPATH=. python3 -m unittest -v tests.test_agent_api tests.test_api_task_lifecycle tests.test_js_runner
```

Result: 83 tests, 83 pass.

Focused approval/capability/runtime/policy regression:

```bash
PYTHONPATH=. python3 -m unittest -v tests.test_agent_approval_orchestration tests.test_agent_c1_tools tests.test_browser_run_binding tests.test_agent_policy
```

Result: 94 tests, 94 pass.

Approval/store/manifest compatibility regression:

```bash
PYTHONPATH=. python3 -m unittest -v tests.test_adapter_loader tests.test_agent_approvals tests.test_agent_store tests.test_agent_approval_screenshot tests.test_temu_manifest tests.test_tmall_ops_manifest tests.test_semir_cloud_drive_manifest tests.test_vipshop_ops_manifest
```

Result: 57 tests, 57 pass.

```bash
git diff --check
```

Result: PASS.

### Final Self-Review

- Snapshot mismatch after prepare fails closed before background execution and compensates prepared resources.
- Binding, run, target, concurrency lease, and runtime operation cleanup paths remain covered by the focused browser binding suite.
- Background execution receives the frozen execution snapshot and runs frozen task/auth bytes through `JSRunner.run_script_file(..., script_source=...)`.
- Approval, prepared intent, stable grant hash, and grant matching all carry `task_execution_fingerprint`; a same-target script-byte change requires a fresh approval.
- Empty expected fingerprints keep legacy/manual/scheduled preparation compatible.
