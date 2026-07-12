from __future__ import annotations

import hashlib
import asyncio
import os
import subprocess
import sqlite3
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlparse

from core import data_sink, runtime_paths
from core.browser_workspace.models import BrowserBindingRequest, ManagedRuntimeIdentity
from core.browser_workspace.store import ACTIVE_STATES, BrowserBindingStore


class BrowserWorkspaceError(RuntimeError):
    code = "browser_workspace_error"


class InvalidRuntimeIdentity(BrowserWorkspaceError):
    code = "invalid_runtime_identity"


class RuntimeNotReady(BrowserWorkspaceError):
    code = "runtime_not_ready"


class BindingNotFound(BrowserWorkspaceError):
    code = "binding_not_found"


class TargetAlreadyBound(BrowserWorkspaceError):
    code = "target_already_bound"


class RunAlreadyBound(BrowserWorkspaceError):
    code = "run_already_bound"


class BindingNotOwned(BrowserWorkspaceError):
    code = "binding_not_owned"


class BindingNotActive(BrowserWorkspaceError):
    code = "binding_not_active"


class BindingStaleGeneration(BrowserWorkspaceError):
    code = "binding_stale_generation"


class BrowserBindingIntegrityConflict(BrowserWorkspaceError):
    code = "browser_binding_integrity_conflict"


class BindingAllocationError(BrowserWorkspaceError):
    code = "binding_allocation_error"


@dataclass(frozen=True)
class BrowserBinding:
    binding_id: str
    runtime_id: str
    runtime_generation: str
    target_id: str
    target_generation: int
    run_uid: str
    instance_uid: str
    adapter_id: str
    task_id: str
    site_scope: str
    state: str
    lease_epoch: int
    url: str
    title: str
    main: bool

    @classmethod
    def from_row(cls, row: dict) -> "BrowserBinding":
        return cls(
            binding_id=row["binding_id"],
            runtime_id=row["runtime_id"],
            runtime_generation=row["runtime_generation"],
            target_id=row["target_id"],
            target_generation=int(row["target_generation"]),
            run_uid=row["run_uid"],
            instance_uid=row["instance_uid"],
            adapter_id=row["adapter_id"],
            task_id=row["task_id"],
            site_scope=row["site_scope"],
            state=row["state"],
            lease_epoch=int(row["lease_epoch"]),
            url=row.get("url") or "",
            title=row.get("title") or "",
            main=bool(row.get("is_main")),
        )


class ProcessIdentityVerifier:
    def verify(self, identity: ManagedRuntimeIdentity) -> None:
        pid = int(identity.pid or 0)
        try:
            os.kill(pid, 0)
        except OSError as exc:
            raise InvalidRuntimeIdentity("managed browser PID is not alive") from exc

        command_line = self._read_command_line(pid)
        if not command_line:
            raise InvalidRuntimeIdentity("managed browser command line cannot be verified")
        normalized_command = command_line.replace("\\", "/")
        normalized_profile = str(Path(identity.profile_path).resolve(strict=True)).replace("\\", "/")
        if "--remote-debugging-port=9222" not in normalized_command:
            raise InvalidRuntimeIdentity("managed browser command line does not match CDP port 9222")
        if f"--user-data-dir={normalized_profile}" not in normalized_command:
            raise InvalidRuntimeIdentity("managed browser command line does not match profile path")

    @staticmethod
    def _read_command_line(pid: int) -> str:
        try:
            if os.name == "nt":
                output = subprocess.check_output(
                    [
                        "powershell.exe",
                        "-NoProfile",
                        "-Command",
                        f"(Get-CimInstance Win32_Process -Filter \"ProcessId={pid}\").CommandLine",
                    ],
                    text=True,
                    timeout=2.5,
                    stderr=subprocess.DEVNULL,
                )
                return str(output or "").strip()
            return subprocess.check_output(
                ["ps", "-p", str(pid), "-o", "command="],
                text=True,
                timeout=2.5,
                stderr=subprocess.DEVNULL,
            ).strip()
        except Exception:
            return ""


