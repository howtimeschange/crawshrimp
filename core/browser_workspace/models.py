from __future__ import annotations

from pydantic import BaseModel


class ManagedRuntimeIdentity(BaseModel):
    runtime_id: str
    profile_id: str = "default"
    runtime_generation: str
    runtime_kind: str = "managed_chrome"
    pid: int
    profile_path: str
    port: int = 9222
    cdp_base_url: str
    browser_ws_url: str = ""
    managed: bool = True


class BrowserBindingRequest(BaseModel):
    runtime_id: str
    runtime_generation: str
    target_id: str
    run_uid: str
    instance_uid: str = ""
    adapter_id: str
    task_id: str
    site_scope: str = ""
    url: str = ""
    title: str = ""
    main: bool = True
    owner: str
