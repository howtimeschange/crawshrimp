# Preload Test Contract Refresh Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Restore the complete root Node test suite by updating two stale tests to the hardened preload architecture without weakening production security behavior.

**Architecture:** Keep `app/src/preload.js` and `app/src/preloadApiSecurity.js` unchanged. Update the VM harness to load the real security helper that production preload now requires, and update the sandbox-compatibility source assertion to verify the current `buildLocalApiUrl()` then `fetch(url, options)` flow.

**Tech Stack:** Node.js test runner, `node:assert/strict`, Node VM, Electron preload CommonJS modules.

## Global Constraints

- Modify only `tests/cloud-approval-ipc.test.js` and `tests/task-center-navigation.test.js`.
- Do not modify `app/src/preload.js`, `app/src/preloadApiSecurity.js`, or any production file.
- The cloud approval VM test must load the real exports from `app/src/preloadApiSecurity.js`; it must not duplicate or stub the security implementation.
- The fail-closed assertions remain binding: missing token IPC rejects both calls and performs zero fetches.
- The sandbox compatibility test must still reject Node `fs`, `path`, `os`, and HTTP(S) imports and must verify that a URL produced by `buildLocalApiUrl(apiBase(), requestPath)` is the value passed to `fetch(url, options)`.
- Preserve the production test hook restriction: `__test` remains gated by `CRAWSHRIMP_PRELOAD_TEST === '1'`.
- Do not stage, delete, clean, or inspect contents under `.crawshrimp-dev-agent-browser/` or `.electron-user-data-agent-browser/`.
- Do not stage or overwrite the pre-existing `.superpowers/sdd/task-1-report.md`, `task-3-report.md`, or `task-4-report.md` changes.

---

### Task 1: Refresh Hardened Preload Test Contracts

**Files:**
- Modify: `tests/cloud-approval-ipc.test.js:1-128`
- Modify: `tests/task-center-navigation.test.js:127-143`
- Test: `tests/cloud-approval-ipc.test.js`
- Test: `tests/task-center-navigation.test.js`

**Interfaces:**
- Consumes: CommonJS exports `normalizeLocalApiBase(value, fallback)` and `buildLocalApiUrl(base, requestPath)` from `app/src/preloadApiSecurity.js`.
- Produces: A VM preload harness whose `require` supports exactly `electron` plus the real `./preloadApiSecurity` helper, and static sandbox assertions aligned with the hardened URL flow.

- [ ] **Step 1: Reproduce the existing RED state**

Run:

```bash
node --test tests/cloud-approval-ipc.test.js tests/task-center-navigation.test.js
```

Expected: exactly two failures. `cloud-approval-ipc.test.js` rejects `./preloadApiSecurity` because its VM `require` only accepts `electron`; `task-center-navigation.test.js` fails the obsolete `/fetch\\(buildUrl/` assertion. All other tests in these two files pass.

- [ ] **Step 2: Load the real preload security helper in the VM test**

Add the Node module import and real helper load near the existing imports and `ROOT` constant:

```js
import { createRequire } from 'node:module'

const ROOT = path.resolve(import.meta.dirname, '..')
const nodeRequire = createRequire(import.meta.url)
const preloadApiSecurity = nodeRequire(path.join(ROOT, 'app/src/preloadApiSecurity.js'))
```

Replace the sandbox `require` function with an explicit two-module switch while preserving the existing Electron stubs:

```js
require: (specifier) => {
  if (specifier === './preloadApiSecurity') return preloadApiSecurity
  assert.equal(specifier, 'electron')
  return {
    contextBridge: {
      exposeInMainWorld: (_key, value) => {
        exposed.value = value
      },
    },
    ipcRenderer: {
      invoke: async (channel) => {
        throw new Error(`Error invoking remote method '${channel}': Error: No handler registered for '${channel}'`)
      },
    },
  }
},
```

Do not change the missing-token rejection checks or `assert.equal(requests.length, 0)`.

- [ ] **Step 3: Refresh the sandbox compatibility source contract**

Replace the obsolete assertion:

```js
assert.match(preload, /fetch\(buildUrl/)
```

with both current-path assertions:

```js
assert.match(preload, /const url = buildLocalApiUrl\(apiBase\(\), requestPath\)/)
assert.match(preload, /fetch\(url, options\)/)
```

Keep every other sandbox, token, and Main IPC assertion unchanged.

- [ ] **Step 4: Verify GREEN for the focused tests**

Run:

```bash
node --test tests/cloud-approval-ipc.test.js tests/task-center-navigation.test.js
```

Expected: `44` tests, `44` pass, `0` fail.

- [ ] **Step 5: Verify the full root Node suite**

Run:

```bash
node --test tests/*.test.js
```

Expected: `869` tests, `869` pass, `0` fail.

- [ ] **Step 6: Review and commit only the two test files**

Run:

```bash
git diff --check
git diff -- tests/cloud-approval-ipc.test.js tests/task-center-navigation.test.js
git add tests/cloud-approval-ipc.test.js tests/task-center-navigation.test.js
git commit -m "test(desktop): refresh hardened preload contracts"
```

Expected: one commit containing only the two test files; existing runtime directories and pre-existing `.superpowers/sdd/task-*-report.md` modifications remain untouched.
