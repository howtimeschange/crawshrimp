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
