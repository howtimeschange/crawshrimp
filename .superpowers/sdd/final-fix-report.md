# Final Fix Report: Agent Browser Workspace

Date: 2026-07-13
Baseline: 60227147

## Scope

Fixed only the two Important findings from `.superpowers/sdd/final-branch-review.md`.

## Important 1: Gateway to Worker Provider Bootstrap

RED:

- `PYTHONPATH=. python3 -m unittest tests.test_agent_providers.AgentProviderTests.test_custom_provider_update_overlays_submitted_runtime_fields_and_keeps_omitted_fields tests.test_agent_api.AgentWorkerApiTests.test_bootstrap_includes_only_selected_provider_runtime_config_and_plaintext_credential tests.test_agent_api.AgentWorkerApiTests.test_bootstrap_provider_switch_does_not_cross_credentials_and_origin_mismatch_fails_closed -v`
- Result before fix: failed as expected. Custom provider update kept `https://old.example.test/v1`; Worker bootstrap for custom provider raised `KeyError: 'baseUrl'`. The first 1XM bootstrap check initially hit live DNS/private-address protection, so the test fixture was tightened to use the deterministic provider resolver before the implementation change.

GREEN:

- `AgentService.worker_bootstrap()` now asks `ProviderService.runtime_provider_for_worker()` for the selected provider's runtime-only config.
- Bootstrap provider payload now includes only the selected turn provider/model fields needed by the Worker: id, type, display name, model, `baseUrl`, protocol, network profile, compat, model metadata, and credentialRef.
- Bootstrap credentials now contain exactly one selected in-memory credential with plaintext `apiKey`, decrypted from `AgentCredentialStore` at bootstrap time and bound to the provider id plus the provider config's exact normalized origin.
- Missing credentials and origin mismatches fail closed before Worker configuration.
- Public provider APIs still use `list_public()` and only return masked credential status; tests assert the runtime key is absent from public JSON and SQLite plaintext bytes.
- Worker provider registry accepts both `baseUrl` and `base_url`, while the Gateway emits `baseUrl`.

## Important 2: Custom Provider Update Merge

RED:

- New regression test proved updating an existing custom provider kept the old `base_url`, `network_profile`, `compat`, and `models`.

GREEN:

- `_merge_provider_config()` now uses stored config as the base and overlays submitted fields.
- Provider id remains immutable from the stored config.
- The merged config is still fully validated before persistence and runtime use.
- Regression coverage verifies saved/public/runtime reads use the new endpoint and Authorization, while partial update preserves omitted fields such as display name and API protocol.

## Verification

- `PYTHONPATH=. python3 -m unittest tests.test_agent_providers tests.test_agent_credentials tests.test_agent_api -v`
  - PASS: 39 tests, OK.
- `cd app && node --test agent-worker/test/runtimeAdapter.test.mjs src/agentWorkerSupervisor.test.js`
  - PASS: 25 tests, 0 failures.
- Related contract tests:
  - Python: bootstrap includes selected provider runtime config and plaintext credential; provider switch does not cross credentials; missing/mismatched credential fails closed.
  - Node: `configureProviders` consumes the Gateway bootstrap runtime config and selected credential only.
- `cd app && node scripts/build-agent-worker.mjs && node dist/agent-worker/index.cjs --self-test && node scripts/agent-build-gates.js`
  - PASS: built `dist/agent-worker/index.cjs` at 157305 bytes; self-test emitted `agent-worker.v1`; gates passed `pi-dependencies`, `license-notices`, `secret-scan`, `forbidden-tool-scan`, `asar-config`, `packaged-asar-artifacts`, `size-budgets`, and `cjs-self-test`.

## Concerns

None for the two fixed Important findings. The three Minor findings from the review remain intentionally out of scope.
