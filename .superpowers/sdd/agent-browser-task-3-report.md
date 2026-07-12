# Task 3 Report: Provider Catalog, Network Policy, and Encrypted Credentials

## Implementation

- Added `core/agent/providers.py` with `ProviderService`, seeded 1XM catalog, provider upsert/listing, refresh/test hooks, exact-origin redirect checks, and internet/local network profile validation.
- Added `core/agent/credential_store.py` with AES-GCM credential encryption, random nonce, exact normalized-origin associated data, masked public status, worker-only credential reads, and POSIX `0600` master-key creation at `CRAWSHRIMP_DATA/agent-master.key`.
- Extended `core/agent/store.py` with `agent_provider_configs` and `agent_credentials` tables plus focused CRUD helpers. Existing session/turn/event APIs and lazy API initialization remain unchanged.
- Extended `AgentService` and `core/api_server.py` with:
  - `GET /agent/providers`
  - `POST /agent/providers/{provider_id}/credentials`
  - `POST /agent/providers/{provider_id}/refresh-models`
  - `POST /agent/providers/{provider_id}/test`
- Added non-secret `agent` defaults in `core/config.py`: default provider `1xm`, default model `gpt-5.6-terra`, base URL `https://api.1xm.ai/v1`, `tool_choice_style=flat_name`, and the seven verified 1XM model IDs.
- Added `cryptography>=42.0` to `core/requirements.txt` and `cryptography` to `app/scripts/after-pack.js` backend import verification.

## RED Evidence

- `PYTHONPATH=. python3 -m unittest tests.test_agent_providers tests.test_agent_credentials -v`
  - Failed before implementation with `ModuleNotFoundError: No module named 'core.agent.providers'` and `No module named 'core.agent.credential_store'`.
- `PYTHONPATH=. python3 -m unittest tests.test_agent_providers.AgentProviderTests.test_default_config_contains_agent_provider_metadata_without_credentials -v`
  - Failed before config default implementation with `KeyError: 'agent'`.
- `PYTHONPATH=. python3 -m unittest tests.test_agent_providers.AgentProviderTests.test_upserted_custom_provider_is_listed_without_credentials -v`
  - Failed before catalog listing fix with `KeyError: 'custom_local'`.

## GREEN Evidence

- `PYTHONPATH=. python3 -m unittest tests.test_agent_providers tests.test_agent_credentials tests.test_ai_settings_config -v`
  - PASS: 20 tests.
- `PYTHONPATH=. python3 -m unittest tests.test_agent_store -v`
  - PASS: 7 tests; covers lazy API import/no DB creation and missing-turn `404`.
- `PYTHONPATH=. python3 -m unittest discover tests -p 'test_*.py' -v`
  - PASS: 559 tests, 1 skipped.
- `npm test` from `app/`
  - PASS: 234 tests.
- Dependency/package checks:
  - `python3 -m pip install --break-system-packages 'cryptography>=42.0'` installed local test dependency.
  - `PYTHONPATH=. python3 - <<'PY' ... AESGCM ... PY` printed `AESGCM`.
  - `node -e "const hook=require('./app/scripts/after-pack.js'); ... cryptography ..."` printed `true`.

## Security Cases Covered

- Public provider responses expose only `{"configured": true|false, "mask": ...}` and never plaintext keys.
- Agent provider credentials do not silently fallback to existing `ai.1xm.*` image keys.
- AES-GCM encrypts API keys at rest; ciphertext does not contain `sk-unit-secret`.
- Credential decryption uses exact normalized origin as associated data.
- Worker credential reads reject origin mismatch.
- Cross-origin redirects are rejected and are not followed.
- Same-origin redirects can be followed with bounded redirect count.
- Internet profile requires HTTPS and rejects private, loopback, link-local, multicast, unspecified, reserved, and metadata-style resolved destinations.
- Local profile is explicit and loopback-only for P0.
- URL normalization rejects userinfo and handles IPv4, IPv6, and default ports.
- Master key is random 32 bytes and persisted as POSIX `0600` where supported.

## Files

- Created:
  - `core/agent/credential_store.py`
  - `core/agent/providers.py`
  - `tests/test_agent_credentials.py`
  - `tests/test_agent_providers.py`
