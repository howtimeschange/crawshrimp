# Electron Sandbox Preload Compatibility Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Restore the real Electron preload bridge under Electron 43's renderer sandbox while preserving the hardened local API URL policy and production-only test-hook boundary.

**Architecture:** Keep `sandbox` enabled and make `app/src/preload.js` a self-contained sandbox preload whose only module dependency is Electron. Move the URL hardening functions into that production preload, expose them only through the existing `CRAWSHRIMP_PRELOAD_TEST=1` CommonJS test hook, delete the now-redundant local helper module, and make both VM suites execute the same single-file preload contract.

**Tech Stack:** Electron 43 sandboxed preload, CommonJS, Node VM, Node.js test runner.

## Global Constraints

- Do not set `sandbox: false`, do not enable `nodeIntegration`, and do not weaken `contextIsolation`.
- `app/src/preload.js` must have no relative/local `require(...)`; its only module import must remain `require('electron')`.
- Preserve the exact accepted API bases: explicit-port `http://127.0.0.1`, `http://localhost`, and `http://[::1]` only.
- Preserve rejection of credentials, non-loopback hosts, HTTPS, omitted raw ports, paths, queries, fragments, absolute request URLs, scheme-relative request URLs, and backslash request paths.
- Preserve rejection before local API token lookup, request-body serialization, and fetch.
- Keep all internal preload test hooks unavailable unless `CRAWSHRIMP_PRELOAD_TEST === '1'`.
- Do not duplicate URL security logic between production modules; delete `app/src/preloadApiSecurity.js` after moving its implementation into `preload.js`.
- Preserve the cloud prompt fail-closed behavior: missing IPC handlers/token IPC rejects calls and performs zero fetches.
- Do not stage, delete, clean, or inspect contents under `.crawshrimp-dev-agent-browser/` or `.electron-user-data-agent-browser/`.
- Do not stage or overwrite the pre-existing `.superpowers/sdd/task-1-report.md`, `task-3-report.md`, or `task-4-report.md` changes.

---

### Task 1: Make the Hardened Preload Self-Contained in Electron Sandbox

**Files:**
- Modify: `app/src/preload.js:1-100`
- Delete: `app/src/preloadApiSecurity.js`
- Modify: `app/src/preloadApiSecurity.test.js:1-245`
- Modify: `tests/cloud-approval-ipc.test.js:1-130`
- Test: `app/src/preloadApiSecurity.test.js`
- Test: `tests/cloud-approval-ipc.test.js`

**Interfaces:**
- Consumes: sandbox-available `require('electron')`, global `URL`, and `URLSearchParams`.
- Produces: self-contained `normalizeLocalApiBase(value, fallback)` and `buildLocalApiUrl(base, requestPath)` inside `preload.js`; test-only exports under `module.exports.__test` when `CRAWSHRIMP_PRELOAD_TEST === '1'`.

- [ ] **Step 1: Add and verify the failing sandbox regression**

Add this test to `app/src/preloadApiSecurity.test.js` before production changes:

```js
test('preload stays self-contained for the Electron renderer sandbox', () => {
  const source = fs.readFileSync(path.join(__dirname, 'preload.js'), 'utf8')
  assert.doesNotMatch(source, /require\(['"]\.\//)
})
```

Run:

```bash
cd app
node --test src/preloadApiSecurity.test.js
```

Expected RED: `13` tests total, `12` pass, `1` fail because `preload.js` still contains `require('./preloadApiSecurity')`.

- [ ] **Step 2: Inline the URL policy into the production preload**

Replace the relative helper import at the top of `app/src/preload.js` with this exact production block immediately after `require('electron')`:

```js
const SAFE_HOSTNAMES = new Set(['127.0.0.1', 'localhost', '[::1]', '::1'])

function explicitPortFromRawHttpUrl(raw) {
  const match = raw.match(/^http:\/\/([^/?#]*)/i)
  if (!match) return ''
  const authority = match[1]
  if (authority.includes('@')) return ''
  if (authority.startsWith('[')) {
    const closeIndex = authority.indexOf(']')
    if (closeIndex < 0) return ''
    const portMatch = authority.slice(closeIndex + 1).match(/^:(\d+)$/)
    return portMatch ? portMatch[1] : ''
  }
  const colonIndex = authority.lastIndexOf(':')
  if (colonIndex < 0 || authority.indexOf(':') !== colonIndex) return ''
  const port = authority.slice(colonIndex + 1)
  return /^\d+$/.test(port) ? port : ''
}

function normalizeCandidate(value) {
  const raw = String(value || '').trim()
  if (!raw) return ''

  let parsed
  try {
    parsed = new URL(raw)
  } catch {
    return ''
  }

  if (parsed.protocol !== 'http:') return ''
  if (!SAFE_HOSTNAMES.has(parsed.hostname)) return ''
  const explicitPort = explicitPortFromRawHttpUrl(raw)
  if (!explicitPort) return ''
  const port = Number(explicitPort)
  if (!Number.isInteger(port) || port < 1 || port > 65535) return ''
  if (parsed.username || parsed.password) return ''
  if (parsed.pathname !== '/') return ''
  if (parsed.search || parsed.hash) return ''

  return parsed.origin
}

function normalizeLocalApiBase(value, fallback = '') {
  return normalizeCandidate(value) || normalizeCandidate(fallback)
}

function buildLocalApiUrl(base, requestPath) {
  const normalizedBase = normalizeLocalApiBase(base)
  if (!normalizedBase) throw new Error('Invalid local API base')

  const path = String(requestPath || '')
  if (/^[a-z][a-z0-9+.-]*:/i.test(path) || path.startsWith('//') || path.includes('\\')) {
    throw new Error('Invalid local API request path')
  }

  return `${normalizedBase}${path.startsWith('/') ? '' : '/'}${path}`
}
```

