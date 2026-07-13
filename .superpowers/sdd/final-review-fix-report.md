# Final Review Fix Report

## Scope

- Fixed process-global provider fetch routing for overlapping agent turns.
- Adjudicated the Python HTTP CONNECT false positive and locked the correct CONNECT-then-TLS construction with validation and regression coverage.
- Starting HEAD: `74df6cd1`
- Final amended commit: `1dd2ba8913174e6b8e125f2d875e6ee7427b63c1`

## RED

### Provider fetch overlap

Added `withProviderFetch keeps overlapping async provider routes isolated and restores global fetch` in `app/agent-worker/src/providerFetch.test.mjs`.

RED command:

```bash
cd app && node --test agent-worker/src/providerFetch.test.mjs
```

Expected failure observed:

```text
SyntaxError: The requested module './providerFetch.mjs' does not provide an export named 'withProviderFetch'
```

This proved the current worker had no async turn-scoped provider fetch API and still depended on per-install global replacement.

### Python HTTP proxy CONNECT (superseded false RED)

This hypothesis was later disproved by controller inspection of the Python standard library. It is retained only as the audit trail for the rejected review finding; it is not evidence of a production defect. See `Correction Adjudication` below.

Added `test_refresh_models_traverses_validated_loopback_http_proxy_with_connect` in `tests/test_agent_providers.py`.

RED command:

```bash
PYTHONPATH=. python3 -m unittest tests.test_agent_providers.AgentProviderTests.test_refresh_models_traverses_validated_loopback_http_proxy_with_connect -v
```

Expected failure observed:

```text
TimeoutError: _ssl.c:993: The handshake operation timed out
```

The local loopback proxy observed the route reaching CONNECT, but the old proxy connection path did not satisfy the required HTTP proxy tunnel behavior.

## Initial GREEN and subsequent corrections

- Added `AsyncLocalStorage`-backed `withProviderFetch(route, callback, options)` in `app/agent-worker/src/providerFetch.mjs`.
- Kept legacy `installProviderFetch()` behavior for existing tests and callers.
- Installed one temporary global dispatch wrapper while provider contexts are active; each fetch is routed through the route bound to its async context.
- Restored the original `globalThis.fetch` only after all overlapping contexts settle, including reverse-order settlement.
- Updated `startTurn()` in `app/agent-worker/src/index.mjs` to run provider runtime execution inside `withProviderFetch()` without reducing concurrent turn support.
- Updated `_default_proxy_connection_factory()` in `core/agent/providers.py` to fail closed unless the proxy URL is `http://...`, while retaining `http.client.HTTPSConnection + set_tunnel()` so the provider side of the CONNECT tunnel is TLS-protected.

## Focused Results

```bash
cd app && node --test agent-worker/src/providerFetch.test.mjs
```

Result: 10 passed.

```bash
PYTHONPATH=. python3 -m unittest tests.test_agent_providers.AgentProviderTests.test_refresh_models_traverses_validated_loopback_http_proxy_with_connect -v
```

Result: 1 passed.

```bash
cd app && node --test agent-worker/src/providerFetch.test.mjs agent-worker/test/runtimeAdapter.test.mjs agent-worker/test/qualityFixes.test.mjs
```

Result: 33 passed.

```bash
PYTHONPATH=. python3 -m unittest tests.test_agent_provider_network tests.test_agent_providers -v
```

Result: 26 passed.

```bash
cd app && node scripts/build-agent-worker.mjs && node dist/agent-worker/index.cjs --self-test && node scripts/agent-build-gates.js
```

Result: build succeeded; self-test emitted hello; all agent build gates passed.

Final amended commit after gateway capture correction: `1dd2ba89`.

```bash
git diff --check -- app/agent-worker/src/index.mjs app/agent-worker/src/providerFetch.mjs app/agent-worker/src/providerFetch.test.mjs core/agent/providers.py tests/test_agent_providers.py
```

Result: no whitespace errors.

## Self-Review

- Provider origin rejection remains per route and covers cross-origin fetch attempts in both overlapping contexts.
- Direct pinned-address dispatcher, proxy dispatcher, manual redirect mode, same-origin redirect checks, and target-origin rejection are preserved in shared provider fetch construction.
- `GatewayClient` captures the unrouted backing fetch even when another provider context is active, preserving Gateway authority and avoiding provider-wrapper interference.
- Concurrent turns are still supported; no single-active-turn guard was added.
- Python proxy validation remains restricted to loopback `http://` proxies from `provider_network.py`; `_default_proxy_connection_factory()` now also fails closed if called with an unexpected proxy scheme.
- The Python proxy construction regression does not contact the public internet and does not print credentials.
- Staged and committed only the six relevant source/test files; runtime data directories were not staged, cleaned, or deleted.

## Files Changed In Commit

- `app/agent-worker/src/index.mjs`
- `app/agent-worker/src/gatewayClient.mjs`
- `app/agent-worker/src/providerFetch.mjs`
- `app/agent-worker/src/providerFetch.test.mjs`
- `core/agent/providers.py`
- `tests/test_agent_providers.py`

## Remaining Concerns

- None from the focused fix wave.

## Correction Adjudication

