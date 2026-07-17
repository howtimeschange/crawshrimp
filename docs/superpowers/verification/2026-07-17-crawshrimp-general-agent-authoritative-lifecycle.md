# Crawshrimp General Agent Authoritative Lifecycle Verification

Branch: `codex/agent-browser-workspace`
Baseline: `a0884de316c0f79431603810fd200523cf06fa79`

## Verified

- Goal/Plan/Skill lifecycle events are idempotent and available in worker bootstrap.
- Toolchain terminal status is projected from `agent_tool_calls`.
- Completed onboarding goals require Gateway evidence.
- Completed/cancelled/interrupted/failed turns produce one OpsReview and evidence chain.
- Python and JavaScript public DTOs use dedicated allowlists and redact nested secrets/paths.

## Commands and Results

- Focused backend: `PASS` — 70 tests.
- Existing baseline: `PASS` — 15 tests.
- Broader backend: `PASS` — 156 tests.
- Worker/renderer: `PASS` — 92 tests; only existing `MODULE_TYPELESS_PACKAGE_JSON` warnings were emitted.
- Syntax/diff guards: `PASS` — Python `py_compile`, Node `--check`, and `git diff --check` exited 0.

## Not Verified

- CapabilityGraph is not implemented in this batch.
- The onboarding explore BrowserBinding acquisition path is not implemented.
- The full one_off/solidify FakeRuntimeBridge pipeline is not run.
- Goal/Plan/Skill/Trace/OpsReview renderer cards are not implemented.
- Memory feedback, rollback/hooks/sandbox, schedule/heartbeat product flow, P4 composition, and live L2 are not run.

## Next Gate

Implement Gateway CapabilityGraph and the explicit turn-owned explore BrowserBinding path before the full onboarding pipeline.
