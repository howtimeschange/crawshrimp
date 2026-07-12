status: DONE

## RED Evidence

- `PYTHONPATH=. python3 -m unittest tests.test_browser_run_binding.BrowserRunBindingTests.test_prepare_task_run_allocates_browser_binding_without_dispatch_side_effects -v`
  - RED before implementation: failed with `AttributeError: module 'core.api_server' has no attribute '_prepare_task_run'`.

## Implementation Summary

- Added `_PreparedTaskRun`, `_prepare_task_run`, `_dispatch_prepared_task_run`, and `_cancel_prepared_task_run` in `core/api_server.py`.
- Kept `_start_task_run(...)` as the compatibility entry point; it now prepares and immediately dispatches.
- Browser Workspace prepare now scans/validates adapter/task, checks the existing active-run conflicts, copies params/runtime options, creates an `awaiting_approval` run row, creates the target, and allocates an exact binding without guard, lease, control, background task, or Adapter execution.
- Dispatch validates the prepared binding against the stored run owner, runtime generation, target id, and target generation before acquiring concurrency, starting the runtime guard, registering run controls, and creating `_run_task_background`.
- Cancel is idempotent for undispatched prepared runs, releases any partial lease/guard, releases the owned binding, closes the prepared target, and marks the existing run terminal through `data_sink.fail_run`.
- Non-browser `_start_task_run` behavior remains prepare-then-dispatch with the existing public response shape.

## File List

- `core/api_server.py`
- `tests/test_browser_run_binding.py`
- `.superpowers/sdd/task-15a-report.md`

## Test Results

- `PYTHONPATH=. python3 -m unittest tests.test_browser_run_binding tests.test_api_task_lifecycle -v`: PASS, 52 tests.
- `PYTHONPATH=. python3 -m unittest tests.test_browser_concurrency tests.test_browser_session_binding tests.test_agent_browser_binding tests.test_agent_approval_screenshot -v`: PASS, 19 tests.
- `git diff --check`: PASS.

## Coverage Notes

- Added lifecycle saga coverage for prepare-only side effects, immediate dispatch, resource transfer, pre-dispatch cancel, stale runtime/target-generation rejection, state-machine errors, prepare cancellation cleanup, and dispatch cancellation through existing concurrency-acquire cancellation coverage.
- Existing lifecycle tests continue to cover non-browser start behavior and runtime update-drain blocking.

## Self Review

- Dispatch is single-use and fail-closed for double dispatch and dispatch-after-cancel.
- Cancel-after-dispatch returns without stealing resources owned by the background cleanup path.
- BrowserBinding/SQLite state remains the durable authority; the prepared handle only carries resource references and exact generation evidence for dispatch validation.
- No approval waiter, decision dispatch, expiry/restart recovery, Renderer change, shell/file tool, target ID exposure, or CDP URL exposure was added.

## Concerns

- None.

## Spec Review Fixes

status: DONE

### RED Evidence

- `PYTHONPATH=. python3 -m unittest tests.test_browser_run_binding.BrowserRunBindingTests.test_prepare_task_run_rejects_duplicate_awaiting_approval_until_cancelled tests.test_browser_run_binding.BrowserRunBindingTests.test_cancel_during_dispatch_lease_acquire_does_not_steal_dispatch_resources tests.test_browser_run_binding.BrowserRunBindingTests.test_prepare_task_run_cancellation_closes_created_target_and_marks_run_error -v`: RED before fix, 3 failures.
  - Duplicate prepared run failed with `AssertionError: HTTPException not raised`.
  - Dispatch/cancel interleaving failed with `AssertionError: 'cancelled' != 'dispatched'`.
  - Repeated prepare cleanup cancellation failed with `AssertionError: True is not false`.

### Fix Summary

- Added SQLite-backed `data_sink.find_active_task_run_conflict(...)` and wired Browser Workspace prepare to reject conflicts in `running`, `pausing`, `paused`, `stopping`, and `awaiting_approval`.
- Linked task-instance runs during prepare so prepared-but-undispatched instance runs are durable conflict authority before Adapter dispatch.
- Held the prepared-run lock through dispatch validation, concurrency acquisition, guard start, run-control registration, and background ownership transfer. A concurrent cancel now waits and then no-ops once dispatch owns resources.
- Moved prepared-run cancellation cleanup into a shared shielded helper and made prepare-allocation failure cleanup use `_await_cleanup_to_completion(...)`.