Controller review identified that the first Python proxy GREEN was wrong: `http.client.HTTPSConnection(proxy_host)` plus `set_tunnel(provider_host)` is the stdlib-supported HTTPS-over-HTTP-proxy path. `HTTPSConnection.connect()` opens TCP to the proxy, sends CONNECT through `HTTPConnection.connect()`, then wraps the established tunnel with TLS for `_tunnel_host`. The temporary `HTTPConnection` implementation and plaintext-inside-tunnel test would have regressed provider confidentiality.

Corrective RED command:

```bash
PYTHONPATH=. python3 -m unittest tests.test_agent_providers.AgentProviderTests.test_proxy_connection_factory_uses_https_connection_with_http_proxy_tunnel -v
```

Expected failure observed against the bad GREEN:

```text
AssertionError: HTTPS provider over HTTP proxy must use HTTPSConnection
```

Corrective GREEN:

- Replaced the plaintext local proxy integration test with `test_proxy_connection_factory_uses_https_connection_with_http_proxy_tunnel`.
- The corrected regression patches `http.client.HTTPSConnection`, fails if `HTTPConnection` is used, and asserts the proxy host/port, timeout, tunnel target, tunnel port, and tunnel Host header.
- Restored `_default_proxy_connection_factory()` to `http.client.HTTPSConnection(parsed.hostname, port=..., timeout=...)` plus `set_tunnel(endpoint["host"], endpoint["port"], headers={"Host": endpoint["host_header"]})`.
- Kept the fail-closed proxy scheme check and added a concise comment documenting CONNECT-then-TLS behavior.
- Kept the AsyncLocalStorage worker fix unchanged.

Corrective focused results:

```bash
PYTHONPATH=. python3 -m unittest tests.test_agent_providers.AgentProviderTests.test_proxy_connection_factory_uses_https_connection_with_http_proxy_tunnel -v
```

Result: 1 passed.

```bash
PYTHONPATH=. python3 -m unittest tests.test_agent_provider_network tests.test_agent_providers -v
```

Result: 26 passed.

```bash
cd app && node --test agent-worker/src/providerFetch.test.mjs agent-worker/test/runtimeAdapter.test.mjs agent-worker/test/qualityFixes.test.mjs
```

Result: 33 passed.

```bash
cd app && node scripts/build-agent-worker.mjs && node dist/agent-worker/index.cjs --self-test && node scripts/agent-build-gates.js
```

Result: build succeeded; self-test emitted hello; all agent build gates passed.

Amended commit: `c184bce0`.

## Gateway Fetch Capture Correction

Whole-branch re-review identified one remaining valid overlap bug: if turn A had `withProviderFetch()` active, turn B could construct `GatewayClient` while `globalThis.fetch` was the installed context wrapper. B bootstrap ran outside provider context, but later gateway `emit`, `callTool`, or attachment requests inside B's provider context used the captured wrapper and were rejected as provider egress to the loopback Gateway origin.

Corrective RED command:

```bash
cd app && node --test --test-name-pattern "GatewayClient constructed during provider context" agent-worker/src/providerFetch.test.mjs
```

Expected failure observed:

```text
Error: provider egress target origin mismatch: http://127.0.0.1:18765
```

Corrective GREEN:

- Added `getUnroutedFetch()` in `providerFetch.mjs`, returning the original backing fetch while the context wrapper is installed.
- Changed `GatewayClient` default `fetchImpl` to `getUnroutedFetch()`.
- Passed `fetchImpl: getUnroutedFetch()` explicitly from `startTurn()` when constructing the per-turn Gateway client.
- Added a regression where a Gateway client is constructed during provider context A, then used inside overlapping provider context B for `emit` and `callTool`; gateway calls reach the loopback Gateway origin while a direct global fetch to the same Gateway origin remains provider-rejected, and B's provider fetch still uses B's dispatcher.

Corrective focused results:

```bash
cd app && node --test --test-name-pattern "GatewayClient constructed during provider context" agent-worker/src/providerFetch.test.mjs
```

Result: 1 passed.

```bash
cd app && node --test agent-worker/src/providerFetch.test.mjs agent-worker/test/runtimeAdapter.test.mjs agent-worker/test/qualityFixes.test.mjs
```

Result: 34 passed.

```bash
PYTHONPATH=. python3 -m unittest tests.test_agent_provider_network tests.test_agent_providers -v
```

Result: 26 passed.

```bash
cd app && node scripts/build-agent-worker.mjs && node dist/agent-worker/index.cjs --self-test && node scripts/agent-build-gates.js
```

Result: build succeeded; self-test emitted hello; all agent build gates passed.

Final amended commit: `1dd2ba8913174e6b8e125f2d875e6ee7427b63c1`.

Final controller verification:

- Worker focused provider/runtime/quality: `34/34` PASS.
- Python provider network/service: `26/26` PASS.
- Repository Python: `811` PASS, `1` skipped.
- Root Node: `864/864` PASS.
- App: `381/381` PASS; production audit `0`; Vite build PASS.
- Worker rebuild/self-test/all build gates and merge-base diff check: PASS.
- Whole-branch re-review: `0` Critical, `0` Important, `Ready to merge: Yes`.
