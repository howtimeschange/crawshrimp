# Task 11 Report: Goal-Linked Multi-Capability Composition

## Summary

Implemented explicit goal lineage, durable plan step transition events, reduced plan replay, and blocked-continuation hydration for the general agent composition path.

The completed path is:

1. `scripts.run` completes and publishes registered `outref-*` result files.
2. Gateway persists `plan_step_updated` transitions and reduces them without regressing completed side effects.
3. Continuation turns only inherit parent state when `parent_goal_id` is explicitly supplied and same-session validated.
4. Worker hydrates completed `scripts.run` state from Gateway continuation state and analyzes the existing output through `data.list_outputs` plus `data.preview_table` / `data.summarize_output`.
5. `ops_review` includes plan-step evidence and output refs from the reduced plan.

## RED

Command:

```bash
PYTHONPATH=. venv/bin/python -m unittest tests.test_agent_composition -v
```

Expected failures observed:

- `AgentService.create_turn()` did not accept `parent_goal_id`.
- `AgentService` had no `record_plan_step_update`.
- No plan-step reducer existed.

Command:

```bash
node --test app/agent-worker/src/orchestrationState.test.mjs app/agent-worker/src/runtimeAdapter.test.mjs
```

Expected failures observed:

- Hydrated completed script state did not mark `didRun`.
- Malformed continuation state did not fail closed.
- `继续` with continuation state reached the provider without data evidence and did not prevent rerun paths.

## GREEN

Command:

```bash
PYTHONPATH=. venv/bin/python -m unittest tests.test_agent_composition tests.test_agent_goal_plan_review tests.test_agent_public_trace_projection tests.test_agent_api -v
```

Result: 56 tests passed.

Command:

```bash
node --test app/agent-worker/src/orchestrationState.test.mjs app/agent-worker/src/runtimeAdapter.test.mjs
```

Result: 35 tests passed.

Command:

```bash
git diff --check
```

Result: passed.

## Self-Review

- Parent goal lineage is explicit only: no text-similarity or latest-review inference was added.
- Parent validation is same-session and resolves the generated `goal:<turn_id>` identity before hydration.
- Worker receives only reduced continuation metadata, completed step ids, and opaque `outref-*` values. It does not receive private paths, runtime internals, or credentials.
- Raw paths remain rejected by existing data output-ref resolution; continuation output refs are filtered to `outref-*`.
- Completed `scripts.run` state is non-regressing in both Gateway reducer and Worker reducer.
- Blocked resume from a completed script uses existing output refs for data evidence and does not call `scripts_search`, `scripts_inspect`, or `scripts_run`.
- `plan_step_updated` is Gateway-owned and denied through the worker event append path.
- `ops_review` now includes `plan_step_updated` and `analysis_source` evidence refs plus reduced-plan output refs.

## Scope Note

The brief file list did not mention `core/agent/schedule_tools.py`, but the required GREEN bundle exposed a compatibility gap: `heartbeat_check` returned `heartbeat.classification` but the existing API test expects `heartbeat.health`. I added a one-line nested `health` alias only.

No service, Electron, browser, L2, push, merge, or PR steps were run.

## Commit

Planned commit message: `feat(agent): compose goal linked capabilities`.

## Review Gap Follow-Up

An Important review finding identified that blocked-resume continuation still exposed `scripts_search`, `scripts_inspect`, and `scripts_run` to the provider after hydrating a completed `scripts.run`.

Fix:

- Provider-visible tools are filtered when continuation state has a completed script run.
- Provider-emitted `scripts_*` lifecycle calls are rejected before Gateway dispatch.
- The existing data evidence path remains available through `data.list_outputs` plus `data.preview_table` / `data.summarize_output`.
- Rerun is not implicit in `继续`; rerun requires a separate new-run path with Gateway validation.

RED command:

```bash
node --test app/agent-worker/src/runtimeAdapter.test.mjs
```

Expected failures observed:

- Blocked resume still offered `scripts_search`, `scripts_inspect`, and `scripts_run` to the provider.
- A provider-emitted `scripts_run` dispatched to Gateway under blocked resume.

GREEN commands:

```bash
node --test app/agent-worker/src/orchestrationState.test.mjs app/agent-worker/src/runtimeAdapter.test.mjs
PYTHONPATH=. venv/bin/python -m unittest tests.test_agent_composition tests.test_agent_goal_plan_review tests.test_agent_public_trace_projection tests.test_agent_api -v
```

Results:

- Node continuation/runtime matrix: 37 tests passed.
- Python Task 11 matrix: 56 tests passed.

Follow-up commit message: `fix(agent): block script reruns on resumed outputs`.
