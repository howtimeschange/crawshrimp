# Task 11 Report: Preallocated Browser Run Binding and Fixed-Two Concurrency

## Scope

- Implemented synchronous Browser Workspace opt-in for task runs before background dispatch.
- Added stable `run_uid`, persisted numeric `run_id`, and `browser_binding_id` on `task_runs`.
- Added fixed global concurrency limit of 2, per-site read/write serialization, and foreground lock support.
- Marked only audited Temu `goods_data` and `activity_data` as `read_safe`.
- Did not implement JSRunner owner rewiring, Screencast, or UI work.

## RED

Command:

```bash
PYTHONPATH=. python3 -m unittest tests.test_browser_run_binding tests.test_browser_concurrency -v
```

Initial result: FAILED as expected.

- `tests.test_browser_run_binding` could not import `BindingAllocationError`.
- `tests.test_browser_concurrency` could not import `core.browser_workspace.concurrency`.

This proved the new tests were covering missing Task 11 behavior rather than already-green code.

## Implementation

- Added `core/browser_workspace/concurrency.py`.
  - `RunConcurrency(global_limit=2)`
  - `BrowserConcurrencyPolicy`
  - `BrowserLockLease`
  - `BrowserConcurrencyBusy`
  - Acquire order is fixed: `global -> site read/write -> foreground`.
  - Release is idempotent and unwinds owned locks in reverse order.
- Extended SQLite `task_runs` with:
  - `run_uid`
  - `browser_binding_id`
- Extended `data_sink.begin_run()` to support `run_uid`, initial status, and binding id.
- Added `data_sink.get_run()` and `data_sink.mark_run_dispatched()`.
- Added `BrowserRuntimeService.allocate_for_run()` and `compensate_failed_allocation()`.
  - Creates a target before binding.
  - Persists binding as `bound`.
  - Marks run dispatched only after binding exists.
  - On failure, marks run `error`, releases only the matching `run_uid` owner, and closes only the owned target.
- Updated `_start_task_run()` for Browser Workspace opt-in tasks:
  - Preallocates `run_uid` and `run_id`.
  - Begins runtime operation under `run_uid`.
  - Allocates target/binding.
  - Acquires concurrency lease.
  - Dispatches background task only after binding is `bound`.
  - Returns `{ok, run_uid, run_id, browser_binding_id}`.
- Kept existing non-opt-in tasks on the legacy background-start path.
  - Boundary: task must declare `browser_workspace: true` or `browser_concurrency` to enter the new Browser Workspace path.

## Script Audit

Audited:

- `adapters/temu/goods-data.js`
- `adapters/temu/activity-data.js`

Evidence:

- No `window.open`.
- No explicit `target=_blank`.
- No download actions.
- No `fetch`, `XMLHttpRequest`, or `sendBeacon` writes.
- Both scripts operate in the bound page context and use DOM clicks, `location.href` navigation within the same target, phase metadata, and CDP click/reload actions.
- Both scripts can change page filters/state in their own tab, so `read_safe` is valid only when each run has a distinct bound target. Same URL is not used as an identity key.

Manifest changes:

- `temu/goods_data`: `browser_concurrency.mode=read_safe`, `site_scope=temu-seller`, `requires_foreground=false`.
- `temu/activity_data`: same policy.
- No other Temu tasks declare `read_safe`; missing metadata remains exclusive in `RunConcurrency`.

## GREEN

Focused:

```bash
PYTHONPATH=. python3 -m unittest tests.test_browser_run_binding tests.test_browser_concurrency -v
```

Result: OK, 9 tests.

Affected lifecycle/manifest:

```bash
PYTHONPATH=. python3 -m unittest tests.test_browser_run_binding tests.test_browser_concurrency tests.test_api_task_lifecycle tests.test_temu_manifest -v
```

Result: OK, 52 tests.

## Full Validation

```bash
PYTHONPATH=. python3 -m unittest discover -s tests -p 'test*.py' -v
```

Result: OK, 671 tests, 1 skipped.

```bash
cd app && npm test
```

Result: OK, 275 tests.

```bash
cd app && npx vite build
```

Result: OK.

