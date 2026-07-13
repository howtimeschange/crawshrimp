import asyncio
import unittest

from core.browser_workspace.concurrency import (
    BrowserConcurrencyBusy,
    BrowserConcurrencyPolicy,
    RuntimeForegroundLock,
    RunConcurrency,
)
from core.js_runner import JSRunner


class ForegroundOpRunner(JSRunner):
    def __init__(self, *args, fail_on_mouse=False, cancel_on_mouse=False, **kwargs):
        self.cdp_calls = []
        self.fail_on_mouse = fail_on_mouse
        self.cancel_on_mouse = cancel_on_mouse
        super().__init__(*args, **kwargs)

    async def _cdp_send(self, method, params):
        self.cdp_calls.append((method, params))
        if method == "Input.dispatchMouseEvent" and params.get("type") == "mousePressed":
            if self.cancel_on_mouse:
                raise asyncio.CancelledError()
            if self.fail_on_mouse:
                raise RuntimeError("foreground op failed")
        return {}


class BrowserConcurrencyTests(unittest.IsolatedAsyncioTestCase):
    async def test_global_third_run_is_rejected_and_release_frees_slot(self):
        concurrency = RunConcurrency(global_limit=2)
        first = await concurrency.acquire(
            {"binding_id": "bb_1", "run_uid": "run_1", "site_scope": "site-a"},
            BrowserConcurrencyPolicy(mode="read_safe", site_scope="site-a"),
        )
        second = await concurrency.acquire(
            {"binding_id": "bb_2", "run_uid": "run_2", "site_scope": "site-b"},
            BrowserConcurrencyPolicy(mode="read_safe", site_scope="site-b"),
        )

        with self.assertRaises(BrowserConcurrencyBusy):
            await concurrency.acquire(
                {"binding_id": "bb_3", "run_uid": "run_3", "site_scope": "site-c"},
                BrowserConcurrencyPolicy(mode="read_safe", site_scope="site-c"),
            )

        await first.release()
        third = await concurrency.acquire(
            {"binding_id": "bb_3", "run_uid": "run_3", "site_scope": "site-c"},
            BrowserConcurrencyPolicy(mode="read_safe", site_scope="site-c"),
        )
        await second.release()
        await third.release()

    async def test_missing_policy_defaults_to_exclusive_and_same_site_writes_serialize(self):
        concurrency = RunConcurrency(global_limit=2)
        first = await concurrency.acquire(
            {"binding_id": "bb_1", "run_uid": "run_1", "site_scope": "temu-seller"},
            None,
        )
        waiter_started = asyncio.Event()
        waiter_acquired = asyncio.Event()

        async def wait_for_same_site_write():
            waiter_started.set()
            lease = await concurrency.acquire(
                {"binding_id": "bb_2", "run_uid": "run_2", "site_scope": "temu-seller"},
                BrowserConcurrencyPolicy(mode="exclusive", site_scope="temu-seller"),
            )
            waiter_acquired.set()
            await lease.release()

        task = asyncio.create_task(wait_for_same_site_write())
        await waiter_started.wait()
        await asyncio.sleep(0.05)
        self.assertFalse(waiter_acquired.is_set())

        await first.release()
        await asyncio.wait_for(waiter_acquired.wait(), timeout=1)
        await task

    async def test_read_safe_same_site_tasks_can_coexist(self):
        concurrency = RunConcurrency(global_limit=2)
        first = await concurrency.acquire(
            {"binding_id": "bb_1", "run_uid": "run_1", "site_scope": "temu-seller"},
            BrowserConcurrencyPolicy(mode="read_safe", site_scope="temu-seller"),
        )
        second = await concurrency.acquire(
            {"binding_id": "bb_2", "run_uid": "run_2", "site_scope": "temu-seller"},
            BrowserConcurrencyPolicy(mode="read_safe", site_scope="temu-seller"),
        )

        self.assertEqual(concurrency.active_count, 2)
        await first.release()
        await second.release()

    async def test_exception_or_cancel_release_all_owned_locks_once(self):
        concurrency = RunConcurrency(global_limit=2)
        lease = await concurrency.acquire(
            {"binding_id": "bb_1", "run_uid": "run_1", "site_scope": "temu-seller"},
            BrowserConcurrencyPolicy(mode="exclusive", site_scope="temu-seller", requires_foreground=True),
        )

        await lease.release()
        await lease.release()

        self.assertEqual(concurrency.active_count, 0)
        next_lease = await concurrency.acquire(
            {"binding_id": "bb_2", "run_uid": "run_2", "site_scope": "temu-seller"},
            BrowserConcurrencyPolicy(mode="exclusive", site_scope="temu-seller", requires_foreground=True),
        )
        await next_lease.release()

    async def test_cancelled_waiter_blocked_on_site_lock_releases_global_slot(self):
        concurrency = RunConcurrency(global_limit=2)
        first = await concurrency.acquire(
            {"binding_id": "bb_1", "run_uid": "run_1", "site_scope": "temu-seller"},
            BrowserConcurrencyPolicy(mode="exclusive", site_scope="temu-seller"),
        )

        waiter = asyncio.create_task(concurrency.acquire(
            {"binding_id": "bb_2", "run_uid": "run_2", "site_scope": "temu-seller"},
            BrowserConcurrencyPolicy(mode="exclusive", site_scope="temu-seller"),
        ))
        await asyncio.sleep(0.05)
        self.assertEqual(concurrency.active_count, 1)

        waiter.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await waiter
        self.assertEqual(concurrency.active_count, 1)

        await first.release()
        self.assertEqual(concurrency.active_count, 0)
        next_lease = await concurrency.acquire(
            {"binding_id": "bb_3", "run_uid": "run_3", "site_scope": "temu-seller"},
            BrowserConcurrencyPolicy(mode="exclusive", site_scope="temu-seller"),
        )
        await next_lease.release()

    async def test_site_lock_waiter_does_not_hold_global_slot(self):
        concurrency = RunConcurrency(global_limit=2)
        first = await concurrency.acquire(
            {"binding_id": "bb_1", "run_uid": "run_1", "site_scope": "temu-seller"},
            BrowserConcurrencyPolicy(mode="exclusive", site_scope="temu-seller"),
        )
        same_site_waiting = asyncio.Event()

        async def wait_for_same_site():
            same_site_waiting.set()
            lease = await concurrency.acquire(
                {"binding_id": "bb_2", "run_uid": "run_2", "site_scope": "temu-seller"},
                BrowserConcurrencyPolicy(mode="exclusive", site_scope="temu-seller"),
            )
            await lease.release()

        waiter = asyncio.create_task(wait_for_same_site())
        await same_site_waiting.wait()
        await asyncio.sleep(0.05)

        self.assertEqual(concurrency.active_count, 1)
        other_site = await concurrency.acquire(
            {"binding_id": "bb_3", "run_uid": "run_3", "site_scope": "amazon-seller"},
            BrowserConcurrencyPolicy(mode="read_safe", site_scope="amazon-seller"),
        )

        await other_site.release()
        await first.release()
        await asyncio.wait_for(waiter, timeout=1)

    async def test_cancelled_waiter_blocked_on_foreground_releases_global_and_site(self):
        concurrency = RunConcurrency(global_limit=2)
        first = await concurrency.acquire(
            {"binding_id": "bb_1", "run_uid": "run_1", "site_scope": "temu-seller"},
            BrowserConcurrencyPolicy(mode="read_safe", site_scope="temu-seller", requires_foreground=True),
        )

        waiter = asyncio.create_task(concurrency.acquire(
            {"binding_id": "bb_2", "run_uid": "run_2", "site_scope": "temu-seller"},
            BrowserConcurrencyPolicy(mode="read_safe", site_scope="temu-seller", requires_foreground=True),
        ))
        for _ in range(50):
            if concurrency.active_count == 2:
                break
            await asyncio.sleep(0.01)
        self.assertEqual(concurrency.active_count, 2)

        waiter.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await waiter
        self.assertEqual(concurrency.active_count, 1)

        await first.release()
        self.assertEqual(concurrency.active_count, 0)
        next_lease = await concurrency.acquire(
            {"binding_id": "bb_3", "run_uid": "run_3", "site_scope": "temu-seller"},
            BrowserConcurrencyPolicy(mode="exclusive", site_scope="temu-seller", requires_foreground=True),
        )
        await next_lease.release()

    async def test_lock_acquire_order_is_site_global_foreground(self):
        concurrency = RunConcurrency(global_limit=2)
        lease = await concurrency.acquire(
            {"binding_id": "bb_1", "run_uid": "run_1", "site_scope": "temu-seller"},
            BrowserConcurrencyPolicy(mode="exclusive", site_scope="temu-seller", requires_foreground=True),
        )

        self.assertEqual(lease.acquire_order, ["site:temu-seller:write", "global", "foreground"])
        await lease.release()

    async def test_run_level_foreground_lease_allows_same_owner_jsrunner_without_deadlock(self):
        concurrency = RunConcurrency(global_limit=2)
        lease = await concurrency.acquire(
            {"binding_id": "bb_1", "run_uid": "run_1", "site_scope": "temu-seller"},
            BrowserConcurrencyPolicy(mode="exclusive", site_scope="temu-seller", requires_foreground=True),
        )
        runner = ForegroundOpRunner(
            "ws://target-a",
            tab_id="target-a",
            binding_id="bb_1",
            foreground_lock=concurrency.foreground_lock,
            foreground_owner="run_1",
        )
        try:
            await asyncio.wait_for(runner.cdp_mouse_click(1, 2, delay_ms=0), timeout=1)
        finally:
            await lease.release()

        self.assertEqual(runner.cdp_calls[0], ("Page.bringToFront", {}))
        next_lease = await concurrency.acquire(
            {"binding_id": "bb_2", "run_uid": "run_2", "site_scope": "temu-seller"},
            BrowserConcurrencyPolicy(mode="exclusive", site_scope="temu-seller", requires_foreground=True),
        )
        await next_lease.release()

    async def test_foreground_lock_is_owner_reentrant_and_blocks_other_owners_until_depth_zero(self):
        lock = RuntimeForegroundLock()
        await lock.acquire("run_1")
        await lock.acquire("run_1")
        other_acquired = asyncio.Event()

        async def acquire_other():
            await lock.acquire("run_2")
            other_acquired.set()
            lock.release("run_2")

        waiter = asyncio.create_task(acquire_other())
        await asyncio.sleep(0.05)
        self.assertFalse(other_acquired.is_set())

        lock.release("run_1")
        await asyncio.sleep(0.05)
        self.assertFalse(other_acquired.is_set())

        with self.assertRaises(RuntimeError):
            lock.release("wrong_owner")

        lock.release("run_1")
        await asyncio.wait_for(other_acquired.wait(), timeout=1)
        await waiter

    async def test_nested_foreground_jsrunner_error_and_cancel_release_same_owner_depth(self):
        concurrency = RunConcurrency(global_limit=2)
        lease = await concurrency.acquire(
            {"binding_id": "bb_1", "run_uid": "run_1", "site_scope": "temu-seller"},
            BrowserConcurrencyPolicy(mode="exclusive", site_scope="temu-seller", requires_foreground=True),
        )
        try:
            error_runner = ForegroundOpRunner(
                "ws://target-a",
                tab_id="target-a",
                binding_id="bb_1",
                foreground_lock=concurrency.foreground_lock,
                foreground_owner="run_1",
                fail_on_mouse=True,
            )
            with self.assertRaises(RuntimeError):
                await error_runner.cdp_mouse_click(1, 2, delay_ms=0)

            cancel_runner = ForegroundOpRunner(
                "ws://target-a",
                tab_id="target-a",
                binding_id="bb_1",
                foreground_lock=concurrency.foreground_lock,
                foreground_owner="run_1",
                cancel_on_mouse=True,
            )
            with self.assertRaises(asyncio.CancelledError):
                await cancel_runner.cdp_mouse_click(1, 2, delay_ms=0)
        finally:
            await lease.release()

        next_lease = await asyncio.wait_for(concurrency.acquire(
            {"binding_id": "bb_2", "run_uid": "run_2", "site_scope": "temu-seller"},
            BrowserConcurrencyPolicy(mode="exclusive", site_scope="temu-seller", requires_foreground=True),
        ), timeout=1)
        await next_lease.release()


if __name__ == "__main__":
    unittest.main()
