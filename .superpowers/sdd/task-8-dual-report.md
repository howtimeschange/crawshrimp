# Task 8 Dual Report

## Scope

Provider IPv6 proxy reconstruction, compat-driven Worker payload adaptation, and disabled selected-provider fail-closed behavior.

## RED

- `PYTHONPATH=. python3 -m unittest tests.test_agent_providers -v && cd app && node --test agent-worker/test/runtimeAdapter.test.mjs`
  - Failed as expected before implementation.
  - Python failure 1: `test_proxy_route_brackets_loopback_ipv6_and_preserves_ipv4` errored because IPv6 proxy reconstruction produced `http://::1:29758`, which could not normalize as a URL origin.
  - Python failure 2: `test_runtime_provider_for_worker_rejects_disabled_selected_provider_without_fallback` failed because disabled selected providers still reached worker runtime materialization.
- `cd app && node --test agent-worker/test/runtimeAdapter.test.mjs`
  - Failed as expected before implementation.
  - Worker failure: custom/1XM compat object input did not flatten because `adaptProviderPayload` was keyed to the string provider id `1xm`.

## GREEN

- `PYTHONPATH=. python3 -m unittest tests.test_agent_providers -v && cd app && node --test agent-worker/test/runtimeAdapter.test.mjs`
  - Passed: 23 Python provider tests and 13 Worker runtime adapter tests.
- `PYTHONPATH=. python3 -m unittest tests.test_agent_providers tests.test_agent_api -v`
  - Passed: 45 Python provider/bootstrap/API tests.
- `cd app && npm test`
  - Passed: 405 app and Worker tests.

## Files

- `core/agent/provider_network.py`
  - Added centralized host formatting for reconstructed proxy URLs/origins.
- `core/agent/providers.py`
  - Added enabled-state fail-closed checks before credential storage, model refresh, and worker runtime materialization.
- `app/agent-worker/src/runtimeAdapter.mjs`
  - Changed payload adaptation to use provider/model `compat.tool_choice_style`.
- `app/agent-worker/src/index.mjs`
  - Passed the selected model object into payload adaptation so compat is available.
- `tests/test_agent_providers.py`
  - Added IPv6 loopback proxy, non-loopback IPv6 proxy, proxy credential rejection, IPv4 preservation, and disabled selected-provider tests.
- `app/agent-worker/test/runtimeAdapter.test.mjs`
  - Added 1XM data-driven, custom `flat_name`, and custom `openai_nested` compatibility tests.

## Network And Security Reasoning

- IPv6 brackets are applied only while reconstructing URL strings for proxy origin/public route fields. Parsed hosts and resolver outputs remain unbracketed for validation.
- Proxy routing still accepts only credential-free HTTP proxy URLs whose resolved addresses are loopback. Userinfo in proxy URLs is rejected before route creation.
- Non-loopback IPv6 proxy targets reject through the same address validation as IPv4.
- Internet provider direct routing remains fail-closed for private/reserved/Fake-IP style addresses and cross-origin redirects through existing validation paths.
- Disabled selected providers now fail before credential read or network route resolution. Missing provider and disabled provider remain distinct: missing raises `UnknownProviderError`; disabled raises `ProviderDisabledError`.
- Compatibility behavior is data-driven by `compat.tool_choice_style === 'flat_name'`; there is no hardcoded provider-id branch.
- Tests use synthetic `sk-...` markers only and no real secrets. Public DTO and app tests continue to verify credential and private-route redaction.

## Self-Review Notes

- Bracket/double bracket: `_url_host` preserves already bracketed values and brackets only hosts containing `:`.
- IPv6 zone ids: Python URL parsing preserves encoded zone ids in `hostname`; `ipaddress` still identifies loopback scoped literals and rejects non-loopback scoped literals.
- Proxy auth/userinfo: proxy credentials are rejected in `_validate_loopback_proxy`; redacted proxy URL construction does not include userinfo.
- Compat defaults: absent compat does not flatten. Seeded 1XM compat remains `flat_name`; custom providers decide through their own compat.
- Runtime directories: pre-existing `.crawshrimp-dev-agent-browser` and `.electron-user-data-agent-browser` untracked runtime trees were not edited or staged.

## Commit

