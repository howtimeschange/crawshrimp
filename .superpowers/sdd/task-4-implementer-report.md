## Task 4 Implementer Report

Status: completed.

RED:
- `node --test app/agent-worker/src/providerFetch.test.mjs app/src/agentWorkerSupervisor.test.js` failed because `providerFetch.mjs` was absent and supervisor settle forwarded `sk-short`, `short-secret`, `bearer-secret`, and `known-selected-secret`.
- `PYTHONPATH=. python3 -m unittest tests.test_agent_api -v` failed because gateway settle stored the same checkpoint secrets in the API response and SQLite.

GREEN:
- Added `installProviderFetch(route)` and installed it before `configureProviders()` for non-test worker providers.
- Verified real Pi/OpenAI seam with an integration test that runs `configureProviders()` then `models.streamSimple()`; the fake HTTP server receives `/v1/chat/completions`, and the wrapper records `redirect: manual`.
- Direct mode enforces bootstrap `target_origin`; proxy mode uses validated loopback `ProxyAgent`; redirects are manual and cross-origin redirects throw before follow.
- Added route/credential/baseUrl origin checks in `configureProviders()`.
- Added shared JS `redactSecret()` for worker public errors and supervisor settle; added Python checkpoint redaction before gateway/SQLite persistence.
- Declared exact production dependency `undici: 7.28.0`.

Verification:
- `node --test app/agent-worker/src/providerFetch.test.mjs app/src/agentWorkerSupervisor.test.js`
- `PYTHONPATH=. python3 -m unittest tests.test_agent_api -v`
- `cd app && node scripts/build-agent-worker.mjs && node dist/agent-worker/index.cjs --self-test`
- `git diff --check`

Concerns:
- None blocking. Untracked runtime directories `.crawshrimp-dev-agent-browser/` and `.electron-user-data-agent-browser/` were left untouched.

## Review Fix

Status: completed.

RED:
- Added tests proving direct mode without private validated addresses fails closed.
- Added a real fetch test where `api.example.test` system DNS is spied to fail, but provider fetch still reaches a local server through the pinned bootstrap address and preserves the original Host.
- Added tests proving broad loopback global fetch bypass is removed while a `GatewayClient` constructed before provider patch still uses its captured trusted fetch.
- Added bootstrap assertion that direct worker route includes private `addresses` and public provider output does not expose them.

GREEN:
- Added `ProviderNetworkRoute.to_worker_dict()` and switched worker bootstrap runtime route to include direct validated addresses only for the private worker bootstrap path.
- Direct provider fetch now uses an undici `Agent` with a custom `lookup` pinned to bootstrap addresses. The request URL/hostname remain unchanged so Host and TLS identity stay provider-origin based.
- Removed generic loopback bypass from the global provider wrapper. Gateway traffic is preserved by `GatewayClient` holding its constructor-time fetch reference.

Verification:
- `node --test app/agent-worker/src/providerFetch.test.mjs app/src/agentWorkerSupervisor.test.js`
- `PYTHONPATH=. python3 -m unittest tests.test_agent_api -v`
- `cd app && node scripts/build-agent-worker.mjs && node dist/agent-worker/index.cjs --self-test`
- `git diff --check`
