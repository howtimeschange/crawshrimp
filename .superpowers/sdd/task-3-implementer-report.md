Status: DONE

Implemented:
- Added shared `core.agent.provider_network` route resolution with explicit `ProviderNetworkRoute(mode, proxy_url, proxy_origin, target_origin)` metadata.
- Preserved direct internet SSRF rejection, including `198.18.0.0/15`, while allowing an HTTPS public hostname through a validated loopback HTTP proxy.
- Rejected private/localhost/link-local literal targets even when a proxy is configured.
- Rejected remote proxy endpoints and proxy URLs with credentials.
- Threaded the same route resolver through provider config validation, credential save validation, model refresh/test requests, and worker bootstrap metadata.
- Added HTTPS CONNECT handling for provider refresh/test when route mode is `proxy`.
- Changed provider config API update to `exclude_unset=True` so omitted `compat` does not overwrite stored custom provider compatibility.
- Preserved Settings-page `compat` on provider save payloads.
- Added macOS system proxy detection for the Electron-launched backend when no proxy env is already set.

RED:
- `PYTHONPATH=. python3 -m unittest tests.test_agent_provider_network tests.test_agent_providers tests.test_agent_api -v` failed before implementation with missing `core.agent.provider_network`, missing request/bootstrap route metadata, and omitted `compat` being overwritten as `{}`.
- `node --test tests/agent-workbench-navigation.test.js` failed before implementation on missing macOS system proxy propagation markers.

GREEN:
- `PYTHONPATH=. python3 -m unittest tests.test_agent_provider_network tests.test_agent_providers tests.test_agent_api -v` passed.
- `node --test tests/agent-workbench-navigation.test.js` passed.
- `PYTHONPATH=. python3 -m unittest tests.test_agent_credentials -v` passed.
- `git diff --check` passed.
- `HTTPS_PROXY=http://127.0.0.1:29758 curl -sS -o /dev/null -w '%{http_code}\n' https://api.1xm.ai/v1/models` returned `401`.

Concerns:
- Task 3 only supplies Worker bootstrap route metadata; it does not change Worker real model traffic to consume that metadata. That is intentionally left for Task 4.

Review Fix:
- Addressed High finding: proxy route no longer performs local DNS resolution for the provider target hostname.
- Added RED coverage where the resolver succeeds for `127.0.0.1` but raises on `api.1xm.ai`; route resolution now succeeds and records only the proxy endpoint lookup.
- Added proxy-only DNS coverage where the target hostname is locally unresolvable but still accepted for CONNECT through the validated loopback proxy.
- Direct route still resolves locally and rejects `198.18.0.0/15` / private / loopback / link-local addresses.
- Proxy route now returns `addresses=[]`; CONNECT transport continues to tunnel to `endpoint["host"]:endpoint["port"]` so the proxy resolves the target.

Review Fix RED:
- `PYTHONPATH=. python3 -m unittest tests.test_agent_provider_network -v` failed before the fix because proxy mode called the resolver for `api.1xm.ai` and for a locally unresolvable target.

Review Fix GREEN:
- `PYTHONPATH=. python3 -m unittest tests.test_agent_provider_network -v` passed.
- `PYTHONPATH=. python3 -m unittest tests.test_agent_provider_network tests.test_agent_providers tests.test_agent_api tests.test_agent_credentials -v` passed.
- `node --test tests/agent-workbench-navigation.test.js` passed.
- `HTTPS_PROXY=http://127.0.0.1:29758 curl -sS -o /dev/null -w '%{http_code}\n' https://api.1xm.ai/v1/models` returned `401`.
- `git diff --check` passed.

Review Fix Self-review:
- `rg` showed target `resolve_addresses(host, port)` remains only in local/direct branches; proxy mode only resolves the proxy endpoint in `_validate_loopback_proxy`.
