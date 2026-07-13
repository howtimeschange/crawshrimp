# App Preload Test CWD Portability Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Make the hardened preload security tests load `preload.js` reliably from the App package test working directory and from the repository root.

**Architecture:** Keep every production module unchanged. Resolve the test fixture relative to the CommonJS test module's own `__dirname`, matching existing App test patterns and removing the accidental dependence on the process working directory.

**Tech Stack:** Node.js test runner, CommonJS, `node:path`, Node VM.

## Global Constraints

- Modify only `app/src/preloadApiSecurity.test.js`.
- Do not modify `app/src/preload.js`, `app/src/preloadApiSecurity.js`, `app/package.json`, or any production file.
- Load the real sibling `preload.js` with `path.join(__dirname, 'preload.js')`; do not duplicate its source and do not introduce a process-CWD fallback.
- Preserve all 12 preload security test behaviors, including production `__test` hiding, explicit test-flag exposure, unsafe base removal, safe base precedence, and rejecting unsafe request paths before token lookup/body serialization/fetch.
- Verify the focused test from both the `app/` working directory and the repository root.
- Do not stage, delete, clean, or inspect contents under `.crawshrimp-dev-agent-browser/` or `.electron-user-data-agent-browser/`.
- Do not stage or overwrite the pre-existing `.superpowers/sdd/task-1-report.md`, `task-3-report.md`, or `task-4-report.md` changes.

---

### Task 1: Resolve the Preload Fixture Relative to Its Test Module

**Files:**
- Modify: `app/src/preloadApiSecurity.test.js:1-108`
- Test: `app/src/preloadApiSecurity.test.js`

**Interfaces:**
- Consumes: CommonJS `__dirname` for `app/src/` and `path.join(...segments)` from `node:path`.
- Produces: A `loadPreloadHarness()` that reads the real sibling `preload.js` independently of `process.cwd()`.

- [ ] **Step 1: Reproduce RED from the App package working directory**

Run:

```bash
cd app
node --test src/preloadApiSecurity.test.js
```

Expected: `12` tests total, `6` pass, `6` fail. Every failure reports `ENOENT: no such file or directory, open 'app/src/preload.js'` from `loadPreloadHarness()` before evaluating the preload.

- [ ] **Step 2: Make fixture resolution CWD-independent**

Add the path import beside the existing filesystem import:

```js
const path = require('node:path')
```

Replace:

```js
const source = fs.readFileSync('app/src/preload.js', 'utf8')
```

with:

```js
const source = fs.readFileSync(path.join(__dirname, 'preload.js'), 'utf8')
```

Do not change the VM sandbox, security helper, or assertions.

- [ ] **Step 3: Verify focused GREEN from both supported working directories**

Run from `app/`:

```bash
node --test src/preloadApiSecurity.test.js
```

Expected: `12` tests, `12` pass, `0` fail.

Run from the repository root:

```bash
node --test app/src/preloadApiSecurity.test.js
```

Expected: `12` tests, `12` pass, `0` fail.

- [ ] **Step 4: Verify the complete App suite**

Run:

```bash
cd app
npm test
```

Expected: `420` tests, `420` pass, `0` fail. Existing Node module-type warnings may remain visible; report them as pre-existing output noise rather than claiming pristine output.

- [ ] **Step 5: Review and commit only the test file**

Run:

```bash
git diff --check
git diff -- app/src/preloadApiSecurity.test.js
git add app/src/preloadApiSecurity.test.js
git commit -m "test(desktop): make preload harness cwd-independent"
```

Expected: one commit containing only `app/src/preloadApiSecurity.test.js`; runtime directories and pre-existing `.superpowers/sdd/task-*-report.md` modifications remain untouched.
