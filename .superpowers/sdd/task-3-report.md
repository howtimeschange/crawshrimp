# Task 3 Report: Reject Non-Global Internet Provider Targets

## Root-Cause Evidence

Starting commit: `ff084edb7eabe6bfc635a766b145736b39e872f3`.

Current code in `core/agent/provider_network.py` rejected internet direct-egress IPs only when selected `ipaddress` flags were true:

```python
ip = ipaddress.ip_address(address)
return ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_multicast or ip.is_unspecified or ip.is_reserved
```

That predicate does not reject every non-global address. In particular, `100.64.1.2` is CGNAT/shared address space and is not global, but it is also not covered by the existing selected flags. The direct internet route therefore accepted both literal and resolver-returned CGNAT targets.

The proxy route branch was already before target DNS resolution and needed to remain there:

```python
proxy_url = _proxy_url_for_scheme(scheme, environ if environ is not None else os.environ)
if proxy_url:
    proxy_origin = _validate_loopback_proxy(proxy_url, resolver=resolver)
    return ProviderNetworkRoute("proxy", _redacted_proxy_url(proxy_url), proxy_origin, origin, [])
```

## RED

Added only Task 3 tests in `tests/test_agent_provider_network.py`:

- `test_internet_direct_rejects_cgnat_literal_target`
- `test_internet_direct_rejects_cgnat_resolved_target`
- `test_internet_global_public_addresses_are_allowed`
- `test_loopback_proxy_mode_skips_cgnat_target_dns_resolution`

Command:

```bash
PYTHONPATH=. python3 -m unittest tests.test_agent_provider_network -v
```

Output:

```text
test_cross_origin_redirect_target_is_rejected_with_proxy_route (tests.test_agent_provider_network.AgentProviderNetworkRouteTests.test_cross_origin_redirect_target_is_rejected_with_proxy_route) ... ok
test_direct_fake_ip_resolution_is_rejected_for_internet_profile (tests.test_agent_provider_network.AgentProviderNetworkRouteTests.test_direct_fake_ip_resolution_is_rejected_for_internet_profile) ... ok
test_internet_direct_rejects_cgnat_literal_target (tests.test_agent_provider_network.AgentProviderNetworkRouteTests.test_internet_direct_rejects_cgnat_literal_target) ... FAIL
test_internet_direct_rejects_cgnat_resolved_target (tests.test_agent_provider_network.AgentProviderNetworkRouteTests.test_internet_direct_rejects_cgnat_resolved_target) ... FAIL
test_internet_global_public_addresses_are_allowed (tests.test_agent_provider_network.AgentProviderNetworkRouteTests.test_internet_global_public_addresses_are_allowed) ... ok
test_loopback_https_proxy_does_not_resolve_target_hostname_locally (tests.test_agent_provider_network.AgentProviderNetworkRouteTests.test_loopback_https_proxy_does_not_resolve_target_hostname_locally) ... ok
test_loopback_proxy_mode_skips_cgnat_target_dns_resolution (tests.test_agent_provider_network.AgentProviderNetworkRouteTests.test_loopback_proxy_mode_skips_cgnat_target_dns_resolution) ... ok
test_private_literal_target_is_rejected_even_with_loopback_proxy (tests.test_agent_provider_network.AgentProviderNetworkRouteTests.test_private_literal_target_is_rejected_even_with_loopback_proxy) ... ok
test_proxy_route_works_when_only_proxy_endpoint_has_local_dns (tests.test_agent_provider_network.AgentProviderNetworkRouteTests.test_proxy_route_works_when_only_proxy_endpoint_has_local_dns) ... ok
test_remote_proxy_is_rejected_for_internet_profile (tests.test_agent_provider_network.AgentProviderNetworkRouteTests.test_remote_proxy_is_rejected_for_internet_profile) ... ok

======================================================================
FAIL: test_internet_direct_rejects_cgnat_literal_target (tests.test_agent_provider_network.AgentProviderNetworkRouteTests.test_internet_direct_rejects_cgnat_literal_target)
----------------------------------------------------------------------
Traceback (most recent call last):
  File "/Users/xingyicheng/Documents/crawshrimp/.worktrees/agent-browser-workspace/tests/test_agent_provider_network.py", line 24, in test_internet_direct_rejects_cgnat_literal_target
    with self.assertRaisesRegex(ProviderNetworkError, "literal"):
         ^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^
AssertionError: ProviderNetworkError not raised

======================================================================
FAIL: test_internet_direct_rejects_cgnat_resolved_target (tests.test_agent_provider_network.AgentProviderNetworkRouteTests.test_internet_direct_rejects_cgnat_resolved_target)
----------------------------------------------------------------------
Traceback (most recent call last):
  File "/Users/xingyicheng/Documents/crawshrimp/.worktrees/agent-browser-workspace/tests/test_agent_provider_network.py", line 33, in test_internet_direct_rejects_cgnat_resolved_target
    with self.assertRaisesRegex(ProviderNetworkError, "forbidden address"):
         ^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^
AssertionError: ProviderNetworkError not raised

----------------------------------------------------------------------
Ran 10 tests in 0.001s

FAILED (failures=2)
```

This failed as expected because the current implementation accepted CGNAT literal and resolver targets. The public IPv4/IPv6 controls and proxy-mode DNS-skip test passed, confirming the new failures were scoped to the missing non-global rejection.

## Changes

Changed `core/agent/provider_network.py`:

```python
def is_forbidden_internet_ip(address: str) -> bool:
    return not ipaddress.ip_address(address).is_global
```

Changed `tests/test_agent_provider_network.py` to cover:

- CGNAT literal target rejection: `https://100.64.1.2/v1`
- CGNAT resolver target rejection: `api.1xm.ai -> 100.64.1.2`
- Positive controls for global IPv4 `8.8.8.8` and IPv6 `2606:4700:4700::1111`
- Proxy mode continuing to resolve only the loopback proxy endpoint and not target DNS

No credential values were read, printed, logged, or exposed.

## GREEN and Regressions

Command:

```bash
PYTHONPATH=. python3 -m unittest \
  tests.test_agent_provider_network \
  tests.test_agent_providers \
  tests.test_agent_api -v
```

Result:

```text
Ran 61 tests in 1.321s

OK
```

The full output showed all `tests.test_agent_provider_network`, `tests.test_agent_providers`, and `tests.test_agent_api` tests passing, including:

- `test_internet_direct_rejects_cgnat_literal_target ... ok`
- `test_internet_direct_rejects_cgnat_resolved_target ... ok`
- `test_internet_global_public_addresses_are_allowed ... ok`
- `test_loopback_proxy_mode_skips_cgnat_target_dns_resolution ... ok`

## Self-Review

Scoped diff:

```text
core/agent/provider_network.py       |  3 +-
tests/test_agent_provider_network.py | 68 +++++++++++++++++++++++++++++++++++-
```

Only Task 3 code/test files were staged and committed. Pre-existing `.superpowers/sdd/task-1-report.md` modification was left unstaged. Runtime/user-data directories were not deleted, cleaned, staged, or mutated by this task.

The implementation preserves proxy ordering because target DNS resolution still happens only after the loopback-proxy branch returns for proxied internet routes.

## Commit

Commit SHA: `c39e7dd2515c48fbbfb31ddda0d37a2adfa1d959`

Commit message: `fix(agent): require global provider targets`

Committed files:

- `core/agent/provider_network.py`
- `tests/test_agent_provider_network.py`

## Concerns

None for Task 3. The working tree still contains a pre-existing modified `.superpowers/sdd/task-1-report.md`, intentionally not staged or changed by this task.
