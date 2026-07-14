# Task 4 Report: Restrict Preload HTTP Fallback to Loopback

## Root-Cause Evidence And Data Flow

Starting commit: `c39e7dd2515c48fbbfb31ddda0d37a2adfa1d959`.

Existing preload flow in `app/src/preload.js` allowed untrusted API base and request URL material into token-bearing fallback fetches:

- `readQueryValue(API_BASE_QUERY_KEYS)` read `crawshrimp_api_base` / `api_base` from `window.location.search`.
- `apiBase()` stored any non-empty query base directly in `localStorage['crawshrimp.apiBase']`, then returned it after only stripping trailing slashes.
- `apiBase()` returned stored `localStorage['crawshrimp.apiBase']` after only stripping trailing slashes.
- `rememberApiConnectionFromStatus()` stored `status.apiBase` directly when present.
- `buildUrl(requestPath)` returned absolute `http://` or `https://` request paths unchanged.
- `apiCall()` attached `X-Crawshrimp-Token` and JSON provider bodies before calling `fetch(buildUrl(requestPath), options)`.

Root cause: the preload fallback trusted renderer-controlled query/storage base values and absolute request paths at the URL construction boundary. That meant fallback requests with the token header, and provider credential bodies on credential endpoints, could be directed outside the intended local backend origin if a malicious base or absolute request path entered the fallback path.

## RED

Command:

```bash
node --test app/src/preloadApiSecurity.test.js
```

Expected failure after adding only `app/src/preloadApiSecurity.test.js`:

```text
TAP version 13
# node:internal/modules/cjs/loader:1433
#   throw err;
#   ^
# Error: Cannot find module './preloadApiSecurity'
# Require stack:
# - /Users/xingyicheng/Documents/crawshrimp/.worktrees/agent-browser-workspace/app/src/preloadApiSecurity.test.js
...
# Subtest: app/src/preloadApiSecurity.test.js
not ok 1 - app/src/preloadApiSecurity.test.js
...
1..1
# tests 1
# suites 0
# pass 0
# fail 1
# cancelled 0
# skipped 0
# todo 0
```

Why it failed as expected: the pure boundary tests imported `./preloadApiSecurity`, and the helper module intentionally did not exist yet. This verified the new tests were exercising the missing boundary helper before implementation.

Operator note: I initially placed the test in the parent checkout by mistake, producing `Could not find 'app/src/preloadApiSecurity.test.js'` from the worktree. I immediately removed that misplaced file, recreated the test in the required worktree, and reran RED to the expected module-not-found failure above.

## Changed Files And Behavior

- `app/src/preloadApiSecurity.js`
  - Added CommonJS helpers `normalizeLocalApiBase(value, fallback)` and `buildLocalApiUrl(base, requestPath)`.
  - Allows only `http://127.0.0.1:<port>`, `http://localhost:<port>`, and `http://[::1]:<port>`.
  - Rejects HTTPS, remote hosts, credentials, missing explicit port, path/query/hash suffixes, `0.0.0.0`, subdomains, malformed URLs, absolute request URLs, scheme-relative request URLs, and backslash request paths.

- `app/src/preloadApiSecurity.test.js`
  - Added pure boundary tests for accepted loopback origins, rejected bases, safe fallback normalization, normal relative path joining, and rejected request paths.

- `app/src/preload.js`
  - Query API bases are normalized before storage and use.
  - Unsafe query API bases are ignored.
  - Stored unsafe API bases are removed immediately when read.
  - Status API bases are normalized before storage.
  - Token-bearing fallback `apiCall()` builds the fetch URL through `buildLocalApiUrl()` before token lookup and before request body serialization.

## GREEN And Regression Results

Focused helper test:

```bash
node --test app/src/preloadApiSecurity.test.js
```

Result:

```text
1..5
# tests 5
# suites 0
# pass 5
# fail 0
# cancelled 0
# skipped 0
# todo 0
```

Required regression command:

```bash
node --test app/src/preloadApiSecurity.test.js app/src/managedChrome.test.js tests/agent-workbench-navigation.test.js
```

Result:

```text
1..20
# tests 20
# suites 0
# pass 20
# fail 0
# cancelled 0
# skipped 0
# todo 0
```

Additional check:

```bash
git diff --check -- app/src/preloadApiSecurity.js app/src/preloadApiSecurity.test.js app/src/preload.js
```

Result: passed with no output.

## Self-Review

- Confirmed helper accepts only the three required loopback HTTP origins with explicit ports.
- Confirmed unsafe query bases are not persisted, unsafe stored state is removed on read, and status/query writes store only normalized origins.
- Confirmed `apiCall()` no longer accepts absolute request URLs and computes the safe local URL before retrieving the preload API token.
- Confirmed no secrets, provider credentials, or API tokens were read, printed, logged, persisted, or exposed.
- Confirmed `.crawshrimp-dev-agent-browser/` and `.electron-user-data-agent-browser/` were not deleted, cleaned, staged, or mutated by this task.
- Confirmed parent checkout has no leftover `app/src/preloadApiSecurity*` or `app/src/preload.js` changes from the corrected setup mistake.

