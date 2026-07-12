from __future__ import annotations

import asyncio
from dataclasses import dataclass
from typing import Any


class RuntimeForegroundLock:
    def __init__(self) -> None:
        self._condition = asyncio.Condition()
        self._owner: str = ""
        self._depth = 0

    async def acquire(self, owner: str = "") -> None:
        owner_label = str(owner or "legacy-browser-session").strip() or "legacy-browser-session"
        async with self._condition:
            while self._owner and self._owner != owner_label:
                await self._condition.wait()
            self._owner = owner_label
            self._depth += 1

    def release(self, owner: str = "") -> None:
        owner_label = str(owner or "legacy-browser-session").strip() or "legacy-browser-session"
        if self._depth <= 0 or self._owner != owner_label:
            raise RuntimeError("foreground lock owner mismatch")
        self._depth -= 1
        if self._depth == 0:
            self._owner = ""
            condition = self._condition
            async def notify_waiters() -> None:
                async with condition:
                    condition.notify_all()
            asyncio.get_running_loop().create_task(notify_waiters())


_RUNTIME_FOREGROUND_LOCK = RuntimeForegroundLock()


def runtime_foreground_lock() -> RuntimeForegroundLock:
    return _RUNTIME_FOREGROUND_LOCK


class BrowserConcurrencyError(RuntimeError):
    code = "browser_concurrency_error"


class BrowserConcurrencyBusy(BrowserConcurrencyError):
    code = "browser_concurrency_busy"


@dataclass(frozen=True)
class BrowserConcurrencyPolicy:
    mode: str = "exclusive"
    site_scope: str = ""
    requires_foreground: bool = False

    @classmethod
    def from_manifest(cls, value: Any, fallback_site_scope: str = "") -> "BrowserConcurrencyPolicy":
        if not isinstance(value, dict):
            return cls(site_scope=fallback_site_scope)
        mode = str(value.get("mode") or "exclusive").strip() or "exclusive"
        if mode != "read_safe":
            mode = "exclusive"
        return cls(
            mode=mode,
            site_scope=str(value.get("site_scope") or fallback_site_scope or "").strip(),
            requires_foreground=bool(value.get("requires_foreground")),
        )


class _SiteReadWriteLock:
    def __init__(self) -> None:
        self._condition = asyncio.Condition()
        self._readers = 0
        self._writer = False

    async def acquire_read(self) -> None:
        async with self._condition:
            while self._writer:
                await self._condition.wait()
            self._readers += 1

    async def release_read(self) -> None:
        async with self._condition:
            if self._readers > 0:
                self._readers -= 1
            if self._readers == 0:
                self._condition.notify_all()

    async def acquire_write(self) -> None:
        async with self._condition:
            while self._writer or self._readers:
                await self._condition.wait()
            self._writer = True

    async def release_write(self) -> None:
        async with self._condition:
            self._writer = False
            self._condition.notify_all()


class BrowserLockLease:
    def __init__(self, concurrency: "RunConcurrency", run_uid: str, releases: list[tuple[str, Any]], acquire_order: list[str]):
        self._concurrency = concurrency
        self.run_uid = run_uid
        self._releases = releases
        self.acquire_order = acquire_order
        self._released = False

    async def release(self) -> None:
        if self._released:
            return
        self._released = True
        cleanup_task = asyncio.get_running_loop().create_task(self._release_all())
        cancelled = False
        while not cleanup_task.done():
            try:
                await asyncio.shield(cleanup_task)
            except asyncio.CancelledError:
                cancelled = True
        if cancelled:
            raise asyncio.CancelledError()

    async def _release_all(self) -> None:
        while self._releases:
            kind, lock = self._releases.pop()
            try:
                if kind == "global":
                    await self._concurrency._release_global()
                elif kind == "site_read":
                    await lock.release_read()
                elif kind == "site_write":
                    await lock.release_write()
                elif kind == "foreground":
                    foreground_lock, owner = lock
                    try:
                        foreground_lock.release(owner)
                    except TypeError:
                        foreground_lock.release()
            except BaseException:
                continue


class RunConcurrency:
    def __init__(self, global_limit: int = 2, foreground_lock: Any | None = None):
        self.global_limit = int(global_limit)
        self._global_guard = asyncio.Lock()
        self._active_count = 0
        self._site_locks: dict[str, _SiteReadWriteLock] = {}
        self._foreground_lock = foreground_lock or runtime_foreground_lock()

    @property
    def active_count(self) -> int:
        return self._active_count

    @property
    def foreground_lock(self) -> Any:
        return self._foreground_lock

    async def acquire(self, binding: dict[str, Any] | Any, manifest_policy: BrowserConcurrencyPolicy | dict | None) -> BrowserLockLease:
        run_uid = self._field(binding, "run_uid")
        fallback_site = self._field(binding, "site_scope")
        policy = manifest_policy if isinstance(manifest_policy, BrowserConcurrencyPolicy) else BrowserConcurrencyPolicy.from_manifest(manifest_policy, fallback_site)
        site_scope = policy.site_scope or fallback_site or "default"
        releases: list[tuple[str, Any]] = []
        acquire_order: list[str] = []
        try:
            await self._acquire_global()
            releases.append(("global", None))
            acquire_order.append("global")

            site_lock = self._site_locks.setdefault(site_scope, _SiteReadWriteLock())
            if policy.mode == "read_safe":
                await site_lock.acquire_read()
                releases.append(("site_read", site_lock))
                acquire_order.append(f"site:{site_scope}:read")
            else:
                await site_lock.acquire_write()
                releases.append(("site_write", site_lock))
                acquire_order.append(f"site:{site_scope}:write")

            if policy.requires_foreground:
                try:
                    await self._foreground_lock.acquire(run_uid)
                except TypeError:
                    await self._foreground_lock.acquire()
                releases.append(("foreground", (self._foreground_lock, run_uid)))
                acquire_order.append("foreground")

            return BrowserLockLease(self, run_uid, releases, acquire_order)
        except BaseException:
            lease = BrowserLockLease(self, run_uid, releases, acquire_order)
            await lease.release()
            raise

    async def _acquire_global(self) -> None:
        async with self._global_guard:
            if self._active_count >= self.global_limit:
                raise BrowserConcurrencyBusy("browser workspace global concurrency limit reached")
            self._active_count += 1

    async def _release_global(self) -> None:
        async with self._global_guard:
            if self._active_count > 0:
                self._active_count -= 1

    @staticmethod
    def _field(binding: dict[str, Any] | Any, name: str) -> str:
        if isinstance(binding, dict):
            return str(binding.get(name) or "").strip()
        return str(getattr(binding, name, "") or "").strip()