- Modified:
  - `core/agent/store.py`
  - `core/agent/service.py`
  - `core/config.py`
  - `core/api_server.py`
  - `core/requirements.txt`
  - `app/scripts/after-pack.js`

## Self-Review

- No live 1XM calls were made; refresh/test behavior is covered through injected transports.
- No real API keys were used or exposed; tests only use the fake `sk-unit-secret`.
- No official OpenAI/Anthropic providers or `builtinModels()` were added.
- `AgentService` still constructs provider support behind the existing lazy `_get_agent_service()` path, preserving no-DB-on-import behavior.
- The default agent config intentionally stores only public provider/model metadata; encrypted credentials live separately.

## Concerns

- `refresh_models()` has a real urllib transport for future use, but current tests intentionally avoid live network. Worker integration and production HTTP client policy hardening belong to later Worker/runtime tasks.
- Local custom provider upsert/listing is implemented, but no UI is wired in this task.

## Commit

- Containing commit: `feat: add secure agent provider configuration` (see `git log -1 --oneline` for the final hash).

# Stage-1 Security Fixes

## Findings Fixed

- Critical: production provider HTTP transport no longer auto-follows redirects before the exact-origin gate. `_default_transport()` now uses a no-redirect urllib opener so every 30x returns to `_authorized_request()` for bounded same-origin validation.
- Important: provider base URL validation is now enforced on upsert, credential save, refresh/test use, and redirect destinations. Invalid configs are rejected before persistence or transport use.
- Important: 1XM refresh preserves the P0 selectable catalog as exactly the seven verified IDs in documented order. Remote `/models` responses can update availability metadata for the allowlist only; arbitrary unverified IDs are not exposed for 1XM. Custom compatible providers can still refresh arbitrary returned IDs.

## RED Evidence

- `PYTHONPATH=. python3 -m unittest tests.test_agent_providers -v`
  - Failed on the new production redirect regression: `ProviderNetworkError not raised`; the local cross-origin redirect was followed by urllib before manual origin validation.
  - Failed on invalid provider upsert: `ProviderNetworkError not raised`; invalid local non-loopback config persisted.
  - Failed on persisted invalid provider refresh: test transport was called, proving validation did not run before use.
  - Failed on 1XM allowlist preservation: returned `['gpt-5.6-terra', 'manual-extra']` instead of the seven verified IDs.

## GREEN Evidence

- `PYTHONPATH=. python3 -m unittest tests.test_agent_providers -v`
  - PASS: 14 tests.
- `PYTHONPATH=. python3 -m unittest tests.test_agent_providers tests.test_agent_credentials tests.test_ai_settings_config -v`
  - PASS: 23 tests.
- `PYTHONPATH=. python3 -m unittest tests.test_agent_store -v`
  - PASS: 7 tests.
- `PYTHONPATH=. python3 -m unittest discover tests -p 'test_*.py' -v`
  - PASS: 562 tests, 1 skipped.
- `npm test`
  - Not rerun in this fix pass because no `app/`, after-pack, package, or frontend files are touched by the Stage-1 fix diff. The prior Task 3 package run remained `234 OK`.

## Security Results

- Local loopback HTTP regression proves production `_default_transport()` does not follow a cross-origin 307 and the redirected endpoint receives no follow-up request or Authorization header.
- Invalid local provider config (`http://192.168.1.20:11434/v1`, `network_profile=local`) is rejected and not persisted.
- Already-persisted invalid provider config is revalidated before refresh, and transport is not called.
- Same-origin redirect remains allowed within explicit redirect bounds and carries Authorization only after exact-origin and network-profile validation.
- Tests use deterministic resolver injection for provider unit/API paths; production keeps real `socket.getaddrinfo` resolution.
- No live 1XM calls and no real API keys were used.

## Remaining Concerns

- The Minor existing master-key length/mode revalidation issue from the Stage-1 review remains intentionally out of scope for this fix pass, per instructions.
- 1XM DNS in this local environment resolves to a reserved address, so tests inject deterministic safe resolver data; production still uses real resolution and will fail closed on unsafe resolution.
