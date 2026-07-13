# Agent Provider NAT64 Direct-Egress Hardening Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Reject well-known-prefix NAT64 addresses that embed non-global IPv4 targets without breaking public NAT64 or loopback-proxy provider routing.

**Architecture:** Keep the owning boundary in `is_forbidden_internet_ip()`. Parse the address once, retain the existing global/non-multicast checks, then inspect the last 32 bits only for RFC 6052 well-known prefix `64:ff9b::/96`; apply the same IPv4 global/non-multicast rule to that embedded target. Do not reject the entire NAT64 prefix because public synthesized addresses are valid on IPv6-only networks.

**Tech Stack:** Python 3.12 / `ipaddress` / `unittest`.

## Global Constraints

- Do not read, print, log, persist in reports, or expose any Agent Key, provider credential, API token, CDP WebSocket, runtime target, attachment content, or protected runtime-directory content.
- Do not delete, clean, stage, or otherwise mutate `.crawshrimp-dev-agent-browser/` or `.electron-user-data-agent-browser/`.
- Internet-profile direct egress may use only global unicast targets, including the IPv4 destination embedded by the RFC 6052 well-known NAT64 prefix.
- Public NAT64 such as `64:ff9b::8.8.8.8` remains allowed; private, loopback, link-local, CGNAT, benchmark, and multicast embedded IPv4 targets are denied.
- Loopback proxy mode remains independent of target DNS and must return before resolving the target host.
- Every behavior change follows strict RED -> verify expected failure -> minimal GREEN -> focused regression -> commit.
- G2 remains explicitly blocked until real Windows x64 and macOS notarization/release evidence exists.

---

### Task 1: Validate RFC 6052 Embedded IPv4 Before Direct Egress

**Files:**
- Modify: `core/agent/provider_network.py`
- Modify: `tests/test_agent_provider_network.py`

**Interfaces:**
- Preserves: `is_forbidden_internet_ip(address: str) -> bool`.
- Preserves: `resolve_provider_route(...) -> ProviderNetworkRoute` and proxy-before-target-DNS ordering.
- Produces: RFC 6052 well-known-prefix validation using the existing IPv4 global/non-multicast policy.

- [ ] **Step 1: Write failing literal, resolver, and predicate regressions**

Add one test proving these NAT64 well-known-prefix addresses are forbidden by the predicate and rejected for literal and resolver direct routes:

```python
for address in [
    "64:ff9b::10.0.0.1",
    "64:ff9b::127.0.0.1",
    "64:ff9b::169.254.169.254",
    "64:ff9b::100.64.1.2",
    "64:ff9b::198.18.1.10",
    "64:ff9b::224.0.0.1",
]:
    self.assertTrue(is_forbidden_internet_ip(address))
```

For each address, assert a bracketed literal `https://[<address>]/v1` raises `ProviderNetworkError` containing `literal`, and a resolver result for `api.1xm.ai` raises `ProviderNetworkError` containing `forbidden address`.

- [ ] **Step 2: Add positive and proxy-order controls to the failing test**

Assert `is_forbidden_internet_ip("64:ff9b::8.8.8.8")` is false and a resolver result containing that address produces a direct route with the same pinned address. Add or extend a proxy-only resolver test so a target hostname that would map to private NAT64 is never resolved when `HTTPS_PROXY=http://127.0.0.1:29758` is active.

- [ ] **Step 3: Run RED and verify the expected cause**

Run:

```bash
PYTHONPATH=. python3 -m unittest tests.test_agent_provider_network -v
```

Expected: the new private/loopback/link-local/CGNAT/benchmark/multicast NAT64 assertions fail because Python 3.12 reports `64:ff9b::/96` addresses as `is_global=True` and the current predicate does not inspect the embedded IPv4. The public NAT64 and proxy-order controls should already pass.

- [ ] **Step 4: Implement the minimal embedded-target predicate**

Add the module constant and extend the existing predicate without changing route ordering:

```python
_NAT64_WELL_KNOWN_PREFIX = ipaddress.IPv6Network("64:ff9b::/96")


def is_forbidden_internet_ip(address: str) -> bool:
    ip = ipaddress.ip_address(address)
    if not ip.is_global or ip.is_multicast:
        return True
    if isinstance(ip, ipaddress.IPv6Address) and ip in _NAT64_WELL_KNOWN_PREFIX:
        embedded = ipaddress.IPv4Address(ip.packed[-4:])
        return not embedded.is_global or embedded.is_multicast
    return False
```

Do not replace this with a blanket `ip.is_reserved` rejection; that would reject public NAT64 and regress IPv6-only provider connectivity.

- [ ] **Step 5: Run focused GREEN**

Run:

```bash
PYTHONPATH=. python3 -m unittest \
  tests.test_agent_provider_network \
  tests.test_agent_providers \
  tests.test_agent_api -v
```

Expected: all tests pass; direct private NAT64 is denied, public NAT64 is pinned, and proxy mode does not resolve the target.

- [ ] **Step 6: Run packaged-runtime semantic check and diff validation**

Run the provider network suite with the packaged arm64 Python runtime and validate the task diff:

```bash
PYTHONPATH=. app/python-dist/mac-arm64/bin/python3 -m unittest tests.test_agent_provider_network -v
git diff --check
```

Expected: packaged Python tests pass with the same semantics and `git diff --check` prints no output.

- [ ] **Step 7: Commit**

```bash
git add core/agent/provider_network.py tests/test_agent_provider_network.py
git commit -m "fix(agent): block private NAT64 provider targets"
```

---

## Closure Gates

1. Generate a task review package from the plan commit to the implementation head and run a fresh spec-compliance plus quality review.
2. Re-run independent Codex and memory-isolated Grok closure audits for the NAT64 finding; no valid Critical, Important, or Minor may remain.
3. Only then run the full current-HEAD automated, package, codesign, and Electron acceptance gates.