Delete `app/src/preloadApiSecurity.js`. Do not change BrowserWindow sandbox settings.

- [ ] **Step 3: Point unit tests at the actual preload test hooks**

In `app/src/preloadApiSecurity.test.js`:

1. Remove the top-level `require('./preloadApiSecurity')` destructuring.
2. Remove `options.security`, and remove the `./preloadApiSecurity` branch from the VM sandbox `require`; unexpected modules must still throw.
3. Extend the existing production-gated export in `app/src/preload.js` to include:

```js
normalizeLocalApiBase,
buildLocalApiUrl,
```

4. Add this test helper:

```js
function preloadSecurityHooks() {
  const harness = loadPreloadHarness({
    env: { CRAWSHRIMP_PRELOAD_TEST: '1' },
  })
  return harness.moduleExports.__test
}
```

5. In each of the first six URL-policy tests, destructure only the function(s) used by that test from `preloadSecurityHooks()` inside the test callback. Example:

```js
test('normalizeLocalApiBase accepts only explicit-port loopback HTTP origins', () => {
  const { normalizeLocalApiBase } = preloadSecurityHooks()
  // existing assertions remain unchanged
})
```

All existing URL values and assertions remain unchanged.

- [ ] **Step 4: Restore the cloud approval VM to the real sandbox contract**

In `tests/cloud-approval-ipc.test.js`:

- Remove `createRequire` and `preloadApiSecurity` setup.
- Remove the `if (specifier === './preloadApiSecurity')` branch from its VM `require`.
- Keep `assert.equal(specifier, 'electron')`, both missing-token rejection assertions, `requests.length === 0`, and the token-storage source assertions unchanged.

This makes the existing behavior test fail on any future relative preload import.

- [ ] **Step 5: Verify focused GREEN and full suites**

Run:

```bash
cd app
node --test src/preloadApiSecurity.test.js
```

Expected: `13/13` pass.

Run from the repository root:

```bash
node --test tests/cloud-approval-ipc.test.js tests/task-center-navigation.test.js
```

Expected: `44/44` pass.

Run full suites:

```bash
node --test tests/*.test.js
cd app
npm test
npm run vite:build
node scripts/build-agent-worker.mjs
node dist/agent-worker/index.cjs --self-test
node scripts/agent-build-gates.js
```

Expected: Root Node `869/869`; App `421/421`; Vite, Worker build/self-test, and every agent build gate PASS. Existing module-type and chunk-size warnings may remain and must be reported rather than called pristine.

- [ ] **Step 6: Verify the live Electron bridge without secrets**

Start the existing isolated Electron runtime with its current data/user-data directories. In the real renderer console, verify:

- no `Unable to load preload script`;
- no `module not found: ./preloadApiSecurity`;
- `window.cs.agent.listProviders` is an IPC wrapper (`ipcRenderer.invoke`), not the dev browser API fallback;
- calling the public provider/status API does not fail with the dev bridge's missing-token error.

Do not read or output the saved credential, API token, runtime target, CDP websocket, or attachment contents.

- [ ] **Step 7: Review and commit only the planned files**

Run:

```bash
git diff --check
git diff -- app/src/preload.js app/src/preloadApiSecurity.js app/src/preloadApiSecurity.test.js tests/cloud-approval-ipc.test.js
git add app/src/preload.js app/src/preloadApiSecurity.test.js tests/cloud-approval-ipc.test.js
git rm app/src/preloadApiSecurity.js
git commit -m "fix(desktop): keep hardened preload sandbox-compatible"
```

Expected: one commit containing exactly the four planned paths; existing runtime directories and pre-existing `.superpowers/sdd/task-*-report.md` modifications remain untouched.