## Commit

Commit SHA: `4eee83c9a48c361ff6728adf604876e882222e95`

Message: `fix(desktop): confine preload fallback to loopback`

## Concerns

None for the scoped Task 4 boundary. Full branch closure gates remain outside this task.

## Review Fix Wave

### Verified Findings

1. `buildLocalApiUrl()` rejected only `http(s)`, scheme-relative URLs, and backslashes, so other absolute scheme URLs such as `ftp://host/path` and `data:text/plain,x` were accepted as request paths.
2. `normalizeLocalApiBase()` checked `URL.port` after WHATWG normalization, so explicit default port `:80` normalized to an empty `port` and was treated like an omitted port.
3. Preload storage/query/status and request-path ordering had no behavior-level regression harness.

### RED

Command:

```bash
node --test app/src/preloadApiSecurity.test.js
```

Result against `4eee83c9a48c361ff6728adf604876e882222e95` plus test-only changes:

```text
not ok 2 - normalizeLocalApiBase accepts explicit default port while rejecting an omitted port
  error: |-
    Expected values to be strictly equal:
    + actual - expected

    + 'http://127.0.0.1:18765'
    - 'http://127.0.0.1'
                       ^
not ok 6 - buildLocalApiUrl rejects absolute, scheme-relative, and backslash request paths
  error: 'Missing expected exception: ftp://evil.test/agent/providers'
not ok 10 - preload rejects unsafe request paths before token lookup, body serialization, or fetch
  error: "Cannot read properties of undefined (reading 'apiCall')"
1..10
# tests 10
# suites 0
# pass 7
# fail 3
# cancelled 0
# skipped 0
# todo 0
```

Why the failures were expected:

- The explicit `:80` test proved the helper was conflating explicit default ports with omitted ports.
- The `ftp://...` failure proved non-HTTP absolute scheme URLs still passed through `buildLocalApiUrl()`.
- The preload ordering test needed a non-renderer VM test seam so it could exercise internal `apiCall()` directly and prove unsafe request paths fail before token lookup, body serialization, or fetch.

### Changed Files And Behavior

- `app/src/preloadApiSecurity.js`
  - Added raw HTTP authority parsing to distinguish explicit default port `:80` from omitted ports while preserving WHATWG-normalized origins.
  - Replaced the `http(s)`-only request-path guard with a generic scheme-form guard: `/^[a-z][a-z0-9+.-]*:/i`.

- `app/src/preloadApiSecurity.test.js`
  - Added helper tests for explicit default port `:80`, omitted ports, and non-HTTP absolute schemes.
  - Added a VM preload harness with fake Electron APIs and localStorage.
  - Added behavior tests for unsafe query ignored/not stored, unsafe stored base removal, safe query/status normalization and persistence, query precedence, and unsafe request path rejection before token lookup/body serialization/fetch.

- `app/src/preload.js`
  - Added `module.exports.__test` with `apiBase`, `rememberApiConnectionFromStatus`, and `apiCall` for Node/VM tests only. This is not exposed through `contextBridge` or `window.cs`.

### GREEN

Focused command:

```bash
node --test app/src/preloadApiSecurity.test.js
```

Result:

```text
1..10
# tests 10
# suites 0
# pass 10
# fail 0
# cancelled 0
# skipped 0
# todo 0
```

Original Task 4 regression command:

```bash
node --test app/src/preloadApiSecurity.test.js app/src/managedChrome.test.js tests/agent-workbench-navigation.test.js
```

Result:

```text
1..25
# tests 25
# suites 0
# pass 25
# fail 0
# cancelled 0
# skipped 0
# todo 0
```

Additional check:

```bash
git diff --check -- app/src/preloadApiSecurity.js app/src/preloadApiSecurity.test.js app/src/preload.js
```

Result: passed with no output.

### Self-Review

- Confirmed every absolute scheme-form request path is rejected before token lookup.
- Confirmed explicit local `:80` is accepted and returns the normalized origin without `:80`, while omitted ports still fall back.
- Confirmed the preload VM harness uses fake IPC/localStorage/fetch and never reads or prints real tokens.
- Confirmed `.crawshrimp-dev-agent-browser/` and `.electron-user-data-agent-browser/` were not deleted, cleaned, staged, or mutated.
- Confirmed controller-owned `.superpowers/sdd/task-1-report.md` and `.superpowers/sdd/task-3-report.md` remain unstaged.

### Review Fix Commit

Commit SHA: `6ca2db365afd88372ea18d8d9a34852917e930c0`

Message: `fix(desktop): harden preload fallback URL checks`

### Review Fix Concerns

None for the scoped review-fix wave. Full branch closure gates remain outside this task.
