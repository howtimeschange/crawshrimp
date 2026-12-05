"""全局配置读写"""
import json
import os
import tempfile
from contextlib import contextmanager
from copy import deepcopy
from pathlib import Path
from threading import Lock
from typing import Any, Callable

from core import runtime_paths

LEGACY_ONE_XM_BASE_URL = "https://api.1xm.ai/v1"
DEFAULT_ONE_XM_BASE_URL = "https://one-xm-proxy.crawshrimp.com/v1"

DEFAULT_CONFIG = {
    "chrome": {
        "cdp_port": 9222,
        "remote_debugging_url": "http://127.0.0.1:9222",
    },
    "adapters_dir": "adapters",
    "data_dir": "data",
    "log_dir": "logs",
    "notify": {
        "dingtalk_webhook": "",
        "dingtalk_secret": "",
        "feishu_webhook": "",
        "custom_webhook": "",
    },
    "ai": {
        "1xm": {
            "base_url": DEFAULT_ONE_XM_BASE_URL,
            "gpt_image_2k_key": "",
            "gpt_image_4k_key": "",
            "gemini_3_1_flash_image_preview_key": "",
            "gemini_3_pro_image_preview_key": "",
        },
        "image": {"custom_providers": []},
        "woka": {
            "base_url": "https://4.0.wk-best.com/v1",
            "gemini_base_url": "https://4.0.wk-best.com/v1beta",
            "api_key": "",
        },
        "semir": {
            "base_url": "https://ai-aigw.semir.com/overseas-image/v1",
            "gemini_base_url": "https://ai-aigw.semir.com/overseas-image-gemini/v1beta",
            "gpt_api_key": "",
            "gemini_api_key": "",
        },
        "video": {
            "seedance_api_key": "",
            "seedance_base_url": "https://ark.cn-beijing.volces.com",
            "bailian_api_key": "",
            "bailian_workspace_id": "",
            "bailian_region": "cn-beijing",
            "bailian_base_url": "",
            "bailian_upload_api_key": "",
            "bailian_uploads_url": "https://dashscope.aliyuncs.com/api/v1/uploads",
        },
        "llm": {
            "api_key": "",
            "overseas_openai_api_key": "",
            "overseas_anthropic_api_key": "",
            "domestic_api_key": "",
            "custom_providers": [],
            "overseas_openai_base_url": "https://ai-aigw.semir.com/overseas-openai-vip/v1",
            "overseas_anthropic_base_url": "https://ai-aigw.semir.com/overseas-anthropic-vip",
            "domestic_base_url": "https://ai-aigw.semir.com/bailian-codingplan/v1",
            "deepseek_api_key": "",
            "deepseek_base_url": "https://api.deepseek.com",
            "glm_api_key": "",
            "glm_base_url": "https://open.bigmodel.cn/api/paas/v4",
            "default_model": "gemini-3.8-flash",
        },
    },
    "cloud_approval": {
        "base_url": "",
        "machine_name": "",
        "machine_enabled": False,
        "registration_token": "",
        "capabilities": ["generate_ai_image", "regenerate_ai_image", "submit_tmall_material_test", "crawl_tmall_material_test_data"],
        "poll_timeout_seconds": 45,
        "idle_heartbeat_seconds": 60,
        "busy_heartbeat_seconds": 10,
    },
    "script_favorites": {},
    "api_port": 18765,
}


def _deep_merge(base: dict, override: dict) -> dict:
    result = dict(base or {})
    for key, value in (override or {}).items():
        if isinstance(result.get(key), dict) and isinstance(value, dict):
            result[key] = _deep_merge(result[key], value)
        else:
            result[key] = value
    return result


def _expand_dotted_keys(cfg: dict) -> dict:
    result: dict = {}
    for key, value in (cfg or {}).items():
        key_text = str(key or "").strip()
        if not key_text:
            continue
        if "." not in key_text:
            if isinstance(value, dict) and isinstance(result.get(key_text), dict):
                result[key_text] = _deep_merge(result[key_text], value)
            else:
                result[key_text] = value
            continue
        target = result
        parts = [part for part in key_text.split(".") if part]
        for part in parts[:-1]:
            existing = target.get(part)
            if not isinstance(existing, dict):
                existing = {}
                target[part] = existing
            target = existing
        if parts:
            target[parts[-1]] = value
    return result


def _config_path() -> Path:
    return runtime_paths.data_root() / "config.json"


def _apply_config_migrations(cfg: dict) -> dict:
    ai = cfg.get("ai")
    one_xm = ai.get("1xm") if isinstance(ai, dict) else None
    if isinstance(one_xm, dict) and str(one_xm.get("base_url") or "").strip().rstrip("/") == LEGACY_ONE_XM_BASE_URL:
        one_xm["base_url"] = DEFAULT_ONE_XM_BASE_URL
    return cfg


_writer_lock = Lock()


@contextmanager
def _lock_config(path: Path):
    # Lock a stable sibling. The config file itself is replaced on every save.
    with _writer_lock, path.with_suffix(".lock").open("a+b") as lock:
        if os.name == "nt":
            import msvcrt
            lock.seek(0)
            msvcrt.locking(lock.fileno(), msvcrt.LK_LOCK, 1)
        else:
            import fcntl
            fcntl.flock(lock.fileno(), fcntl.LOCK_EX)
        yield  # Closing the handle releases the OS lock, including on errors.


def _read_config(path: Path) -> dict:
    with path.open(encoding="utf-8") as f:
        data = json.load(f)
    return _apply_config_migrations(_deep_merge(deepcopy(DEFAULT_CONFIG), _expand_dotted_keys(data)))


def _write_config(path: Path, cfg: dict) -> None:
    tmp = tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent,
                                      prefix=".config-", delete=False)
    try:
        with tmp:
            json.dump(_expand_dotted_keys(cfg), tmp, ensure_ascii=False, indent=2)
            tmp.flush()
            os.fsync(tmp.fileno())
        os.replace(tmp.name, path)
    finally:
        Path(tmp.name).unlink(missing_ok=True)


def load_config() -> dict:
    path = _config_path()
    if path.exists():
        return _read_config(path)
    with _lock_config(path):
        if not path.exists():
            _write_config(path, DEFAULT_CONFIG)
        return _read_config(path)


def save_config(cfg: dict) -> None:
    path = _config_path()
    with _lock_config(path):
        _write_config(path, cfg)


def update_config(update: Callable[[dict], dict]) -> dict:
    path = _config_path()
    with _lock_config(path):
        current = _read_config(path) if path.exists() else deepcopy(DEFAULT_CONFIG)
        updated = update(current)
        _write_config(path, updated)
        return updated


def patch_config(patch: dict | Callable[[dict], dict]) -> dict:
    def merge(current: dict) -> dict:
        delta = patch(current) if callable(patch) else patch
        return _deep_merge(current, _expand_dotted_keys(delta))

    return update_config(merge)


def get(key: str, default: Any = None) -> Any:
    cfg = load_config()
    keys = key.split(".")
    val = cfg
    for k in keys:
        if isinstance(val, dict):
            val = val.get(k)
        else:
            return default
    return val if val is not None else default
