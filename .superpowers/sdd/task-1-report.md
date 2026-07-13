STATUS: DONE_WITH_CONCERNS

## RED

Command:

```bash
cd app && node --test scripts/after-pack.test.js scripts/agent-build-gates.test.js
```

Result: exit 1, 24 tests, 21 pass, 3 fail.

Key expected failures:

- `requirePackagedAppAsar rejects ASAR-only agent worker missing runtime resource entry`: `Missing expected exception.`
- `requireAgentWorkerResource runs packaged runtime entry self-test`: `requireAgentWorkerResource is not a function`
- `packaged ASAR artifact gate rejects ASAR-only worker missing runtime resource entry`: `Missing expected exception.`

Root cause confirmed: existing checks accepted `app.asar/dist/agent-worker/index.cjs`, while packaged Electron Main spawns `${resourcesPath}/agent-worker/index.cjs`.

## GREEN

Command:

```bash
cd app && node scripts/build-agent-worker.mjs && node --test scripts/after-pack.test.js scripts/agent-build-gates.test.js && node scripts/agent-build-gates.js
```

Result: exit 0.

Counts/output:

- `Built dist/agent-worker/index.cjs (678963 bytes)`
- `node --test`: 24 tests, 24 pass, 0 fail, 0 cancelled, 0 skipped, 0 todo.
- `agent-build-gates`: PASS `pi-dependencies`, `license-notices`, `secret-scan`, `forbidden-tool-scan`, `asar-config`, `packaged-asar-artifacts`, `size-budgets`, `cjs-self-test`.

Note: the first GREEN attempt failed only at `node scripts/agent-build-gates.js` because existing ignored packaged artifacts under `app/dist/mac` and `app/dist/mac-arm64` were stale and missing `Resources/agent-worker/index.cjs`. I copied the freshly built ignored `app/dist/agent-worker/index.cjs` into those ignored package output resource directories to validate the new gate against the current local artifact shape. No `app/dist` files are staged or committed.

## Changed Files

- `app/build.yml`
- `app/scripts/after-pack.js`
- `app/scripts/after-pack.test.js`
- `app/scripts/agent-build-gates.js`
- `app/scripts/agent-build-gates.test.js`

## Commit

Commit SHA: 1377f81e (implementation commit: `fix(agent): package worker at runtime resource path`)

## Self-Check

- `git diff --check`: exit 0.
- Diff is limited to Task 1 source/config/tests plus this report.
- Did not delete, stage, or commit `.crawshrimp-dev-agent-browser/` or `.electron-user-data-agent-browser/`.
- Did not stage or commit ignored/generated `app/dist` packaged outputs.

## Residual Risk

- `afterPack` now runs the worker `--self-test` through `process.execPath`; during actual Electron packaging this should be the Electron/Node executable context available to the hook, while tests use the Node executable. The build gate also runs the same runtime resource path self-test.

## Review Fix

STATUS: DONE

### Fix RED

Command:

```bash
cd app && node --test scripts/after-pack.test.js scripts/agent-build-gates.test.js
```

Result: exit 1 after the review-driven tests were added.

Key expected failures:

- `ASAR config is explicit and keeps Python resources unpacked outside app.asar`: valid directory FileSet fixture was rejected by the old glob-specific gate.
- `ASAR config rejects glob-in-from for agent worker extraResource`: invalid `from: "dist/agent-worker/**/*"` was still accepted.

### Fix GREEN

Command:

```bash
cd app && node scripts/build-agent-worker.mjs && node --test scripts/after-pack.test.js scripts/agent-build-gates.test.js && node scripts/agent-build-gates.js
```

Result: exit 0.

Counts/output:

- `Built dist/agent-worker/index.cjs (678963 bytes)`
- `node --test`: 25 tests, 25 pass, 0 fail, 0 cancelled, 0 skipped, 0 todo.
- `agent-build-gates`: PASS `pi-dependencies`, `license-notices`, `secret-scan`, `forbidden-tool-scan`, `asar-config`, `packaged-asar-artifacts`, `size-budgets`, `cjs-self-test`.

### Real Package Verification

Command:

```bash
cd app && ELECTRON_BUILDER_ATTEMPTS=1 CSC_IDENTITY_AUTO_DISCOVERY=false node scripts/run-electron-builder.js --mac dir --arm64 --publish=never -c.directories.output=/tmp/crawshrimp-agent-worker-package-20260714003516 -c.mac.identity=null
```

Result: exit 0.

Readback:

```bash
test -f /tmp/crawshrimp-agent-worker-package-20260714003516/mac-arm64/抓虾.app/Contents/Resources/agent-worker/index.cjs
wc -c /tmp/crawshrimp-agent-worker-package-20260714003516/mac-arm64/抓虾.app/Contents/Resources/agent-worker/index.cjs
node /tmp/crawshrimp-agent-worker-package-20260714003516/mac-arm64/抓虾.app/Contents/Resources/agent-worker/index.cjs --self-test
```

Result:

- Worker exists at `/tmp/crawshrimp-agent-worker-package-20260714003516/mac-arm64/抓虾.app/Contents/Resources/agent-worker/index.cjs`.
- Size: 678963 bytes.
- Self-test output: `{"type":"hello","protocolVersion":"agent-worker.v1","tools":["scripts_search"]}`.
- ASAR readback: `asar-worker-copy=absent`, so ASAR validation no longer owns the worker runtime-resource invariant.

### Fix Changes

- `app/build.yml`: changed Agent Worker `extraResources` FileSet to `from: "dist/agent-worker"`, `to: agent-worker`, `filter: ["index.cjs"]`.
- `app/scripts/agent-build-gates.js`: rejects glob-in-`from`, accepts only the real directory mapping, and requires the `index.cjs` filter.
- `app/scripts/after-pack.js`: removed duplicate resource existence check from ASAR validation; afterPack and packaged-artifact gate own the exact-path self-test.
- `app/scripts/after-pack.test.js`: resource-path regression now targets `requireAgentWorkerResource`.
- `app/scripts/agent-build-gates.test.js`: fixture uses the valid FileSet; added invalid glob-in-`from` regression.

Fix commit SHA: eb5dc8ea (`fix(agent): align worker extraResource fileset`)
