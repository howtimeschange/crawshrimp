import asyncio
import unittest

from core.browser_workspace.concurrency import (
    BrowserConcurrencyBusy,
    BrowserConcurrencyPolicy,
    RunConcurrency,
)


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
            BrowserConcurrencyPolicy(mode="exclusive", site_scope="temu-seller"),
        )
        await next_lease.release()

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

    async def test_lock_acquire_order_is_global_site_foreground(self):
        concurrency = RunConcurrency(global_limit=2)
        lease = await concurrency.acquire(
            {"binding_id": "bb_1", "run_uid": "run_1", "site_scope": "temu-seller"},
            BrowserConcurrencyPolicy(mode="exclusive", site_scope="temu-seller", requires_foreground=True),
        )

        self.assertEqual(lease.acquire_order, ["global", "site:temu-seller:write", "foreground"])
        await lease.release()


if __name__ == "__main__":
    unittest.main()