- This report is included in the final commit with message `fix(agent): harden provider compatibility edges`.
- The final hash is intentionally not embedded here because a commit cannot contain its own stable hash; use `git rev-parse HEAD` for the exact hash.

## Concerns

- No known functional blockers. The app suite emits existing Node `MODULE_TYPELESS_PACKAGE_JSON` warnings for several test files; they are unrelated to this change and all tests passed.

## Review Remediation

### Review Findings Fixed

- Critical: disabled selected-provider bootstrap could consume the worker token, transition a queued turn to `running`, and then fail while materializing provider runtime config.
- Important: disabled provider errors were plain `ValueError`, so real API paths for worker bootstrap, credential save, refresh, and test could surface uncontrolled 500s.

### RED

- `PYTHONPATH=. python3 -m unittest tests.test_agent_api -v`
  - Failed as expected before implementation.
  - `test_disabled_selected_provider_bootstrap_does_not_enter_running_or_touch_runtime_material` failed because the disabled-provider bootstrap left the turn in `running`.
  - `test_disabled_selected_provider_bootstrap_api_returns_controlled_conflict` errored because the API bubbled `ValueError: provider custom_disabled_api is disabled`.
  - `test_disabled_provider_api_paths_return_controlled_conflict_without_credentials_or_network` errored because credential save bubbled `ValueError: provider custom_disabled_paths is disabled`.

### GREEN

- `PYTHONPATH=. python3 -m unittest tests.test_agent_providers tests.test_agent_api -v && cd app && node --test agent-worker/test/runtimeAdapter.test.mjs`
  - Passed: 48 Python provider/API tests and 13 Worker runtime adapter tests.
- `cd app && npm test`
  - Passed: 405 app and Worker tests.

### Files Added Or Updated

- `core/agent/providers.py`
  - Added `ProviderDisabledError` and changed disabled-provider rejection to use it.
- `core/agent/service.py`
  - Materializes selected provider runtime config before queued-to-running transition.
- `core/api_server.py`
  - Maps only `ProviderDisabledError` to deterministic `409` responses on worker bootstrap, credential save/copy, refresh, and test provider paths.
- `tests/test_agent_api.py`
  - Added disabled selected-provider bootstrap state/token/materialization regression.
  - Added API 409 regressions for worker bootstrap, credential save, refresh, and test.
- `tests/test_agent_providers.py`
  - Updated disabled-provider unit assertion to expect the domain error.

### State And Security Notes

- Disabled bootstrap still consumes the attempted worker bootstrap token consistently; retrying the same token remains rejected as already consumed.
- The selected turn remains `queued` when provider materialization fails before runtime startup, so no worker-less turn is stranded in `running`.
- Disabled bootstrap and provider API tests patch network resolution and credential reads/storage so failures prove no fallback, credential read/write, or provider network resolution occurs.
- API mapping is precise to `ProviderDisabledError`; unrelated `ValueError` paths keep their existing mappings.

## Copy Image Key Disabled-Target Remediation

### Review Finding Fixed

- Important: disabled `copy_image_key_to_credential` validated/traversed source config before checking whether the target provider was enabled.

### RED

- `PYTHONPATH=. python3 -m unittest tests.test_agent_providers tests.test_agent_api -v`
  - Failed as expected before implementation.
  - `test_copy_image_key_to_disabled_provider_rejects_before_source_config_read` failed because `_load_config_for_copy` was called before disabled target rejection.
  - `test_disabled_provider_api_paths_return_controlled_conflict_without_credentials_or_network` failed on `/copy-image-key` for the same source-config read.

### GREEN

- `PYTHONPATH=. python3 -m unittest tests.test_agent_providers tests.test_agent_api -v && cd app && node --test agent-worker/test/runtimeAdapter.test.mjs`
  - Passed: 49 Python provider/API tests and 13 Worker runtime adapter tests.

### Files Added Or Updated

- `core/agent/providers.py`
  - `copy_image_key_to_credential` now looks up the target provider and runs `_ensure_provider_enabled` before source-key validation or config traversal.
- `tests/test_agent_providers.py`
  - Added service regression proving disabled target copy rejects before source config read, credential store, or network resolution.
- `tests/test_agent_api.py`
  - Extended disabled provider API-path regression to include `/copy-image-key`.
