from __future__ import annotations

import hashlib
import asyncio
import inspect
import logging
import os
import subprocess
import sqlite3
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from math import isfinite
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from core import data_sink, runtime_paths
from core.browser_workspace.models import BrowserBindingRequest, ManagedRuntimeIdentity
from core.browser_workspace.store import ACTIVE_STATES, BrowserBindingStore, BrowserTargetOwnershipConflict

logger = logging.getLogger(__name__)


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


class ApprovalEvidenceCaptureError(BrowserWorkspaceError):
    code = "approval_evidence_capture_error"


class BrowserControlLeaseDenied(BrowserWorkspaceError):
    code = "browser_control_lease_denied"


class BrowserControlLeaseExpired(BrowserWorkspaceError):
    code = "browser_control_lease_expired"


class BrowserControlLeaseConflict(BrowserWorkspaceError):
    code = "browser_control_lease_conflict"


class BrowserControlInputRejected(BrowserWorkspaceError):
    code = "browser_control_input_rejected"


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
        args = self._parse_command_line(command_line)
        port_value = self._single_flag_value(args, "--remote-debugging-port")
        profile_value = self._single_flag_value(args, "--user-data-dir")
        if not port_value.isdigit() or int(port_value) != 9222:
            raise InvalidRuntimeIdentity("managed browser command line does not match CDP port 9222")
        if not self._same_profile_path(profile_value, identity.profile_path):
            raise InvalidRuntimeIdentity("managed browser command line does not match profile path")

    @staticmethod
    def _parse_command_line(command_line: str) -> list[str]:
        args: list[str] = []
        current: list[str] = []
        quote = ""
        for char in str(command_line or ""):
            if quote:
                if char == quote:
                    quote = ""
                else:
                    current.append(char)
                continue
            if char in {'"', "'"}:
                quote = char
            elif char.isspace():
                if current:
                    args.append("".join(current))
                    current = []
            else:
                current.append(char)
        if quote:
            return []
        if current:
            args.append("".join(current))
        return args

    @staticmethod
    def _single_flag_value(args: list[str], flag: str) -> str:
        values: list[str] = []
        prefix = f"{flag}="
        index = 0
        while index < len(args):
            arg = str(args[index] or "")
            if arg == flag:
                value = str(args[index + 1] or "") if index + 1 < len(args) else ""
                if not value or value.startswith("--"):
                    return ""
                values.append(value)
                index += 2
                continue
            if arg.startswith(prefix):
                values.append(arg[len(prefix):])
            index += 1
        return values[0] if len(values) == 1 else ""

    @staticmethod
    def _same_profile_path(supplied: str, expected: str) -> bool:
        if not supplied or not expected:
            return False
        try:
            supplied_path = Path(supplied).expanduser().resolve(strict=False)
            expected_path = Path(expected).expanduser().resolve(strict=True)
        except Exception:
            return False
        return os.path.normcase(str(supplied_path)) == os.path.normcase(str(expected_path))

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
    APPROVAL_EVIDENCE_TIMEOUT_SECONDS = 8.0
    APPROVAL_EVIDENCE_RETRY_INTERVAL_SECONDS = 0.10

    CONTROL_METHODS = {
        "Input.dispatchMouseEvent",
        "Input.dispatchKeyEvent",
        "Input.insertText",
    }

    def __init__(
        self,
        store: BrowserBindingStore | None = None,
        process_verifier=None,
        cdp_client=None,
        *,
        control_session_authorizer=None,
        now=None,
    ):
        self.store = store or BrowserBindingStore()
        self.process_verifier = process_verifier or (lambda identity: ProcessIdentityVerifier().verify(identity))
        self.cdp_client = cdp_client
        self.control_session_authorizer = control_session_authorizer
        self.now = now or (lambda: datetime.now(timezone.utc))
        self.approval_evidence_timeout_seconds = self.APPROVAL_EVIDENCE_TIMEOUT_SECONDS
        self.approval_evidence_retry_interval_seconds = self.APPROVAL_EVIDENCE_RETRY_INTERVAL_SECONDS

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
        except BrowserTargetOwnershipConflict as exc:
            raise TargetAlreadyBound("target already has an active browser binding") from exc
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

    def get_current(self, binding_id: str) -> BrowserBinding:
        binding = self.get(binding_id)
        if binding.state == "invalid":
            raise BindingStaleGeneration("browser binding is not in the active runtime generation")
        if binding.state not in ACTIVE_STATES:
            raise BindingNotActive("browser binding is not active")
        runtime = self.store.get_runtime(binding.runtime_id)
        if not runtime or runtime.get("status") != "active" or runtime.get("runtime_generation") != binding.runtime_generation:
            raise BindingStaleGeneration("browser binding is not in the active runtime generation")
        if not self.store.get_binding_with_runtime(binding_id):
            raise BindingStaleGeneration("browser binding is not in the active runtime generation")
        return binding

    def get_current_for_run(self, run_uid: str) -> BrowserBinding:
        row = self.store.active_main_for_run(str(run_uid or "").strip())
        if not row:
            raise BindingNotFound("browser binding not found for run")
        return self.get_current(row["binding_id"])

    def get_current_private_row_for_run(self, run_uid: str) -> dict:
        row = self.store.active_main_for_run(str(run_uid or "").strip())
        if not row:
            raise BindingNotFound("browser binding not found for run")
        self.get_current(row["binding_id"])
        return row

    def assert_current_owned_binding(
        self,
        binding_id: str,
        *,
        owner: str,
        run_uid: str,
        adapter_id: str,
        task_id: str,
        main: bool | None = None,
    ) -> BrowserBinding:
        row = self.store.get_binding(str(binding_id or "").strip())
        if not row:
            raise BindingNotFound("browser binding not found")
        if (
            str(row.get("owner") or "") != str(owner or "")
            or str(row.get("run_uid") or "") != str(run_uid or "")
            or str(row.get("adapter_id") or "") != str(adapter_id or "")
            or str(row.get("task_id") or "") != str(task_id or "")
            or (main is not None and bool(row.get("is_main")) != bool(main))
        ):
            raise BindingNotOwned("browser binding owner mismatch")
        return self.get_current(row["binding_id"])

    def list_active_install_blockers(self) -> list[dict]:
        blockers = []
        for row in self.store.list_active_bindings():
            binding_id = str(row.get("binding_id") or "").strip()
            if not binding_id:
                continue
            run_uid = str(row.get("run_uid") or "").strip()
            blocker = {
                "kind": "browser_binding",
                "id": binding_id,
                "label": f"浏览器绑定 {run_uid or binding_id}",
                "status": str(row.get("state") or "bound"),
                "run_uid": run_uid,
                "instance_uid": str(row.get("instance_uid") or "").strip(),
                "adapter_id": str(row.get("adapter_id") or "").strip(),
                "task_id": str(row.get("task_id") or "").strip(),
                "site_scope": str(row.get("site_scope") or "").strip(),
            }
            blockers.append(blocker)
        return blockers

    def get_public_binding(self, binding_id: str) -> dict:
        row = self.store.get_binding(binding_id)
        if not row:
            raise BindingNotFound("browser binding not found")
        return self.store.row_to_public(row)

    async def capture_approval_evidence(self, binding_id: str) -> dict:
        binding = self.get_current(binding_id)
        cdp = self.cdp_client
        if cdp is None:
            from core.cdp_bridge import get_bridge
            cdp = get_bridge()
        timeout_seconds = max(float(self.approval_evidence_timeout_seconds), 0.01)
        retry_interval = max(float(self.approval_evidence_retry_interval_seconds), 0.001)
        deadline = asyncio.get_running_loop().time() + timeout_seconds
        screenshot = b""
        last_capture_error: Exception | None = None
        try:
            # A prepared embedded target is initially hidden. The renderer receives the
            # binding event before this call, but may need a frame to attach the native
            # WebContentsView. Retry only inside the existing bounded evidence window;
            # approval is still fail-closed until a real PNG is captured.
            while True:
                remaining = deadline - asyncio.get_running_loop().time()
                if remaining <= 0:
                    if last_capture_error is not None:
                        raise last_capture_error
                    raise asyncio.TimeoutError()
                try:
                    screenshot = await self._capture_approval_cdp_value(
                        cdp.capture_screenshot,
                        binding.target_id,
                        timeout_seconds=remaining,
                    )
                    if screenshot:
                        break
                    last_capture_error = RuntimeError("approval evidence screenshot is empty")
                except asyncio.TimeoutError:
                    raise
                except Exception as exc:
                    last_capture_error = exc
                    # The embedded runtime explicitly reports this while its native
                    # view is waiting for renderer attachment. Other CDP failures are
                    # not expected to heal by waiting and should fail promptly.
                    if not any(marker in str(exc).lower() for marker in (
                        "screenshot payload is empty",
                        "display surface not available for capture",
                        "unknownvizerror",
                    )):
                        raise
                remaining = deadline - asyncio.get_running_loop().time()
                if remaining <= 0:
                    raise last_capture_error
                await asyncio.sleep(min(retry_interval, remaining))
            url = (
                await self._capture_approval_cdp_value(
                    cdp.target_url,
                    binding.target_id,
                    timeout_seconds=max(deadline - asyncio.get_running_loop().time(), 0.01),
                )
                if hasattr(cdp, "target_url")
                else binding.url
            )
        except asyncio.TimeoutError as exc:
            raise ApprovalEvidenceCaptureError("approval evidence capture timed out") from exc
        except Exception as exc:
            raise ApprovalEvidenceCaptureError(str(exc)) from exc
        if not screenshot:
            raise ApprovalEvidenceCaptureError("approval evidence screenshot is empty")
        url = str(url or "").strip()
        if not url:
            raise ApprovalEvidenceCaptureError("approval evidence URL is empty")
        payload = bytes(screenshot)
        digest = hashlib.sha256(payload).hexdigest()
        relative_dir = Path("agent-approval-evidence") / binding.binding_id
        filename = f"{uuid.uuid4().hex}.png"
        root = runtime_paths.data_root().resolve()
        target_dir = (root / relative_dir).resolve()
        if root not in target_dir.parents and target_dir != root:
            raise ApprovalEvidenceCaptureError("invalid approval evidence path")
        target_dir.mkdir(parents=True, exist_ok=True)
        target_path = (target_dir / filename).resolve()
        if target_dir not in target_path.parents:
            raise ApprovalEvidenceCaptureError("invalid approval evidence file")
        target_path.write_bytes(payload)
        relative_path = str((relative_dir / filename).as_posix())
        return {
            "artifact_path": relative_path,
            "artifact_hash": f"sha256:{digest}",
            "artifact_url": f"/agent/approval-evidence/{binding.binding_id}/{filename}",
            "url": url,
            "runtime_generation": binding.runtime_generation,
            "target_generation": binding.target_generation,
            "captured_at": datetime.now(timezone.utc).isoformat(),
        }

    async def _capture_approval_cdp_value(self, call, *args, timeout_seconds: float | None = None):
        timeout_seconds = max(
            float(self.approval_evidence_timeout_seconds if timeout_seconds is None else timeout_seconds),
            0.01,
        )
        if inspect.iscoroutinefunction(call):
            result = call(*args)
        else:
            result = await asyncio.wait_for(asyncio.to_thread(call, *args), timeout=timeout_seconds)
        if inspect.isawaitable(result):
            return await asyncio.wait_for(result, timeout=timeout_seconds)
        return result

    def resolve_approval_evidence_path(self, binding_id: str, filename: str) -> Path:
        safe_binding = str(binding_id or "").strip()
        safe_filename = str(filename or "").strip()
        if not safe_binding.startswith("bb_") or "/" in safe_binding or "\\" in safe_binding:
            raise BindingNotFound("approval evidence not found")
        if not safe_filename.endswith(".png") or "/" in safe_filename or "\\" in safe_filename or ".." in safe_filename:
            raise BindingNotFound("approval evidence not found")
        root = runtime_paths.data_root().resolve()
        path = (root / "agent-approval-evidence" / safe_binding / safe_filename).resolve()
        evidence_root = (root / "agent-approval-evidence").resolve()
        if evidence_root not in path.parents or path.is_symlink() or not path.is_file():
            raise BindingNotFound("approval evidence not found")
        return path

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

    def request_control(
        self,
        binding_id: str,
        *,
        session_id: str,
        window_id: str,
        viewport_revision: int,
        lease_seconds: int = 90,
    ) -> dict:
        binding = self.get_current(binding_id)
        safe_session_id = str(session_id or "").strip()
        safe_window_id = str(window_id or "").strip()
        safe_revision = int(viewport_revision or 0)
        if not safe_session_id or not safe_window_id or safe_revision <= 0:
            raise BrowserControlLeaseDenied("browser control owner is invalid")
        if self.control_session_authorizer is not None and not self.control_session_authorizer(binding, safe_session_id):
            raise BrowserControlLeaseDenied("browser control session does not own this binding")
        issued = self.now()
        if issued.tzinfo is None:
            issued = issued.replace(tzinfo=timezone.utc)
        duration = max(5, min(int(lease_seconds or 90), 300))
        issued_at = issued.astimezone(timezone.utc).isoformat()
        expires_at = (issued + timedelta(seconds=duration)).astimezone(timezone.utc).isoformat()
        row = self.store.issue_control_lease(
            binding_id=binding.binding_id,
            session_id=safe_session_id,
            window_id=safe_window_id,
            viewport_revision=safe_revision,
            issued_at=issued_at,
            expires_at=expires_at,
        )
        if not row:
            raise BrowserControlLeaseConflict("browser binding already has an active control lease")
        return self._public_control_lease(row)

    def validate_control_input(
        self,
        lease_id: str,
        *,
        binding_id: str,
        session_id: str,
        window_id: str,
        viewport_revision: int,
        method: str,
        params: dict,
        viewport: dict,
    ) -> dict:
        now = self.now()
        if now.tzinfo is None:
            now = now.replace(tzinfo=timezone.utc)
        row = self.store.get_current_control_lease(str(lease_id or ""), now.astimezone(timezone.utc).isoformat())
        if not row:
            raise BrowserControlLeaseDenied("browser control lease was not found")
        if row["state"] == "expired":
            raise BrowserControlLeaseExpired("browser control lease has expired")
        if row["state"] != "active":
            raise BrowserControlLeaseDenied("browser control lease is not active")
        if (
            row["binding_id"] != str(binding_id or "")
            or row["session_id"] != str(session_id or "")
            or row["window_id"] != str(window_id or "")
            or int(row["viewport_revision"] or 0) != int(viewport_revision or 0)
        ):
            raise BrowserControlLeaseDenied("browser control lease owner or viewport does not match")
        binding = self.get_current(str(binding_id or ""))
        if binding.state != "human_controlled":
            raise BrowserControlLeaseDenied("browser binding is not under user control")
        if self.control_session_authorizer is not None and not self.control_session_authorizer(binding, str(session_id or "")):
            raise BrowserControlLeaseDenied("browser control session does not own this binding")
        safe_method = str(method or "")
        if safe_method not in self.CONTROL_METHODS:
            raise BrowserControlInputRejected("browser control method is not allowed")
        if not isinstance(params, dict):
            raise BrowserControlInputRejected("browser control parameters are invalid")
        self._validate_control_coordinates(safe_method, params, viewport)
        return self._public_control_lease(row)

    def release_control(
        self,
        lease_id: str,
        binding_id: str,
        *,
        session_id: str,
        window_id: str,
    ) -> dict:
        now = self.now()
        if now.tzinfo is None:
            now = now.replace(tzinfo=timezone.utc)
        row = self.store.release_control_lease(
            str(lease_id or ""),
            binding_id=str(binding_id or ""),
            session_id=str(session_id or ""),
            window_id=str(window_id or ""),
            now=now.astimezone(timezone.utc).isoformat(),
        )
        if not row or row.get("owner_mismatch"):
            raise BrowserControlLeaseDenied("browser control lease owner does not match")
        return self._public_control_lease(row)

    @classmethod
    def _validate_control_coordinates(cls, method: str, params: dict, viewport: dict) -> None:
        if method != "Input.dispatchMouseEvent":
            return
        if not isinstance(viewport, dict):
            raise BrowserControlInputRejected("browser viewport is invalid")
        try:
            width = float(viewport.get("width"))
            height = float(viewport.get("height"))
            x = float(params.get("x"))
            y = float(params.get("y"))
        except (TypeError, ValueError):
            raise BrowserControlInputRejected("browser input coordinates are invalid") from None
        if not all(isfinite(value) for value in (width, height, x, y)) or width <= 0 or height <= 0:
            raise BrowserControlInputRejected("browser input coordinates are invalid")
        if x < 0 or y < 0 or x > width or y > height:
            raise BrowserControlInputRejected("browser input coordinates are outside the current viewport")

    @staticmethod
    def _public_control_lease(row: dict) -> dict:
        return {
            "lease_id": str(row.get("lease_id") or ""),
            "browser_binding_id": str(row.get("binding_id") or ""),
            "viewport_revision": int(row.get("viewport_revision") or 0),
            "issued_at": str(row.get("issued_at") or ""),
            "expires_at": str(row.get("expires_at") or ""),
            "state": str(row.get("state") or ""),
        }

    def release_binding(self, binding_id: str, owner: str) -> BrowserBinding:
        row = self.store.release_binding(binding_id, owner)
        if not row:
            raise BindingNotFound("browser binding not found")
        if row.get("owner_mismatch"):
            raise BindingNotOwned("browser binding owner mismatch")
        return BrowserBinding.from_row(row)

    async def release_binding_resources(self, binding_id: str, owner: str, close_target=None) -> BrowserBinding:
        binding = self.release_binding(binding_id, owner)
        if close_target is None:
            return binding
        for child in self.list_children(binding_id):
            target_id = str((child or {}).get("target_id") or "").strip()
            if not target_id:
                continue
            claimed = self.claim_for_close(binding_id, target_id)
            if not claimed:
                continue
            try:
                result = close_target(target_id)
                if asyncio.iscoroutine(result) or hasattr(result, "__await__"):
                    await result
                self.mark_closed(binding_id, target_id)
            except BaseException:
                logger.debug("browser child target close skipped for %s", target_id, exc_info=True)
        return binding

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
            identity.runtime_kind,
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
        runtime_kind = str(identity.runtime_kind or "managed_chrome").strip()
        if runtime_kind == "embedded_electron":
            cls._validate_embedded_identity(identity)
            return
        if runtime_kind != "managed_chrome":
            raise InvalidRuntimeIdentity("browser runtime kind is not supported")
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

    @classmethod
    def _validate_embedded_identity(cls, identity: ManagedRuntimeIdentity) -> None:
        expected_pid_text = str(os.environ.get("CRAWSHRIMP_EMBEDDED_BROWSER_PID") or "").strip()
        expected_port_text = str(os.environ.get("CRAWSHRIMP_EMBEDDED_BROWSER_PORT") or "").strip()
        expected_profile_text = str(os.environ.get("CRAWSHRIMP_EMBEDDED_BROWSER_PROFILE") or "").strip()
        expected_cdp_url = str(os.environ.get("CRAWSHRIMP_EMBEDDED_BROWSER_CDP_URL") or "").strip().rstrip("/")
        expected_token = str(os.environ.get("CRAWSHRIMP_EMBEDDED_BROWSER_TOKEN") or "").strip()
        if not all((expected_pid_text, expected_port_text, expected_profile_text, expected_cdp_url, expected_token)):
            raise InvalidRuntimeIdentity("embedded browser runtime was not injected by Electron Main")
        try:
            expected_pid = int(expected_pid_text)
            expected_port = int(expected_port_text)
        except ValueError as exc:
            raise InvalidRuntimeIdentity("embedded browser environment identity is invalid") from exc
        if int(identity.pid or 0) != expected_pid or expected_pid <= 0:
            raise InvalidRuntimeIdentity("embedded browser PID does not match Electron Main")
        try:
            os.kill(expected_pid, 0)
        except OSError as exc:
            raise InvalidRuntimeIdentity("embedded browser Electron PID is not alive") from exc
        if int(identity.port or 0) != expected_port or not 1024 <= expected_port <= 65535:
            raise InvalidRuntimeIdentity("embedded browser port does not match Electron Main")

        cdp = urlparse(str(identity.cdp_base_url or ""))
        if (
            cdp.scheme != "http"
            or cdp.hostname != "127.0.0.1"
            or cdp.port != expected_port
            or cdp.username
            or cdp.password
            or cdp.query
            or cdp.fragment
            or str(identity.cdp_base_url or "").rstrip("/") != expected_cdp_url
        ):
            raise InvalidRuntimeIdentity("embedded browser CDP URL does not match Electron Main")

        browser_ws = urlparse(str(identity.browser_ws_url or ""))
        ws_tokens = parse_qs(browser_ws.query, keep_blank_values=True).get("token") or []
        if (
            browser_ws.scheme != "ws"
            or browser_ws.hostname != "127.0.0.1"
            or browser_ws.port != expected_port
            or not browser_ws.path.startswith("/devtools/browser/")
            or browser_ws.username
            or browser_ws.password
            or browser_ws.fragment
            or len(ws_tokens) != 1
            or ws_tokens[0] != expected_token
        ):
            raise InvalidRuntimeIdentity("embedded browser WebSocket identity does not match Electron Main")

        supplied = Path(str(identity.profile_path or "")).expanduser()
        expected = Path(expected_profile_text).expanduser()
        try:
            if supplied.is_symlink() or expected.is_symlink():
                raise InvalidRuntimeIdentity("embedded browser profile path must not be a symlink")
            supplied_real = supplied.resolve(strict=True)
            expected_real = expected.resolve(strict=True)
        except InvalidRuntimeIdentity:
            raise
        except Exception as exc:
            raise InvalidRuntimeIdentity("embedded browser profile path must exist") from exc
        if supplied_real != expected_real or not supplied_real.is_dir():
            raise InvalidRuntimeIdentity("embedded browser profile path does not match Electron Main")
        if os.name == "posix":
            stat_result = supplied_real.stat()
            if stat_result.st_uid != os.getuid() or stat_result.st_mode & 0o077:
                raise InvalidRuntimeIdentity("embedded browser profile path is not private")

    @staticmethod
    def _expected_profile_path() -> Path:
        override = str(os.environ.get("CRAWSHRIMP_MANAGED_CHROME_PROFILE_PATH") or "").strip()
        if override:
            expected = Path(override).expanduser()
            if not expected.is_absolute():
                raise InvalidRuntimeIdentity("managed browser profile override must be an absolute path")
            return expected
        return runtime_paths.data_root() / "chrome-profile"

    @classmethod
    def _validate_profile_path(cls, profile_path: str) -> None:
        if not str(profile_path or "").strip():
            raise InvalidRuntimeIdentity("managed browser profile path is required")
        supplied = Path(profile_path).expanduser()
        expected = cls._expected_profile_path()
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
