# Final Review Remediation Report

Date: 2026-07-18
Worktree: `/Users/xingyicheng/Documents/crawshrimp/.worktrees/agent-browser-workspace`
Base HEAD before remediation: `d1073c1efcaaca4f39e7da0f53a7175e68435a86`

## Scope

This pass remediated the final review items for:

- provider credential bootstrap safety
- Gateway-owned worker provider proxying
- schedule event DTO/replay coverage
- generated verification JSON cleanup

It intentionally did not run L2/browser/Electron/live account/schedule/shell-workspace validation.

## Changes

- Worker bootstrap no longer hands raw selected provider API keys to the Node worker for production providers.
- Gateway now emits a scoped provider credential reference plus a per-turn proxy base URL.
- Worker provider config uses the worker token against the Gateway proxy and rejects proxy credentials containing `apiKey`.
- Gateway validates worker token, turn, expiry, active turn, and selected provider binding before proxying provider requests.
- Provider egress injects the stored provider credential server-side and streams the provider response back to the worker.
- Secret redaction now resolves selected provider credentials server-side instead of depending on bootstrap secret handoff.
- Schedule preview/summary/review DTOs are sanitized and replayed through the schedule timeline card path.
- Generated full-catalog verification JSON files were removed from tracked docs; the catalog matrix test now writes to `/tmp/crawshrimp-agent-verification` by default.

## Validation

Passed:

- `PYTHONPATH=. venv/bin/python -m unittest tests.test_agent_api.AgentWorkerApiTests.test_bootstrap_includes_only_selected_provider_runtime_config_and_proxy_credential_ref tests.test_agent_api.AgentWorkerApiTests.test_worker_provider_proxy_validates_token_turn_expiry_and_streams_without_secret_handoff -v`
- `node --test app/agent-worker/test/runtimeAdapter.test.mjs app/src/agentEventDto.test.js app/src/renderer/utils/agentWorkbenchState.test.js`
- `PYTHONPATH=. venv/bin/python -m unittest tests.test_agent_providers tests.test_agent_provider_network tests.test_agent_credentials tests.test_agent_api -v`
- `node --test app/agent-worker/src/providerFetch.test.mjs app/agent-worker/test/runtimeAdapter.test.mjs app/src/agentEventDto.test.js app/src/renderer/utils/agentWorkbenchState.test.js app/src/agentStartTurn.test.js app/src/agentWorkerSupervisor.test.js`
- `cd app && npm test`
- `cd app && node scripts/build-agent-worker.mjs && node dist/agent-worker/index.cjs --self-test && node scripts/agent-build-gates.js`
- `PYTHONPATH=. venv/bin/python -m unittest discover -s tests -p 'test_*.py' -v` (`1291` tests, `1` skipped)
- `git diff --check`

Known residual:

- `node --test --test-reporter=tap tests/*.test.js` failed with `957` pass and `16` failures.
- Isolated rerun showed unrelated failures in:
  - `tests/agent-browser-security.test.js`: stale renderer bundle still contains `current_tab_id`.
  - `tests/ai-image-workbench-navigation.test.js`: AI image history-order source-string expectation.

## Not Run

- L2/browser/Electron/live account/schedule/shell-workspace flows.
- Package signing/codesign flows.

## Worktree Hygiene

- Protected untracked handoff docs were preserved and left untracked:
  - `docs/superpowers/plans/2026-07-17-crawshrimp-general-agent-authoritative-lifecycle.md`
  - `docs/superpowers/verification/2026-07-17-crawshrimp-general-agent-spec-gap-handoff.md`
- Process ownership check found no other active process operating inside this worktree.

## Follow-Up Security Remediation

Date: 2026-07-18

Final proxy review found two additional issues and both were remediated:

- Upstream streaming provider responses are now filtered through a bounded cross-chunk redactor before bytes are returned to the worker. The regression sends `sk-local-provider-secret` split across two chunks and verifies the raw key is absent while `[REDACTED_PROVIDER_SECRET]` remains in the stream.
- Credentialed proxy egress is now constrained to the configured provider base URL path. For a provider configured at `/v1`, `/v1/chat/completions` remains valid while `/v1/../admin` and `/models` are rejected before upstream egress or credential injection.

Validation:

- RED: `PYTHONPATH=. venv/bin/python -m unittest tests.test_agent_api.AgentWorkerApiTests.test_worker_provider_proxy_validates_token_turn_expiry_and_streams_without_secret_handoff -v` failed because the split streamed secret was visible in the worker response.
- GREEN: the same proxy regression passed after the fix.
- Focused provider/API suite passed: `PYTHONPATH=. venv/bin/python -m unittest tests.test_agent_providers tests.test_agent_provider_network tests.test_agent_credentials tests.test_agent_api -v` (`92` tests).

Not run:

- L2/browser/Electron/live account/schedule/shell-workspace flows.
