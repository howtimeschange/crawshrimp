from __future__ import annotations

import hashlib
import sqlite3
from dataclasses import dataclass
from urllib.parse import urlparse

from core.browser_workspace.models import BrowserBindingRequest, ManagedRuntimeIdentity
from core.browser_workspace.store import BrowserBindingStore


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


class BrowserRuntimeService:
    def __init__(self, store: BrowserBindingStore | None = None):
        self.store = store or BrowserBindingStore()

    def ensure_runtime(self, identity: ManagedRuntimeIdentity) -> dict:
        self._validate_identity(identity)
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
            raise TargetAlreadyBound("target already has an active browser binding") from exc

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
        row = self.store.get_binding_with_runtime(binding_id)
        if not row:
            raise BindingNotFound("browser binding not found")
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
    def _validate_identity(identity: ManagedRuntimeIdentity) -> None:
        parsed = urlparse(identity.cdp_base_url)
        if not identity.managed:
            raise InvalidRuntimeIdentity("9222 is not owned by the managed browser process")
        if int(identity.pid or 0) <= 0:
            raise InvalidRuntimeIdentity("managed browser PID is required")
        if not str(identity.profile_path or "").strip():
            raise InvalidRuntimeIdentity("managed browser profile path is required")
        if int(identity.port or 0) != 9222:
            raise InvalidRuntimeIdentity("managed browser CDP port must be 9222")
        if parsed.scheme != "http" or parsed.hostname != "127.0.0.1" or parsed.port != 9222:
            raise InvalidRuntimeIdentity("managed browser CDP must be http://127.0.0.1:9222")