```bash
git diff --check
```

Result: OK.

Notes:

- Root `npm test` / root `npm run build` fail because the worktree root has no `package.json`.
- `cd app && npm run build` runs Vite and agent-worker build successfully, then fails in electron-builder after-pack because `app/python-dist/mac-arm64` is missing. This is an environment/package-prerequisite failure; the pure Vite build passed separately.

## Self Review

- Stable run identity no longer depends on latest-run polling.
- Binding is returned only after SQLite binding state is `bound`.
- Same URL can produce separate bindings when target ids differ.
- Active target uniqueness and run-main uniqueness remain enforced by existing SQLite indexes.
- Global concurrency limit rejects the third active run.
- Missing concurrency policy maps to exclusive behavior.
- Read-safe same-site runs can coexist.
- Same-site exclusive/write runs serialize.
- Leases release global/site/foreground locks idempotently on normal completion, cancellation, or exception.
- Pre-dispatch failures compensate only the owned run_uid binding/target/run/operation path.
- Existing non-opt-in tasks continue to return the legacy background-start response.

## Concerns

- Task 12 still needs JSRunner owner/binding rewiring. Until then, background execution receives `__browser_binding_id` but JSRunner still uses the existing tab-selection logic.
- Normal task completion releases the binding and lock but does not close the task tab. Task 11 only required precise target compensation for allocation/dispatch failure.
- `RunConcurrency` uses in-process locks. SQLite remains authority for run/binding identity, but lock state is runtime-local by design for the current backend process.

## Quality Review Fixes

Quality review file: `.superpowers/sdd/task-11-quality-review.md`.

RED command:

```bash
PYTHONPATH=. python3 -m unittest tests.test_browser_concurrency tests.test_browser_run_binding -v
```

Initial result: FAILED as expected.

- Cancelled waiter blocked on site lock leaked the global slot.
- Cancelled waiter blocked on foreground leaked global/site state.
- `allocate_for_run()` left an active binding when `mark_run_dispatched()` failed.
- `_start_task_run()` cancellation during concurrency acquire did not close the owned target.
- `_cleanup_browser_run_resources` did not exist yet.

Fixes:

- `RunConcurrency.acquire()` now catches `BaseException`, unwinds partial acquisitions, and re-raises.
- `BrowserLockLease.release()` now runs release-unwind in a shielded cleanup task and re-raises cancellation after cleanup completes.
- `allocate_for_run()` now tracks inserted binding and releases it with owner `run_uid` before closing the owned target on post-insert failure.
- `_start_task_run()` pre-dispatch saga now catches cancellation/BaseException, marks the run failed, compensates the owned binding/target, releases any lease, ends the runtime operation, and re-raises.
- `_run_task_background()` now uses `_cleanup_browser_run_resources()` so lease, binding, and operation cleanup are all attempted even if cleanup is interrupted by another cancellation.
- Cleanup helpers use `asyncio.get_running_loop().create_task()` so tests or callers patching `asyncio.create_task` for dispatch failure do not disable cleanup.

GREEN quality-focused:

```bash
PYTHONPATH=. python3 -m unittest tests.test_browser_concurrency tests.test_browser_run_binding -v
```

Result: OK, 14 tests.

GREEN affected:

```bash
PYTHONPATH=. python3 -m unittest tests.test_browser_run_binding tests.test_browser_concurrency tests.test_api_task_lifecycle tests.test_temu_manifest -v
```

Result: OK, 57 tests.

Full revalidation after quality fixes:

```bash
PYTHONPATH=. python3 -m unittest discover -s tests -p 'test*.py' -v
```

Result: OK, 676 tests, 1 skipped.

```bash
cd app && npm test
```

Result: OK, 275 tests.

```bash
cd app && npx vite build
```

Result: OK.

```bash
git diff --check
```

Result: OK.

Notes:

- Root `npm test` / root `npm run build` still fail because the worktree root has no `package.json`.
- `cd app && npm run build` still passes Vite and agent-worker build, then fails in electron-builder after-pack because `app/python-dist/mac-arm64` is not present.
- Minor writer fairness remains intentionally unfixed per review guidance.
