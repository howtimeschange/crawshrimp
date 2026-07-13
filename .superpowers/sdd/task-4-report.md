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
- `ScriptCapabilities.validate_and_claim_run` currently returns adapter/task identity but not the task object, so service performs a second synchronous exact catalog lookup for risk. Any lookup failure is compensated and releases the capability claim; changing that interface was outside the brief.
- The two isolated runtime directories remain untracked and were not staged, deleted, or cleaned.