### Test Results

- `PYTHONPATH=. python3 -m unittest tests.test_browser_run_binding.BrowserRunBindingTests.test_prepare_task_run_rejects_duplicate_awaiting_approval_until_cancelled tests.test_browser_run_binding.BrowserRunBindingTests.test_cancel_during_dispatch_lease_acquire_does_not_steal_dispatch_resources tests.test_browser_run_binding.BrowserRunBindingTests.test_prepare_task_run_cancellation_closes_created_target_and_marks_run_error -v`: PASS, 3 tests.
- `PYTHONPATH=. python3 -m unittest tests.test_browser_run_binding -v`: PASS, 15 tests.
- `PYTHONPATH=. python3 -m unittest tests.test_browser_run_binding tests.test_api_task_lifecycle -v`: PASS, 54 tests.
- `PYTHONPATH=. python3 -m unittest tests.test_browser_concurrency tests.test_browser_session_binding tests.test_agent_browser_binding tests.test_agent_approval_screenshot -v`: PASS, 19 tests.
- `git diff --check`: PASS.

### Concerns

- None.

## Quality Review Fixes

status: DONE

### RED Evidence

- `PYTHONPATH=. python3 -m unittest tests.test_browser_run_binding.BrowserRunBindingTests.test_dispatch_rejects_while_cancel_cleanup_is_in_progress tests.test_browser_run_binding.BrowserRunBindingTests.test_simultaneous_cancel_calls_join_single_cleanup tests.test_browser_run_binding.BrowserRunBindingTests.test_task_schedule_skips_browser_task_awaiting_approval_without_adapter_execution tests.test_browser_run_binding.BrowserRunBindingTests.test_cancel_prepared_task_run_persists_distinct_terminal_statuses -v`: RED before fix, 3 failures and 1 error.
  - Dispatch while cancel cleanup was blocked failed because dispatch did not reject promptly.
  - Simultaneous cancel failed because `data_sink.mark_run_terminal` did not exist and cleanup was not joinable.
  - Browser scheduled execution failed because `_execute_task` ran despite an `awaiting_approval` Browser Workspace run.
  - Distinct terminal status failed because `rejected` persisted as `error`.

### Fix Summary

- Made `_dispatch_prepared_task_run` accept exactly `state == "prepared"` and reject `cancelling`, `cancelled`, `dispatching`, and `dispatched`.
- Added joinable cancellation cleanup on the prepared handle so concurrent cancel callers await one cleanup task, with one target close and one durable terminal update.
- Added `data_sink.mark_run_terminal(...)` for supported terminal states: `error`, `rejected`, `expired`, and `cancelled`; `fail_run(...)` now delegates to it.
- Updated Agent C1 run-status normalization so `rejected` and `expired` are terminal failures alongside `cancelled`.
- Added durable Browser Workspace conflict checks to scheduled task paths so schedules skip while a same browser task is awaiting approval, preserving existing failed-instance/skipped-schedule recording.

### Test Results

- `PYTHONPATH=. python3 -m unittest tests.test_browser_run_binding.BrowserRunBindingTests.test_dispatch_rejects_while_cancel_cleanup_is_in_progress tests.test_browser_run_binding.BrowserRunBindingTests.test_simultaneous_cancel_calls_join_single_cleanup tests.test_browser_run_binding.BrowserRunBindingTests.test_task_schedule_skips_browser_task_awaiting_approval_without_adapter_execution tests.test_browser_run_binding.BrowserRunBindingTests.test_cancel_prepared_task_run_persists_distinct_terminal_statuses -v`: PASS, 4 tests.
- `PYTHONPATH=. python3 -m unittest tests.test_browser_run_binding -v`: PASS, 19 tests.
- `PYTHONPATH=. python3 -m unittest tests.test_browser_run_binding tests.test_api_task_lifecycle -v`: PASS, 58 tests.
- `PYTHONPATH=. python3 -m unittest tests.test_browser_concurrency tests.test_browser_session_binding tests.test_agent_browser_binding tests.test_agent_approval_screenshot tests.test_agent_c1_tools -v`: PASS, 44 tests.
- `git diff --check`: PASS.

### Concerns

- None.