class BrowserRuntimeService:
    def __init__(self, store: BrowserBindingStore | None = None, process_verifier=None):
        self.store = store or BrowserBindingStore()
        self.process_verifier = process_verifier or (lambda identity: ProcessIdentityVerifier().verify(identity))

    def ensure_runtime(self, identity: ManagedRuntimeIdentity) -> dict:
        self._validate_identity(identity, self.process_verifier)
        return self.store.upsert_runtime(identity, self.identity_hash(identity))

    def allocate_binding(self, request: BrowserBindingRequest) -> BrowserBinding:
        runtime = self.store.get_runtime(request.runtime_id)
        if not runtime or runtime["runtime_generation"] != request.runtime_generation:
            raise RuntimeNotReady("Managed browser runtime is not ready for this generation")
        if request.main and self.store.active_main_for_run(request.run_uid):
            raise RunAlreadyBound("run_uid already has an active main browser binding")
        try:
            return BrowserBinding.from_row(self.store.insert_binding(request))
        except sqlite3.IntegrityError as exc:
            raise self._binding_integrity_error(exc) from exc

    def allocate_binding_request(
        self,
        *,
        run_uid: str,
        target_id: str,
        adapter_id: str,
        task_id: str,
        site_scope: str = "",
        owner: str = "",
        runtime_id: str = "",
        runtime_generation: str = "",
        instance_uid: str = "",
        url: str = "",
        title: str = "",
        main: bool = True,
    ) -> BrowserBinding:
        runtime = self.store.get_active_runtime()
        if not runtime:
            raise RuntimeNotReady("Managed browser runtime is not ready")
        return self.allocate_binding(BrowserBindingRequest(
            runtime_id=runtime_id or runtime["runtime_id"],
            runtime_generation=runtime_generation or runtime["runtime_generation"],
            target_id=target_id,
            run_uid=run_uid,
            instance_uid=instance_uid,
            adapter_id=adapter_id,
            task_id=task_id,
            site_scope=site_scope,
            url=url,
            title=title,
            main=main,
            owner=owner or run_uid,
        ))

    async def allocate_for_run(
        self,
        *,
        run_uid: str,
        run_id: int,
        adapter_id: str,
        task_id: str,
        entry_url: str,
        site_scope: str = "",
        instance_uid: str = "",
        create_target=None,
        close_target=None,
    ) -> BrowserBinding:
        target_id = ""
        binding: BrowserBinding | None = None
        try:
            runtime = self.store.get_active_runtime()
            if not runtime:
                raise RuntimeNotReady("Managed browser runtime is not ready")
            if create_target is None:
                from core.api_server import _create_browser_workspace_target
                create_target = _create_browser_workspace_target
            target = await create_target(entry_url or "about:blank")
            target_id = str((target or {}).get("id") or "").strip()
            if not target_id:
                raise BindingAllocationError("created browser target did not return an id")
            binding = self.allocate_binding(BrowserBindingRequest(
                runtime_id=runtime["runtime_id"],
                runtime_generation=runtime["runtime_generation"],
                target_id=target_id,
                run_uid=run_uid,
                instance_uid=instance_uid,
                adapter_id=adapter_id,
                task_id=task_id,
                site_scope=site_scope,
                url=str((target or {}).get("url") or entry_url or ""),
                title=str((target or {}).get("title") or ""),
                main=True,
                owner=run_uid,
            ))
            data_sink.mark_run_dispatched(run_id, binding.binding_id)
            return binding
        except BaseException as exc:
            data_sink.fail_run(run_id, str(exc))
            if binding is not None:
                try:
                    self.release_binding(binding.binding_id, run_uid)
                except BrowserWorkspaceError:
                    pass
            if target_id and close_target is not None:
                await close_target(target_id)
            if isinstance(exc, asyncio.CancelledError):
                raise
            raise BindingAllocationError(str(exc)) from exc

    async def compensate_failed_allocation(self, run_uid: str, close_target=None) -> None:
        row = self.store.active_main_for_run(run_uid)
        if not row:
            return
        target_id = str(row.get("target_id") or "").strip()
        try:
            self.release_binding(row["binding_id"], run_uid)
        finally:
            if target_id and close_target is not None:
                await close_target(target_id)

    def get(self, binding_id: str) -> BrowserBinding:
        row = self.store.get_binding(binding_id)
        if not row:
            raise BindingNotFound("browser binding not found")
        return BrowserBinding.from_row(row)

    def get_public_binding(self, binding_id: str) -> dict:
        row = self.store.get_binding(binding_id)
        if not row:
            raise BindingNotFound("browser binding not found")
        return self.store.row_to_public(row)

    def media_bootstrap(self, binding_id: str) -> dict:
        binding = self.store.get_binding(binding_id)
        if not binding:
            raise BindingNotFound("browser binding not found")
        if binding["state"] == "invalid":
            raise BindingStaleGeneration("browser binding is not in the active runtime generation")
        if binding["state"] not in ACTIVE_STATES:
            raise BindingNotActive("browser binding is not active")
        runtime = self.store.get_runtime(binding["runtime_id"])
        if not runtime or runtime["status"] != "active" or runtime["runtime_generation"] != binding["runtime_generation"]:
            raise BindingStaleGeneration("browser binding is not in the active runtime generation")
        row = self.store.get_binding_with_runtime(binding_id)
        if not row:
            raise BindingStaleGeneration("browser binding is not in the active runtime generation")
        return self.store.row_to_private_bootstrap(row)

    def release_binding(self, binding_id: str, owner: str) -> BrowserBinding:
        row = self.store.release_binding(binding_id, owner)
        if not row:
            raise BindingNotFound("browser binding not found")
        if row.get("owner_mismatch"):
            raise BindingNotOwned("browser binding owner mismatch")
        return BrowserBinding.from_row(row)

    def invalidate_generation(self, runtime_id: str, old_generation: str) -> int:
        return self.store.invalidate_generation(runtime_id, old_generation)

    def validate_binding_target(self, binding_id: str, target_id: str, target_generation: int) -> bool:
        return self.store.validate_binding_target(binding_id, target_id, target_generation)

    def validate_owned_target(self, binding_id: str, target_id: str, target_generation: int) -> bool:
        return self.store.validate_owned_target(binding_id, target_id, target_generation)

    def register_child_target(self, binding_id: str, target_id: str, kind: str) -> dict:
        if not binding_id:
            raise BindingNotFound("browser binding not found")
        return self.store.register_child_target(binding_id, target_id, kind)

    def list_children(self, binding_id: str) -> list[dict]:
        if not binding_id:
            return []
        return self.store.list_children(binding_id)

    def claim_for_close(self, binding_id: str, target_id: str) -> bool:
        if not binding_id:
            return False
        return self.store.claim_for_close(binding_id, target_id)

    def mark_closed(self, binding_id: str, target_id: str) -> None:
        if binding_id and target_id:
            self.store.mark_closed(binding_id, target_id)

    @staticmethod
    def identity_hash(identity: ManagedRuntimeIdentity) -> str:
        material = "|".join([
            identity.runtime_id,
            identity.profile_id,
            identity.runtime_generation,
            str(identity.pid),
            identity.profile_path,
            str(identity.port),
            identity.cdp_base_url,
            identity.browser_ws_url,
            "1" if identity.managed else "0",
        ])
        return hashlib.sha256(material.encode("utf-8")).hexdigest()

    @staticmethod
    def _binding_integrity_error(exc: sqlite3.IntegrityError) -> BrowserWorkspaceError:
        message = str(exc)
        if "browser_bindings.run_uid" in message or "uq_active_browser_run_main" in message:
            return RunAlreadyBound("run_uid already has an active main browser binding")
        if (
            "browser_bindings.runtime_id" in message
            and "browser_bindings.runtime_generation" in message
            and "browser_bindings.target_id" in message
        ) or "uq_active_browser_target" in message:
            return TargetAlreadyBound("target already has an active browser binding")
        return BrowserBindingIntegrityConflict(f"browser binding integrity conflict: {message}")

    @classmethod
    def _validate_identity(cls, identity: ManagedRuntimeIdentity, process_verifier) -> None:
        cdp = urlparse(identity.cdp_base_url)
        browser_ws = urlparse(identity.browser_ws_url)
        if not identity.managed:
            raise InvalidRuntimeIdentity("9222 is not owned by the managed browser process")
        if int(identity.pid or 0) <= 0:
            raise InvalidRuntimeIdentity("managed browser PID is required")
        if int(identity.port or 0) != 9222:
            raise InvalidRuntimeIdentity("managed browser CDP port must be 9222")
        if cdp.scheme != "http" or cdp.hostname != "127.0.0.1" or cdp.port != 9222:
            raise InvalidRuntimeIdentity("managed browser CDP must be http://127.0.0.1:9222")
        if browser_ws.scheme != "ws" or browser_ws.hostname != "127.0.0.1" or browser_ws.port != 9222:
            raise InvalidRuntimeIdentity("managed browser WS URL must be ws://127.0.0.1:9222")
        cls._validate_profile_path(identity.profile_path)
        process_verifier(identity)

    @staticmethod
    def _validate_profile_path(profile_path: str) -> None:
        if not str(profile_path or "").strip():
            raise InvalidRuntimeIdentity("managed browser profile path is required")
        supplied = Path(profile_path).expanduser()
        expected = runtime_paths.data_root() / "chrome-profile"
        try:
            if supplied.is_symlink():
                raise InvalidRuntimeIdentity("managed browser profile path must not be a symlink")
            supplied_real = supplied.resolve(strict=True)
            expected_real = expected.resolve(strict=True)
        except InvalidRuntimeIdentity:
            raise
        except Exception as exc:
            raise InvalidRuntimeIdentity("managed browser profile path must exist") from exc
        if supplied_real != expected_real:
            raise InvalidRuntimeIdentity("managed browser profile path must match the local data chrome-profile")
        if not supplied_real.is_dir():
            raise InvalidRuntimeIdentity("managed browser profile path must be a directory")
        if os.name == "posix":
            stat_result = supplied_real.stat()
            if stat_result.st_uid != os.getuid():
                raise InvalidRuntimeIdentity("managed browser profile path must be owned by the current user")
            if stat_result.st_mode & 0o077:
                raise InvalidRuntimeIdentity("managed browser profile path must not allow group/world access")
