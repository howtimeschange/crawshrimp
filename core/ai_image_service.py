"""Local AI image workbench service helpers."""
from __future__ import annotations

import base64
import binascii
import hashlib
import http.client
import logging
import mimetypes
import re
import shutil
import ssl
import subprocess
import threading
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Mapping
from urllib.parse import urlparse
from uuid import uuid4

from core import data_sink, runtime_paths
from core.image_inputs import normalize_inputs, snapshot_params, compile_input_prompt
from core.image_connection_info import connection_info
from core.image_providers import split_model, config_id as provider_config_id, create_image_client, is_gemini_model
from core.one_xm_image import (
    DEFAULT_BASE_URL,
    FAILED_STATUSES,
    SUCCESS_STATUSES,
    OneXMImageError,
    RejectedOneXMImageError,
    OneXMImageClient,
    extract_image_urls,
    file_to_data_url,
    run_image_task_until_done,
)


GPT_2K_CONFIG_ID = "ai.1xm.gpt_image_2k_key"
GPT_4K_CONFIG_ID = "ai.1xm.gpt_image_4k_key"
GEMINI_FLASH_CONFIG_ID = "ai.1xm.gemini_3_1_flash_image_preview_key"
GEMINI_PRO_CONFIG_ID = "ai.1xm.gemini_3_pro_image_preview_key"
MAX_MATERIALIZED_DATA_URL_BYTES = 25 * 1024 * 1024
WORKBENCH_TRANSIENT_RETRY_LIMIT = 2
NANO_BANANA_MODELS = {
    "gemini-3.1-flash-image-preview",
    "gemini-3-pro-image-preview",
}
NANO_BANANA_MODELS |= {f"{provider}/{model}" for provider in ("woka", "semir") for model in tuple(NANO_BANANA_MODELS)}
GPT_IMAGE_QUALITIES = {"auto", "low", "medium", "high"}
NANO_BANANA_RESOLUTIONS = {"1K", "2K", "4K"}
_WORKBENCH_JOB_LOCKS: dict[str, threading.RLock] = {}
_WORKBENCH_JOB_LOCKS_GUARD = threading.Lock()
_WORKBENCH_POLL_EXECUTOR = ThreadPoolExecutor(max_workers=100, thread_name_prefix="ai-image-poll")
_WORKBENCH_ACTIVE_SUBMISSIONS: set[tuple[str, str]] = set()
_WORKBENCH_POLLERS: set[tuple[str, str]] = set()
_WORKBENCH_POLLERS_LOCK = threading.Lock()
_WORKBENCH_STOP = threading.Event()
_WORKBENCH_RECOVERY_THREAD: threading.Thread | None = None
_WORKBENCH_RECOVERY_LOCK = threading.Lock()
logger = logging.getLogger(__name__)


class MissingModelKeyError(ValueError):
    def __init__(self, message: str, *, config_id: str):
        super().__init__(message)
        self.config_id = config_id


class DownloadOutputsError(RuntimeError):
    def __init__(self, message: str, output_files: list[str]):
        super().__init__(message)
        self.output_files = output_files


class ActiveAiImageJobError(RuntimeError):
    """Raised when a queued or running workbench task cannot be deleted safely."""


class AiImageInputAssetError(ValueError):
    """Raised when a local image input cannot be prepared for provider submission."""


def _compact(value: Any) -> str:
    return str(value or "").strip()


def default_output_dir(job: Mapping[str, Any]) -> Path:
    output_dir = _compact(job.get("output_dir"))
    if output_dir:
        return Path(output_dir).expanduser()
    return Path.home() / "Downloads" / "抓虾导出" / "AI生图"


def _params(job: Mapping[str, Any]) -> dict:
    value = job.get("params")
    return dict(value) if isinstance(value, Mapping) else {}


def _requested_image_count(source: Mapping[str, Any], *, default: int = 1, max_count: int = 8) -> int:
    params = _params(source)
    raw = source.get("n")
    if raw is None or raw == "":
        raw = params.get("n")
    if raw is None or raw == "":
        raw = params.get("count")
    if raw is None or raw == "":
        raw = default
    try:
        count = int(float(str(raw).strip()))
    except Exception:
        count = default
    return max(1, min(int(max_count), count))


def _normalized_batch_requested_count(source: Mapping[str, Any], model: str) -> int:
    if is_gemini_model(model):
        return 1
    return _requested_image_count({"n": source.get("count")}, default=1, max_count=8)


def _size_tier(size: str) -> str:
    match = re.match(r"^(\d+)x(\d+)$", _compact(size), flags=re.IGNORECASE)
    if match and max(int(match.group(1)), int(match.group(2))) > 2048:
        return "4k"
    return "2k"


def _parse_pixel_size(size: Any) -> tuple[int, int] | None:
    value = _compact(size)
    match = re.match(r"^(\d+)x(\d+)$", value, flags=re.IGNORECASE)
    if not match:
        return None
    return int(match.group(1)), int(match.group(2))


def _validated_gpt_image_size(size: Any) -> str:
    value = _compact(size) or "1024x1024"
    if value.lower() == "auto":
        return "auto"
    dimensions = _parse_pixel_size(value)
    if not dimensions:
        raise ValueError(f"GPT-Image-2 尺寸格式无效: {value}")
    width, height = dimensions
    pixels = width * height
    ratio = max(width, height) / float(min(width, height) or 1)
    if (
        max(width, height) > 3840
        or width % 16 != 0
        or height % 16 != 0
        or ratio > 3
        or pixels < 655_360
        or pixels > 8_294_400
    ):
        raise ValueError(
            "GPT-Image-2 尺寸必须满足：最大边不超过 3840、宽高为 16 的倍数、"
            "长宽比不超过 3:1、总像素为 655360–8294400"
        )
    return f"{width}x{height}"


def _nano_aspect_ratio(params: Mapping[str, Any]) -> str:
    if _compact(params.get("ratio")):
        return _compact(params.get("ratio"))
    dimensions = _parse_pixel_size(params.get("size"))
    if dimensions:
        from math import gcd
        width, height = dimensions
        divisor = gcd(width, height)
        if divisor:
            return f"{width // divisor}:{height // divisor}"
    return "1:1"


def _nano_resolution(params: Mapping[str, Any]) -> str:
    for raw in (params.get("resolution"), params.get("size"), params.get("quality")):
        value = _compact(raw).upper()
        if value in NANO_BANANA_RESOLUTIONS:
            return value
    dimensions = _parse_pixel_size(params.get("size"))
    if dimensions:
        longest = max(dimensions)
        if longest > 2048:
            return "4K"
        if longest > 1024:
            return "2K"
    return "1K"


def _settings_value(settings: Mapping[str, Any], config_id: str, alias: str = "") -> str:
    return _compact(settings.get(config_id) or (settings.get(alias) if alias else ""))


def select_model_key(job_or_params: Mapping[str, Any], settings: Mapping[str, Any]) -> tuple[str, str]:
    params = _params(job_or_params)
    model = _compact(job_or_params.get("model_key") or params.get("model") or params.get("model_key") or "gpt-image-2")
    provider, canonical_model = split_model(model)
    if provider != "1xm":
        key_id = provider_config_id(provider, canonical_model)
        key = _settings_value(settings, key_id)
        if not key:
            raise MissingModelKeyError(f"设置菜单未配置图片模型 API Key: {key_id}", config_id=key_id)
        return key_id, key
    if model == "gemini-3.1-flash-image-preview":
        key = _settings_value(settings, GEMINI_FLASH_CONFIG_ID)
        if not key:
            raise MissingModelKeyError(
                f"设置菜单未配置 1XM 图片模型 API Key: {GEMINI_FLASH_CONFIG_ID}",
                config_id=GEMINI_FLASH_CONFIG_ID,
            )
        return GEMINI_FLASH_CONFIG_ID, key
    if model == "gemini-3-pro-image-preview":
        key = _settings_value(settings, GEMINI_PRO_CONFIG_ID)
        if not key:
            raise MissingModelKeyError(
                f"设置菜单未配置 1XM 图片模型 API Key: {GEMINI_PRO_CONFIG_ID}",
                config_id=GEMINI_PRO_CONFIG_ID,
            )
        return GEMINI_PRO_CONFIG_ID, key
    explicit = _compact(job_or_params.get("model_key_tier") or params.get("model_key_tier") or params.get("key_tier")).lower()
    tier = explicit if explicit in {"2k", "4k"} else _size_tier(_compact(job_or_params.get("size") or params.get("size")))
    config_id = GPT_4K_CONFIG_ID if tier == "4k" else GPT_2K_CONFIG_ID
    key = _settings_value(settings, config_id, tier)
    if not key:
        raise MissingModelKeyError(
            f"设置菜单未配置 1XM 图片模型 API Key: {config_id} (1XM GPT Image {tier.upper()} Key)",
            config_id=config_id,
        )
    return tier, key


def _param_input_assets(params: Mapping[str, Any]) -> list[dict[str, Any]]:
    return [{**item, "kind": item["role"], "sort_order": i} for i, item in enumerate(normalize_inputs(params))]


def _asset_role_label(kind: str) -> str:
    normalized = _compact(kind).lower()
    if normalized == "main":
        return "主图"
    if normalized == "reference":
        return "参考图"
    if normalized == "mask":
        return "蒙版图"
    return "图片"


def _asset_read_error_message(kind: str, path: str, exc: Exception) -> str:
    label = _asset_role_label(kind)
    source = _compact(path) or "未命名文件"
    if isinstance(exc, FileNotFoundError):
        return f"{label}文件不存在，请重新选择文件：{source}"
    if isinstance(exc, PermissionError):
        return f"后端无法读取{label}文件，请检查文件权限后重新选择：{source}"
    message = _sanitize_error(exc)
    if isinstance(exc, OneXMImageError) and "20MB" in message:
        return f"{label}文件超过 1XM 20MB 限制，请压缩后重新选择：{source}"
    if isinstance(exc, OSError):
        return f"后端无法读取{label}文件，请确认文件仍在原位置且抓虾有权限读取：{source}"
    return message or f"后端无法读取{label}文件，请重新选择：{source}"


def _asset_data_url(kind: str, path: str, file_to_data_url_fn: Callable[[str], str]) -> str:
    try:
        return file_to_data_url_fn(path)
    except (FileNotFoundError, PermissionError, OSError, OneXMImageError) as exc:
        raise AiImageInputAssetError(_asset_read_error_message(kind, path, exc)) from exc


def build_workbench_one_xm_payload(
    job: Mapping[str, Any],
    assets: list[Mapping[str, Any]] | None = None,
    *,
    file_to_data_url_fn: Callable[[str], str] = file_to_data_url,
) -> dict:
    params = _params(job)
    model = _compact(job.get("model_key") or params.get("model") or "gpt-image-2") or "gpt-image-2"
    prompt = _compact(job.get("prompt") or params.get("prompt"))
    if is_gemini_model(model):
        payload: dict[str, Any] = {
            "model": split_model(model)[1],
            "prompt": prompt,
            "size": _nano_aspect_ratio(params),
            "quality": _nano_resolution(params),
        }
    else:
        quality = _compact(params.get("quality") or "auto").lower()
        if quality == "standard":
            quality = "medium"
        if quality not in GPT_IMAGE_QUALITIES:
            quality = "auto"
        output_format = _compact(
            params.get("output_format")
            or params.get("response_format")
            or params.get("format")
            or "png"
        ).lower() or "png"
        if output_format == "jpg":
            output_format = "jpeg"
        if output_format not in {"png", "jpeg", "webp"}:
            output_format = "png"
        payload = {
            "model": split_model(model)[1],
            "prompt": prompt,
            "size": _validated_gpt_image_size(params.get("size") or "1024x1024"),
            "quality": quality,
            "output_format": output_format,
            "n": _requested_image_count(job),
        }
    for optional_key in ("webhook_url", "webhook_secret"):
        if params.get(optional_key):
            payload[optional_key] = params.get(optional_key)
    mask_value = _compact(params.get("mask"))
    if mask_value:
        if mask_value.startswith(("data:", "http://", "https://")):
            payload["mask"] = mask_value
        else:
            payload["mask"] = _asset_data_url("mask", mask_value, file_to_data_url_fn)

    try:
        ordered_inputs = normalize_inputs(params, assets)
    except ValueError as exc:
        raise AiImageInputAssetError(str(exc)) from exc
    images = [_asset_data_url(item['role'], item['path'], file_to_data_url_fn) for item in ordered_inputs]
    if images:
        payload["image"] = images
    payload['prompt'] = compile_input_prompt(prompt, params, ordered_inputs)

    return payload


def build_one_xm_payload(
    job: Mapping[str, Any],
    assets: list[Mapping[str, Any]] | None = None,
    *,
    file_to_data_url_fn: Callable[[str], str] = file_to_data_url,
) -> dict:
    """Compatibility wrapper for the AI image workbench payload builder."""
    return build_workbench_one_xm_payload(
        job,
        assets,
        file_to_data_url_fn=file_to_data_url_fn,
    )


DOWNLOAD_USER_AGENT = "Mozilla/5.0 Crawshrimp/AIImageWorkbench"
DOWNLOAD_ACCEPT = "image/avif,image/webp,image/apng,image/svg+xml,image/*,*/*;q=0.8"
DOWNLOAD_SOCKET_TIMEOUT_SECONDS = 60
DOWNLOAD_READ_CHUNK_BYTES = 256 * 1024
DOWNLOAD_CACHE_RETRY_DELAYS_SECONDS = (1.0, 3.0)


def _is_one_xm_proxy_image_url(url: str) -> bool:
    parsed = urlparse(_compact(url))
    return parsed.netloc == "one-xm-proxy.crawshrimp.com" and parsed.path.endswith("/proxy-image")


def _download_with_curl(url: str, target: Path) -> bool:
    curl = shutil.which("curl")
    if not curl:
        return False
    target.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        [
            curl,
            "--http1.1",
            "--fail",
            "--location",
            "--silent",
            "--show-error",
            "--connect-timeout",
            str(DOWNLOAD_SOCKET_TIMEOUT_SECONDS),
            "--retry",
            "2",
            "--retry-delay",
            "2",
            "--output",
            str(target),
            "--header",
            f"User-Agent: {DOWNLOAD_USER_AGENT}",
            "--header",
            f"Accept: {DOWNLOAD_ACCEPT}",
            url,
        ],
        check=True,
    )
    return True


def _stream_download_with_urllib(url: str, target: Path) -> None:
    request = urllib.request.Request(
        url,
        headers={
            "User-Agent": DOWNLOAD_USER_AGENT,
            "Accept": DOWNLOAD_ACCEPT,
        },
    )
    with urllib.request.urlopen(request, timeout=DOWNLOAD_SOCKET_TIMEOUT_SECONDS) as response:
        expected = int(response.headers.get("Content-Length") or 0)
        written = 0
        target.parent.mkdir(parents=True, exist_ok=True)
        with target.open("wb") as handle:
            while True:
                if expected > 0 and written >= expected:
                    break
                read_size = min(DOWNLOAD_READ_CHUNK_BYTES, expected - written) if expected > 0 else DOWNLOAD_READ_CHUNK_BYTES
                chunk = response.read(read_size)
                if not chunk:
                    break
                handle.write(chunk)
                written += len(chunk)
        if expected > 0 and written < expected:
            raise http.client.IncompleteRead(b"", expected - written)


def _default_downloader(url: str, target: Path) -> None:
    urllib_error: Exception | None = None
    try:
        _stream_download_with_urllib(url, target)
        return
    except Exception as exc:
        urllib_error = exc
        target.unlink(missing_ok=True)
        if _is_one_xm_proxy_image_url(url):
            raise
    if _download_with_curl(url, target):
        return
    if urllib_error is not None:
        raise urllib_error
    raise RuntimeError("no downloader available")


def _is_transient_download_error(exc: Exception) -> bool:
    if isinstance(exc, subprocess.CalledProcessError):
        return True
    if isinstance(exc, urllib.error.HTTPError):
        return int(exc.code or 0) in {408, 425, 429, 500, 502, 503, 504}
    if isinstance(exc, (TimeoutError, ConnectionError, ssl.SSLError, http.client.IncompleteRead)):
        return True
    if isinstance(exc, urllib.error.URLError):
        reason = exc.reason
        if isinstance(reason, (TimeoutError, ConnectionError, OSError, ssl.SSLError)):
            return True
    return bool(re.search(
        r"unexpected_eof|eof occurred|connection (?:reset|aborted)|"
        r"timed out|timeout|temporary failure|(?:status code|http)\s*(?:502|503|504)\b",
        _compact(exc).lower(),
    ))


def _download_cache_image(
    url: str,
    target: Path,
    downloader: Callable[[str, Path], None],
) -> None:
    retry_delays = DOWNLOAD_CACHE_RETRY_DELAYS_SECONDS
    for attempt in range(len(retry_delays) + 1):
        try:
            downloader(url, target)
            return
        except Exception as exc:
            target.unlink(missing_ok=True)
            if attempt >= len(retry_delays) or not _is_transient_download_error(exc):
                raise
            time.sleep(retry_delays[attempt])


def _extension_from_url(url: str, fallback: str = ".png") -> str:
    suffix = Path(urlparse(url).path).suffix.lower()
    if suffix in {".png", ".jpg", ".jpeg", ".webp"}:
        return suffix
    guessed = mimetypes.guess_extension(mimetypes.guess_type(url)[0] or "")
    return guessed if guessed in {".png", ".jpg", ".jpeg", ".webp"} else fallback


def _download_outputs(image_urls: list[str], output_dir: Path, downloader: Callable[[str, Path], None]) -> list[str]:
    files: list[str] = []
    try:
        output_dir.mkdir(parents=True, exist_ok=True)
    except Exception as exc:
        raise DownloadOutputsError(str(exc), files) from exc
    for index, url in enumerate(image_urls, start=1):
        suffix = _extension_from_url(url)
        target: Path | None = None
        try:
            target = _unique_path(output_dir / f"result-{index:02d}{suffix}")
            downloader(url, target)
            _validate_downloaded_image(target)
        except Exception as exc:
            if target is not None and target.exists():
                target.unlink()
            raise DownloadOutputsError(str(exc), files) from exc
        files.append(str(target))
    return files


def _validate_downloaded_image(path: Path) -> None:
    try:
        header = path.read_bytes()[:16]
    except FileNotFoundError as exc:
        raise ValueError(f"downloaded image file is missing: {path.name}") from exc
    if header.startswith(b"\x89PNG\r\n\x1a\n"):
        return
    if header.startswith(b"\xff\xd8\xff"):
        return
    if header[:4] == b"RIFF" and header[8:12] == b"WEBP":
        return
    raise ValueError(f"downloaded file is not a supported image: {path.name}")


def _unique_path(path: Path) -> Path:
    if not path.exists():
        return path
    for index in range(1, 10_000):
        candidate = path.with_name(f"{path.stem}-{index}{path.suffix}")
        if not candidate.exists():
            return candidate
    raise RuntimeError(f"Cannot allocate unique file name for {path.name}")


def _file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _same_file_content(left: Path, right: Path) -> bool:
    try:
        if left.samefile(right):
            return True
    except OSError:
        pass
    try:
        left_stat = left.stat()
        right_stat = right.stat()
    except OSError:
        return False
    if not left_stat.st_size or left_stat.st_size != right_stat.st_size:
        return False
    try:
        return _file_sha256(left) == _file_sha256(right)
    except OSError:
        return False


def _existing_same_content_path(target_dir: Path, source: Path) -> Path | None:
    try:
        candidates = [
            item for item in target_dir.iterdir()
            if item.is_file()
            and item != source
            and not item.name.startswith(".")
            and item.suffix.lower() == source.suffix.lower()
        ]
    except OSError:
        candidates = []
    if source.is_file() and target_dir in source.parents and not source.name.startswith("."):
        candidates.insert(0, source)
    candidates.sort(key=lambda item: item.name)
    for candidate in candidates:
        if _same_file_content(candidate, source):
            return candidate
    return None


def _sanitize_error(value: Any, secrets: list[str] | None = None) -> str:
    text = _compact(value)
    for secret in secrets or []:
        if secret:
            text = text.replace(secret, "[redacted]")
    text = re.sub(r"data:image/[^,\s]+,[^\s]+", "[data-url-redacted]", text, flags=re.IGNORECASE)
    text = re.sub(r"(?i)api[_-]?key\s*=\s*[^\s,;]+", "[api-key-redacted]", text)
    text = re.sub(r"(?i)webhook[_-]?secret\s*=\s*[^\s,;]+", "[webhook-secret-redacted]", text)
    text = re.sub(r"(?i)webhook[_-]?secret", "webhook-secret-redacted", text)
    return text[:500]


def _safe_summary(result: Mapping[str, Any], output_files: list[str], tier: str) -> dict:
    return {
        "ok": bool(result.get("ok")),
        "run_uid": _compact(result.get("run_uid")),
        "model_key_tier": tier,
        "task_id": _compact(result.get("task_id")),
        "poll_url": _compact(result.get("poll_url")),
        "image_urls": [str(url) for url in result.get("image_urls") or []],
        "output_files": output_files,
        "error": _sanitize_error(result.get("error")),
        **({"error_code": result["error_code"]} if result.get("error_code") else {}),
        "submission_retries_managed": bool(result.get("submission_retries_managed")),
        "submission_attempts": int(result.get("submission_attempts") or (result.get("raw") or {}).get("submission_attempts") or 0),
        "submission_retry_history": result.get("submission_retry_history") or (result.get("raw") or {}).get("submission_retry_history") or [],
        "warning": "",
        "create_attempts": int(result.get("create_attempts") or 0),
        "poll_attempts": int(result.get("poll_attempts") or 0),
        "compensation_attempts": int(result.get("compensation_attempts") or 0),
    }


def _now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _string_list(value: Any) -> list[str]:
    if not isinstance(value, list):
        return []
    return [str(item) for item in value if str(item or "").strip()]


def _append_unique(existing: list[str], additions: list[str]) -> list[str]:
    result: list[str] = []
    seen: set[str] = set()
    for item in [*existing, *additions]:
        value = str(item or "").strip()
        if not value or value in seen:
            continue
        result.append(value)
        seen.add(value)
    return result


def _normalized_edit_source(params: Mapping[str, Any]) -> dict[str, str]:
    source = params.get("edit_source")
    if not isinstance(source, Mapping):
        return {}
    result = {
        "job_uid": _compact(source.get("job_uid")),
        "run_uid": _compact(source.get("run_uid")),
        "result_key": _compact(source.get("result_key")),
    }
    return result if result["result_key"] else {}


def _workbench_input_snapshot(params: Mapping[str, Any]) -> dict[str, Any]:
    return {"main_image_path": _compact(params.get("main_image_path")),
            "reference_image_paths": _string_list(params.get("reference_image_paths")),
            **{key: snapshot_params(params)[key] for key in ("input_assets", "main_image_paths") if key in params}}


def _generation_snapshot(job, params, prompt=None, count=None):
    return {"schema_version": 2, "prompt": job.get('prompt', '') if prompt is None else prompt,
            "model_key": job.get('model_key', 'gpt-image-2'), "output_dir": job.get('output_dir', ''),
            "params": {**_workbench_input_snapshot(params), **snapshot_params(params),
                       **({'input_assets': job['_resolved_input_assets']} if '_resolved_input_assets' in job else {}),
                       **({'n': count} if count is not None else {})},
            "connection": dict(job.get('_connection_info') or {})}


def _attach_connection(job, settings, key, tier):
    info = connection_info(job.get('model_key') or 'gpt-image-2', settings, key, tier)
    expected = _params(job).get('expected_connection_version')
    if expected and expected != info['version']:
        raise ValueError('连接配置已变化，请检查并确认使用当前配置后再生成')
    return {**job, '_connection_info': info}


def _legacy_run_from_summary(job: Mapping[str, Any], summary: Mapping[str, Any]) -> dict | None:
    output_files = _string_list(summary.get("output_files"))
    image_urls = _string_list(summary.get("image_urls"))
    if not output_files and not image_urls:
        return None
    params = _params(job)
    return {
        "run_uid": "legacy",
        "created_at": _compact(job.get("updated_at") or job.get("created_at")),
        "prompt": _compact(job.get("prompt") or params.get("prompt")),
        "model_key": _compact(job.get("model_key") or params.get("model") or "gpt-image-2"),
        "model_key_tier": _compact(summary.get("model_key_tier")),
        "size": _compact(params.get("size")),
        "ratio": _compact(params.get("ratio")),
        "status": _compact(job.get("status") or "completed"),
        "task_id": _compact(summary.get("task_id")),
        "poll_url": _compact(summary.get("poll_url")),
        "image_urls": image_urls,
        "output_files": output_files,
        "warning": _compact(summary.get("warning")),
        "error": _compact(summary.get("error")),
    }


def _merge_run_summary(job: Mapping[str, Any], latest_summary: Mapping[str, Any], *, status: str) -> dict:
    previous_summary = job.get("summary") if isinstance(job.get("summary"), Mapping) else {}
    previous_runs = [
        dict(run)
        for run in previous_summary.get("runs") or []
        if isinstance(run, Mapping)
    ]
    if not previous_runs:
        legacy_run = _legacy_run_from_summary(job, previous_summary)
        if legacy_run:
            previous_runs.append(legacy_run)

    params = _params(job)
    output_files = _string_list(latest_summary.get("output_files"))
    image_urls = _string_list(latest_summary.get("image_urls"))
    run_record = {
        "run_uid": _compact(latest_summary.get("run_uid") or latest_summary.get("task_id")) or f"run-{len(previous_runs) + 1}",
        "created_at": job.get("_started_at") or _now_iso(),
        "completed_at": _now_iso(),
        "elapsed_seconds": round(time.monotonic() - job.get("_started_monotonic", time.monotonic()), 3),
        "prompt": _compact(job.get("prompt") or params.get("prompt")),
        "model_key": _compact(job.get("model_key") or params.get("model") or "gpt-image-2"),
        "model_key_tier": _compact(latest_summary.get("model_key_tier")),
        "size": _compact(params.get("size")),
        "ratio": _compact(params.get("ratio")),
        "quality": _compact(params.get('quality')),
        "response_format": _compact(params.get('response_format') or params.get('output_format')),
        "requested_count": _requested_image_count(job),
        "input_params": _workbench_input_snapshot(params),
        "generation_snapshot": _generation_snapshot(job, params),
        "connection": dict(job.get("_connection_info") or {}),
        "status": status,
        "task_id": _compact(latest_summary.get("task_id")),
        "poll_url": _compact(latest_summary.get("poll_url")),
        "image_urls": image_urls,
        "output_files": output_files,
        "warning": _compact(latest_summary.get("warning")),
        "error": _compact(latest_summary.get("error")),
        **({"error_code": latest_summary["error_code"]} if latest_summary.get("error_code") else {}),
        "submission_attempts": latest_summary.get("submission_attempts", 0),
        "submission_retry_history": latest_summary.get("submission_retry_history", []),
    }
    edit_source = _normalized_edit_source(params)
    if edit_source:
        run_record["edit_source"] = edit_source

    merged = {
        **dict(latest_summary),
        "image_urls": _append_unique(_string_list(previous_summary.get("image_urls")), image_urls),
        "output_files": _append_unique(_string_list(previous_summary.get("output_files")), output_files),
        "runs": [*previous_runs, run_record],
    }
    if isinstance(previous_summary.get("result_cache"), Mapping):
        merged["result_cache"] = dict(previous_summary["result_cache"])
    return merged


def _record_workbench_failed_run(
    job: Mapping[str, Any],
    run_uid: str,
    error: Any,
    *,
    tier: str = "",
    secrets: list[str] | None = None,
) -> str:
    message = _sanitize_error(error, secrets)
    summary = _safe_summary(
        {
            "ok": False,
            "run_uid": run_uid,
            "error": message,
            "error_code": "LOCAL_VALIDATION_FAILED",
        },
        [],
        tier,
    )
    _save_direct_image_run(job, summary, status="failed")
    return message


def _save_direct_image_run(
    job: Mapping[str, Any],
    run_summary: Mapping[str, Any],
    *,
    status: str,
    receipt: Mapping[str, Any] | None = None,
) -> dict:
    uid = job["job_uid"]
    with _workbench_job_lock(uid):
        latest = data_sink.get_ai_image_job(uid) or job
        previous = dict(latest.get("summary") or {})
        if receipt is not None:
            run_uid = run_summary["run_uid"]
            previous["runs"] = [run for run in previous.get("runs") or [] if run.get("run_uid") != run_uid]
        summary = _merge_run_summary({**job, "summary": previous}, run_summary, status=status)
        if receipt is not None:
            summary["buyer_show_submission"] = receipt
            summary["runs"][-1]["idempotency_key"] = receipt.get("idempotency_key", "")
        data_sink.update_ai_image_job(uid, {"status": status, "summary": summary})
    return summary


def _workbench_job_lock(job_uid: str) -> threading.RLock:
    uid = _compact(job_uid)
    with _WORKBENCH_JOB_LOCKS_GUARD:
        lock = _WORKBENCH_JOB_LOCKS.get(uid)
        if lock is None:
            lock = threading.RLock()
            _WORKBENCH_JOB_LOCKS[uid] = lock
        return lock


def _workbench_job_is_active(job: Mapping[str, Any]) -> bool:
    active_statuses = {"queued", "running"}
    if _compact(job.get("status")).lower() in active_statuses:
        return True
    summary = job.get("summary") if isinstance(job.get("summary"), Mapping) else {}
    return any(
        _workbench_run_needs_query(run)
        for run in summary.get("runs") or []
        if isinstance(run, Mapping)
    )


def _nested_string_values(value: Any):
    if isinstance(value, str):
        yield value
        return
    if isinstance(value, Mapping):
        for item in value.values():
            yield from _nested_string_values(item)
        return
    if isinstance(value, (list, tuple, set)):
        for item in value:
            yield from _nested_string_values(item)


def _workbench_job_cache_files(job: Mapping[str, Any]) -> list[Path]:
    uid = _compact(job.get("job_uid"))
    cache_root = runtime_paths.child_dir("ai-image-cache").resolve(strict=False)
    uid_prefix = uid[:8]
    marker = f"-{uid_prefix}-" if uid_prefix else ""
    payload = {
        "job": dict(job),
        "assets": data_sink.list_ai_image_assets(uid),
        "canvases": data_sink.list_ai_image_canvases(uid),
    }
    candidates: set[Path] = set()
    for raw_value in _nested_string_values(payload):
        value = _compact(raw_value)
        if not value or value.startswith(("http://", "https://", "data:")):
            continue
        candidate = Path(value).expanduser().resolve(strict=False)
        if marker and marker in candidate.name and candidate.is_relative_to(cache_root) and (candidate.is_file() or candidate.is_symlink()):
            candidates.add(candidate)

    if marker:
        for candidate in cache_root.iterdir():
            resolved = candidate.resolve(strict=False)
            if marker in candidate.name and resolved.is_relative_to(cache_root) and (candidate.is_file() or candidate.is_symlink()):
                candidates.add(resolved)
    return sorted(candidates, key=lambda path: str(path))


def delete_workbench_job(job_uid: str) -> dict:
    uid = _compact(job_uid)
    if not uid:
        raise ValueError("AI image job not found")
    with _workbench_job_lock(uid):
        job = data_sink.get_ai_image_job(uid)
        if not job:
            raise ValueError(f"AI image job not found: {uid}")
        if _workbench_job_is_active(job):
            raise ActiveAiImageJobError("任务生成中，完成或失败后可删除")

        cache_files = _workbench_job_cache_files(job)
        failed: list[str] = []
        deleted = 0
        for path in cache_files:
            existed = path.exists() or path.is_symlink()
            try:
                path.unlink(missing_ok=True)
                if existed:
                    deleted += 1
            except OSError as exc:
                failed.append(f"{path.name}: {exc}")
        if failed:
            raise RuntimeError("本地图片缓存清理失败，请稍后重试")
        if not data_sink.delete_ai_image_job(uid):
            raise ValueError(f"AI image job not found: {uid}")
        return {
            "ok": True,
            "job_uid": uid,
            "deleted_cache_files": deleted,
        }


def _provider_error(task: Mapping[str, Any], fallback: str) -> str:
    error = task.get("error") if isinstance(task, Mapping) else None
    if isinstance(error, Mapping):
        return _compact(error.get("message") or error.get("code")) or fallback
    return _compact(task.get("message") if isinstance(task, Mapping) else "") or fallback


def _workbench_run_patch(
    task: Mapping[str, Any],
    *,
    fallback_status: str = "queued",
    requested_count: int = 1,
    existing_handle: str = "",
) -> dict[str, Any]:
    provider_status = _compact(task.get("status")).lower() or fallback_status
    task_id = _compact(task.get("task_id") or task.get("id"))
    poll_url = _compact(task.get("poll_url")) or (f"/images/tasks/{task_id}" if task_id else "")
    try:
        poll_after = float(task.get("poll_after") or 5)
    except (TypeError, ValueError):
        poll_after = 5.0
    patch: dict[str, Any] = {
        **({"submission_attempts": task["submission_attempts"], "submission_retry_history": task.get("submission_retry_history", [])} if task.get("submission_attempts") else {}),
        "provider_status": provider_status,
        "poll_after": max(0.0, poll_after),
    }
    if task_id:
        patch["task_id"] = task_id
    if poll_url:
        patch["poll_url"] = poll_url
    if provider_status in SUCCESS_STATUSES:
        urls = extract_image_urls(task)[:max(1, int(requested_count or 1))]
        if urls:
            patch.update({"status": "completed", "image_urls": urls, "error": "", "warning": ""})
        elif poll_url or existing_handle:
            patch.update({"status": "running", "image_urls": [], "error": "",
                          "warning": "已收到成功状态，正在等待图片回执"})
        else:
            patch.update(_unknown_submission_patch("Provider 回执显示成功，但没有图片或任务句柄"))
    elif provider_status in FAILED_STATUSES:
        patch.update({
            "status": "failed",
            "image_urls": [],
            "error": _provider_error(task, f"1XM task {provider_status}"),
        })
    else:
        patch["status"] = "running" if provider_status == "running" else "queued"
    return patch


def _workbench_run_needs_query(run: Mapping[str, Any]) -> bool:
    status = _compact(run.get("status")).lower()
    if status in {"queued", "running"}:
        return True
    # Older versions marked success with an empty result as completed.
    return (status == "completed" and bool(run.get("task_id") or run.get("poll_url"))
            and not (run.get("image_urls") or run.get("output_files")))


def _is_transient_workbench_failure(error: Any) -> bool:
    value = _compact(error).lower()
    return bool(re.search(
        r"(?:status code|http)\s*(?:502|503|504)\b|"
        r"bad gateway|service unavailable|gateway timeout|upstream timeout|timed out|timeout",
        value,
    ))


def _workbench_retry_payload(job: Mapping[str, Any], run: Mapping[str, Any]) -> dict[str, Any]:
    snapshot = run.get("generation_snapshot") or {}
    current_params = snapshot.get("params") if snapshot.get("schema_version") == 2 else _params(job)
    input_params = run.get("input_params") if isinstance(run.get("input_params"), Mapping) else {}
    params = {
        **current_params,
        **input_params,
        "size": _compact(run.get("size")) or current_params.get("size"),
        "ratio": _compact(run.get("ratio")) or current_params.get("ratio"),
        "quality": _compact(run.get("quality")) or current_params.get("quality"),
        "response_format": _compact(run.get("response_format")) or current_params.get("response_format"),
        "n": int(run.get("requested_count") or 1),
        "model_key_tier": _compact(run.get("model_key_tier")) or current_params.get("model_key_tier"),
        "main_image_path": _compact(input_params.get("main_image_path")),
        "reference_image_paths": _string_list(input_params.get("reference_image_paths")),
    }
    model = _compact(run.get("model_key") or job.get("model_key") or params.get("model") or "gpt-image-2")
    payload = build_workbench_one_xm_payload(
        {
            **dict(job),
            "model_key": model,
            "prompt": _compact(run.get("prompt")),
            "params": params,
        },
        data_sink.list_ai_image_assets(_compact(job.get("job_uid"))),
    )
    if is_gemini_model(model):
        payload.pop("n", None)
    else:
        payload["n"] = int(run.get("requested_count") or 1)
    return payload


def _retry_transient_workbench_failure(
    job: Mapping[str, Any],
    run: Mapping[str, Any],
    failure_patch: Mapping[str, Any],
    client: OneXMImageClient,
) -> dict[str, Any] | None:
    error = _compact(failure_patch.get("error"))
    try:
        retry_count = max(0, int(run.get("retry_count") or 0))
    except (TypeError, ValueError):
        retry_count = 0
    if not _is_transient_workbench_failure(error) or retry_count >= WORKBENCH_TRANSIENT_RETRY_LIMIT:
        return None

    next_retry_count = retry_count + 1
    history = [
        dict(item)
        for item in (run.get("retry_history") or [])
        if isinstance(item, Mapping)
    ]
    history.append({
        "retry_index": next_retry_count,
        "task_id": _compact(failure_patch.get("task_id") or run.get("task_id")),
        "poll_url": _compact(failure_patch.get("poll_url") or run.get("poll_url")),
        "provider_status": _compact(failure_patch.get("provider_status") or run.get("provider_status")),
        "error": error,
        "failed_at": _now_iso(),
    })
    return _submit_workbench_attempt(
        _compact(job.get('job_uid')), run, client, _workbench_retry_payload(job, run),
        f"ai_image_{_compact(job.get('job_uid'))}_{_compact(run.get('run_uid'))}_retry_{next_retry_count}",
        {'retry_count': next_retry_count, 'retry_history': history, 'last_retry_error': error},
    )


def _rebuild_workbench_summary(summary: Mapping[str, Any], runs: list[dict[str, Any]]) -> tuple[dict, str]:
    image_urls: list[str] = []
    output_files: list[str] = []
    for run in runs:
        image_urls = _append_unique(image_urls, _string_list(run.get("image_urls")))
        output_files = _append_unique(output_files, _string_list(run.get("output_files")))
    statuses = {_compact(run.get("status")).lower() for run in runs}
    if statuses & {"queued", "running"}:
        job_status = "running"
    elif "completed" in statuses:
        job_status = "completed"
    elif runs:
        job_status = "failed"
    else:
        job_status = "draft"
    latest_handle = next((run for run in reversed(runs) if run.get("task_id") or run.get("poll_url")), {})
    rebuilt = {
        **dict(summary),
        "ok": "completed" in statuses,
        "partial_success": "completed" in statuses and "failed" in statuses,
        "completed_runs": sum(run.get("status") == "completed" for run in runs),
        "failed_runs": sum(run.get("status") == "failed" for run in runs),
        "requested_images": sum(int(run.get("requested_count") or 1) for run in runs),
        "returned_images": len(image_urls),
        "runs": runs,
        "image_urls": image_urls,
        "output_files": output_files,
        "task_id": _compact(latest_handle.get("task_id")),
        "poll_url": _compact(latest_handle.get("poll_url")),
    }
    return rebuilt, job_status


def _same_workbench_attempt(current: Mapping[str, Any], expected: Mapping[str, Any]) -> bool:
    return all(current.get(key, default) == expected.get(key, default) for key, default in (
        ('generation', 0), ('task_id', ''), ('poll_url', ''), ('status', ''),
    ))


def _update_workbench_run(job_uid: str, run_uid: str, patch: Mapping[str, Any], *,
                          expected_run: Mapping[str, Any] | None = None, restart: bool = False) -> dict:
    with _workbench_job_lock(job_uid):
        job = data_sink.get_ai_image_job(job_uid)
        if not job:
            raise ValueError(f"AI image job not found: {job_uid}")
        summary = dict(job.get("summary") or {})
        runs = [dict(run) for run in summary.get("runs") or [] if isinstance(run, Mapping)]
        run_index = next((index for index, run in enumerate(runs) if _compact(run.get("run_uid")) == run_uid), -1)
        if run_index < 0:
            raise ValueError(f"AI image run not found: {run_uid}")
        current = runs[run_index]
        if expected_run is not None and not _same_workbench_attempt(current, expected_run):
            return job
        if not restart and current.get('status') in {'completed', 'failed'} and patch.get('status', current['status']) != current['status']:
            return job
        runs[run_index] = {**runs[run_index], **dict(patch)}
        if patch.get('status') in {'completed', 'failed'}:
            runs[run_index]['completed_at'] = _now_iso()
            try:
                started = datetime.fromisoformat(str(current.get('created_at')).replace('Z', '+00:00'))
                runs[run_index]['elapsed_seconds'] = max(0, round((datetime.now(timezone.utc) - started).total_seconds(), 3))
            except (ValueError, TypeError): pass
        rebuilt, job_status = _rebuild_workbench_summary(summary, runs)
        return data_sink.update_ai_image_job(job_uid, {"status": job_status, "summary": rebuilt})


def _find_workbench_run(job: Mapping[str, Any], run_uid: str) -> dict:
    return next((dict(run) for run in (job.get('summary') or {}).get('runs') or []
                 if run.get('run_uid') == run_uid), {})


def _unknown_submission_patch(error: str) -> dict:
    return {'status': 'failed', 'provider_status': 'unknown', 'error_code': 'UNKNOWN_SUBMIT_RESULT',
            'error': f'提交回执未知，请先核实远端任务；禁止直接重试以避免重复计费。{error}'[:500]}


def _submit_workbench_attempt(job_uid: str, run: Mapping[str, Any], client: OneXMImageClient,
                              payload: Mapping[str, Any], key: str, metadata: Mapping[str, Any] | None = None) -> dict:
    run_uid = _compact(run.get('run_uid'))
    identity = (job_uid, run_uid)
    with _workbench_job_lock(job_uid):
        job = data_sink.get_ai_image_job(job_uid) or {}
        current = _find_workbench_run(job, run_uid)
        if not current or not _same_workbench_attempt(current, run):
            return job
        if current.get('error_code') == 'UNKNOWN_SUBMIT_RESULT':
            raise ValueError('提交回执未知，禁止直接重试以避免重复计费，请先核实远端任务')
        reserved = {**dict(metadata or {}), 'generation': int(current.get('generation') or 0) + 1,
                    'idempotency_key': key, 'submitted_at': _now_iso(), 'status': 'queued',
                    'provider_status': 'submitting', 'task_id': '', 'poll_url': '',
                    'error': '', 'error_code': '', 'image_urls': [], 'output_files': []}
        job = _update_workbench_run(job_uid, run_uid, reserved, expected_run=current, restart=True)
        snapshot = _find_workbench_run(job, run_uid)
        _WORKBENCH_ACTIVE_SUBMISSIONS.add(identity)
    try:
        try:
            task = client.create_task(payload, idempotency_key=key, timeout=30, request_retries=3)
            result = _workbench_run_patch(task, requested_count=int(run.get('requested_count') or 1))
            if result.get('status') in {'queued', 'running'} and not (result.get('task_id') or result.get('poll_url')):
                result = _unknown_submission_patch('Provider 未返回任务句柄')
        except RejectedOneXMImageError as exc:
            result = {'status': 'failed', 'provider_status': 'failed', 'error': _sanitize_error(exc, [getattr(client, 'api_key', '')]),
                      'submission_attempts': getattr(exc, 'submission_attempts', 0),
                      'submission_retry_history': getattr(exc, 'submission_retry_history', [])}
        except Exception as exc:
            result = _unknown_submission_patch(_sanitize_error(exc, [getattr(client, 'api_key', '')]))
        return _update_workbench_run(job_uid, run_uid, result, expected_run=snapshot)
    finally:
        with _workbench_job_lock(job_uid):
            _WORKBENCH_ACTIVE_SUBMISSIONS.discard(identity)


def _workbench_poll_error_patch(run: Mapping[str, Any], exc: Exception, api_key: str) -> dict:
    """A failed status query is not evidence that the provider task failed."""
    failures = int(run.get("poll_error_count") or 0) + 1
    return {
        **({"status": "running"} if run.get("status") == "completed" else {}),
        "poll_error_count": failures,
        "poll_after": min(60, 5 * (2 ** min(failures - 1, 4))),
        "last_poll_error": _sanitize_error(exc, [api_key]),
    }


def poll_workbench_run(
    job_uid: str,
    run_uid: str,
    client: OneXMImageClient,
    *,
    sleep_fn: Callable[[float], None] = time.sleep,
    stop_event: threading.Event | None = None,
) -> dict:
    while True:
        if stop_event is not None and stop_event.is_set():
            return {'ok': False, 'stopped': True}
        job = data_sink.get_ai_image_job(job_uid)
        if not job:
            return {"ok": False, "job_uid": job_uid, "run_uid": run_uid, "error": "AI image job not found"}
        run = next((
            dict(item)
            for item in (job.get("summary") or {}).get("runs") or []
            if isinstance(item, Mapping) and _compact(item.get("run_uid")) == run_uid
        ), None)
        if not run:
            return {"ok": False, "job_uid": job_uid, "run_uid": run_uid, "error": "AI image run not found"}
        if not _workbench_run_needs_query(run):
            return {"ok": run.get("status") == "completed", "job_uid": job_uid, "run_uid": run_uid, "run": run}
        poll_url = _compact(run.get("poll_url") or run.get("task_id"))
        if not poll_url:
            with _workbench_job_lock(job_uid):
                if (job_uid, run_uid) in _WORKBENCH_ACTIVE_SUBMISSIONS:
                    return {'ok': False, 'submitting': True}
                updated = _update_workbench_run(job_uid, run_uid,
                    _unknown_submission_patch('未找到可恢复的远端任务句柄'), expected_run=run)
            return {"ok": False, "job_uid": job_uid, "run_uid": run_uid, "job": updated}
        try:
            wait_seconds = max(0.0, float(run.get("poll_after") or 5))
        except (TypeError, ValueError):
            wait_seconds = 5.0
        if stop_event is not None:
            if stop_event.wait(wait_seconds):
                return {'ok': False, 'stopped': True}
        else:
            sleep_fn(wait_seconds)
        updated = None
        try:
            current = client.get_task(poll_url)
            patch = _workbench_run_patch(
                current,
                fallback_status=_compact(run.get("provider_status")) or "queued",
                requested_count=int(run.get("requested_count") or 1),
                existing_handle=poll_url,
            )
            if patch.get("status") == "failed" and (stop_event is None or not stop_event.is_set()):
                updated = _retry_transient_workbench_failure(job, run, patch, client)
            patch.update({"poll_error_count": 0, "last_poll_error": ""})
        except (OneXMImageError, OSError, http.client.HTTPException) as exc:
            patch = _workbench_poll_error_patch(run, exc, client.api_key)
        except Exception as exc:
            patch = {
                "status": "failed",
                "provider_status": "failed",
                "error": _sanitize_error(exc, [client.api_key]),
            }
        if updated is None:
            updated = _update_workbench_run(job_uid, run_uid, patch, expected_run=run)
        latest_run = next(
            (item for item in (updated.get("summary") or {}).get("runs") or [] if item.get("run_uid") == run_uid),
            {},
        )
        if latest_run.get("status") in {"completed", "failed"}:
            return {
                "ok": latest_run.get("status") == "completed",
                "job_uid": job_uid,
                "run_uid": run_uid,
                "run": latest_run,
                "job": updated,
            }


def refresh_workbench_run_once(
    job_uid: str,
    run_uid: str = "",
    *,
    settings: Mapping[str, Any] | None = None,
    client_factory: Callable[..., OneXMImageClient] = OneXMImageClient,
) -> dict:
    uid = _compact(job_uid)
    if not uid:
        return {}
    job = data_sink.get_ai_image_job(uid)
    if not job:
        return {}
    summary = job.get("summary") if isinstance(job.get("summary"), Mapping) else {}
    runs = [dict(run) for run in summary.get("runs") or [] if isinstance(run, Mapping)]
    target_run_uid = _compact(run_uid)
    target_runs = [
        run
        for run in runs
        if (
            (target_run_uid and _compact(run.get("run_uid")) == target_run_uid)
            or (
                not target_run_uid
                and _workbench_run_needs_query(run)
            )
        )
    ]
    if not target_runs:
        return job

    resolved_settings = dict(settings or {})
    if not resolved_settings:
        from core.api_server import _resolve_one_xm_settings

        resolved_settings = _resolve_one_xm_settings()

    updated_job = job
    for run in target_runs:
        if not _workbench_run_needs_query(run):
            continue
        poll_url = _compact(run.get("poll_url") or run.get("task_id"))
        if not poll_url:
            continue
        run_job = {
            **dict(updated_job),
            "model_key": _compact(run.get("model_key") or updated_job.get("model_key")),
            "model_key_tier": _compact(run.get("model_key_tier")),
            "size": _compact(run.get("size")),
            "params": {
                **_params(updated_job),
                "model_key_tier": _compact(run.get("model_key_tier")) or _params(updated_job).get("model_key_tier"),
                "size": _compact(run.get("size")) or _params(updated_job).get("size"),
            },
        }
        _, api_key = select_model_key(run_job, resolved_settings)
        client = create_image_client(run_job, resolved_settings, api_key, legacy_factory=client_factory)
        try:
            current = client.get_task(poll_url)
        except (OneXMImageError, OSError, http.client.HTTPException) as exc:
            updated_job = _update_workbench_run(
                uid, _compact(run.get("run_uid")), _workbench_poll_error_patch(run, exc, api_key), expected_run=run,
            )
            continue
        patch = _workbench_run_patch(
            current,
            fallback_status=_compact(run.get("provider_status")) or "queued",
            requested_count=int(run.get("requested_count") or 1),
            existing_handle=poll_url,
        )
        patch.update({"poll_error_count": 0, "last_poll_error": ""})
        if patch.get("status") == "failed" and _is_transient_workbench_failure(patch.get("error")):
            patch = {
                "provider_status": patch.get("provider_status") or run.get("provider_status") or "running",
                "poll_after": patch.get("poll_after") or run.get("poll_after") or 5,
                "last_refresh_error": patch.get("error") or "",
            }
            if patch["provider_status"] in FAILED_STATUSES:
                patch["provider_status"] = "running"
        updated_job = _update_workbench_run(uid, _compact(run.get("run_uid")), patch, expected_run=run)
    return updated_job


def retry_workbench_run(
    job_uid: str,
    run_uid: str,
    *,
    settings: Mapping[str, Any] | None = None,
    client_factory: Callable[..., OneXMImageClient] = OneXMImageClient,
    poll_submitter: Callable[..., Any] | None = None,
) -> dict:
    job = data_sink.get_ai_image_job(job_uid)
    if not job:
        raise ValueError(f"AI image job not found: {job_uid}")
    run = next((
        dict(item)
        for item in (job.get("summary") or {}).get("runs") or []
        if isinstance(item, Mapping) and _compact(item.get("run_uid")) == run_uid
    ), None)
    if not run:
        raise ValueError(f"AI image run not found: {run_uid}")
    if _compact(run.get("status")).lower() != "failed":
        raise ValueError("只有失败的生图队列可以重试")
    if run.get('error_code') == 'UNKNOWN_SUBMIT_RESULT':
        raise ValueError('提交回执未知，禁止直接重试以避免重复计费，请先核实远端任务')

    resolved_settings = dict(settings or {})
    if not resolved_settings:
        from core.api_server import _resolve_one_xm_settings

        resolved_settings = _resolve_one_xm_settings()
    retry_job = {
        **dict(job),
        "model_key": _compact(run.get("model_key") or job.get("model_key")),
        "params": {
            **_params(job),
            "model_key_tier": _compact(run.get("model_key_tier")) or _params(job).get("model_key_tier"),
        },
    }
    _, api_key = select_model_key(retry_job, resolved_settings)
    client = create_image_client(retry_job, resolved_settings, api_key, legacy_factory=client_factory)
    manual_retry_count = max(0, int(run.get("manual_retry_count") or 0)) + 1
    manual_retry_history = [
        dict(item)
        for item in (run.get("manual_retry_history") or [])
        if isinstance(item, Mapping)
    ]
    manual_retry_history.append({
        "retry_index": manual_retry_count,
        "task_id": _compact(run.get("task_id")),
        "error": _compact(run.get("error")),
        "retried_at": _now_iso(),
    })

    updated = _submit_workbench_attempt(
        job_uid, run, client, _workbench_retry_payload(job, run),
        f"ai_image_{job_uid}_{run_uid}_manual_retry_{manual_retry_count}",
        {'retry_count': 0, 'manual_retry_count': manual_retry_count,
         'manual_retry_history': manual_retry_history, 'last_retry_error': _compact(run.get('error'))},
    )
    latest_run = next(
        (item for item in (updated.get("summary") or {}).get("runs") or [] if item.get("run_uid") == run_uid),
        {},
    )
    accepted = latest_run.get("status") in {"queued", "running", "completed"}
    if latest_run.get("status") in {"queued", "running"}:
        _schedule_workbench_poll(job_uid, run_uid, client, poll_submitter=poll_submitter)
    return {
        "ok": accepted,
        "accepted": accepted,
        "job_uid": job_uid,
        "run_uid": run_uid,
        "run": latest_run,
        "job": updated,
    }


def _schedule_workbench_poll(job_uid: str, run_uid: str, client: OneXMImageClient, *, poll_submitter=None, stop_event=None) -> bool:
    stop = stop_event if stop_event is not None else _WORKBENCH_STOP
    if stop.is_set():
        return False
    if poll_submitter is not None:
        poll_submitter(poll_workbench_run, job_uid, run_uid, client)
        return True
    identity = (job_uid, run_uid)
    with _WORKBENCH_POLLERS_LOCK:
        if stop.is_set() or identity in _WORKBENCH_POLLERS:
            return False
        _WORKBENCH_POLLERS.add(identity)
    def release(_future=None):
        with _WORKBENCH_POLLERS_LOCK:
            _WORKBENCH_POLLERS.discard(identity)
    try:
        future = _WORKBENCH_POLL_EXECUTOR.submit(poll_workbench_run, job_uid, run_uid, client, stop_event=stop)
        future.add_done_callback(release)
    except BaseException:
        release()
        raise
    return True


def recover_workbench_runs(*, settings=None, client_factory=OneXMImageClient, poll_submitter=None, stop_event=None) -> None:
    for job in data_sink.list_active_ai_image_jobs():
        if stop_event is not None and stop_event.is_set():
            return
        uid = job['job_uid']
        for run in (job.get('summary') or {}).get('runs') or []:
            if not isinstance(run, Mapping) or not _workbench_run_needs_query(run):
                continue
            run_uid = _compact(run.get('run_uid'))
            if not run_uid:
                continue
            if not (run.get('task_id') or run.get('poll_url')):
                with _workbench_job_lock(uid):
                    if (uid, run_uid) not in _WORKBENCH_ACTIVE_SUBMISSIONS:
                        if run.get('provider_status') == 'pending_submission' and not run.get('submitted_at'):
                            patch = {'status': 'failed', 'provider_status': 'interrupted',
                                     'error_code': 'SUBMISSION_INTERRUPTED', 'error': '后端重启前尚未提交，可以重试'}
                        else:
                            patch = _unknown_submission_patch('后端重启前未保存远端提交回执')
                        _update_workbench_run(uid, run_uid, patch, expected_run=run)
                continue
            try:
                resolved = settings
                if resolved is None:
                    from core.api_server import _resolve_one_xm_settings
                    resolved = _resolve_one_xm_settings()
                run_job = {**job, 'model_key': run.get('model_key') or job.get('model_key'),
                           'params': {**_params(job),
                                      'model_key_tier': run.get('model_key_tier') or _params(job).get('model_key_tier'),
                                      'size': run.get('size') or _params(job).get('size')}}
                _, key = select_model_key(run_job, resolved)
                client = create_image_client(run_job, resolved, key, legacy_factory=client_factory)
                _schedule_workbench_poll(uid, run_uid, client, poll_submitter=poll_submitter, stop_event=stop_event)
            except Exception:
                logger.warning('Unable to resume image poll for %s/%s; will retry', uid, run_uid, exc_info=True)


def ensure_workbench_worker_started() -> None:
    global _WORKBENCH_RECOVERY_THREAD, _WORKBENCH_STOP
    with _WORKBENCH_RECOVERY_LOCK:
        if _WORKBENCH_RECOVERY_THREAD and _WORKBENCH_RECOVERY_THREAD.is_alive() and not _WORKBENCH_STOP.is_set():
            return
        data_sink.mark_orphaned_ai_image_jobs_for_review()
        _WORKBENCH_STOP = stop = threading.Event()
        def recover():
            while not stop.is_set():
                try:
                    recover_workbench_runs(stop_event=stop)
                except Exception:
                    logger.exception('AI image recovery tick failed')
                stop.wait(10)
        _WORKBENCH_RECOVERY_THREAD = threading.Thread(target=recover, daemon=True, name='ai-image-recovery')
        _WORKBENCH_RECOVERY_THREAD.start()


def stop_workbench_worker() -> None:
    _WORKBENCH_STOP.set()


def _deduplicated_workbench_batch(job: Mapping[str, Any], request_key: str) -> dict | None:
    runs = [
        dict(run) for run in (job.get("summary") or {}).get("runs") or []
        if isinstance(run, Mapping) and _compact(run.get("request_uid")) == request_key
    ]
    if not runs:
        return None
    return {
        "ok": True,
        "accepted": True,
        "deduplicated": True,
        "job_uid": job["job_uid"],
        "batch_uid": _compact(runs[0].get("batch_uid")),
        "runs": sorted(runs, key=lambda run: int(run.get("batch_index") or 0)),
        "job": dict(job),
    }


def submit_workbench_batch(
    job_uid: str,
    prompts: list[Mapping[str, Any] | str],
    *,
    request_uid: str = "",
    input_snapshot: Mapping[str, Any] | None = None,
    settings: Mapping[str, Any] | None = None,
    client_factory: Callable[..., OneXMImageClient] = OneXMImageClient,
    executor_factory: Callable[..., ThreadPoolExecutor] = ThreadPoolExecutor,
    poll_submitter: Callable[..., Any] | None = None,
) -> dict:
    job = data_sink.get_ai_image_job(job_uid)
    if not job:
        raise ValueError(f"AI image job not found: {job_uid}")
    if input_snapshot is not None:
        job = {**job, **{key: input_snapshot[key] for key in ("title", "prompt", "model_key", "output_dir", "params") if key in input_snapshot}}
    model = _compact(job.get("model_key") or _params(job).get("model") or "gpt-image-2")

    normalized_prompts: list[dict[str, Any]] = []
    for index, item in enumerate(prompts or []):
        source = item if isinstance(item, Mapping) else {"prompt": item}
        prompt = _compact(source.get("prompt"))
        if prompt:
            normalized_prompts.append({
                "title": _compact(source.get("title")) or f"Prompt {index + 1}",
                "prompt": prompt,
                "count": _normalized_batch_requested_count(source, model),
            })
    if not normalized_prompts:
        raise ValueError("请至少提交 1 条 Prompt")
    if len(normalized_prompts) > 100:
        raise ValueError("单次最多提交 100 条 Prompt")

    request_key = _compact(request_uid) or uuid4().hex
    duplicate = _deduplicated_workbench_batch(job, request_key)
    if duplicate:
        return duplicate

    resolved_settings = dict(settings or {})
    if not resolved_settings:
        from core.api_server import _resolve_one_xm_settings

        resolved_settings = _resolve_one_xm_settings()
    tier, api_key = select_model_key(job, resolved_settings)
    job = _attach_connection(job, resolved_settings, api_key, tier)
    client = create_image_client(job, resolved_settings, api_key, legacy_factory=client_factory)
    assets = data_sink.list_ai_image_assets(job_uid)
    job = {**job, "_resolved_input_assets": normalize_inputs(_params(job), assets)}
    params = {**_params(job), "n": 1}
    base_payload = build_workbench_one_xm_payload(
        {**job, "prompt": normalized_prompts[0]["prompt"], "params": params},
        assets,
    )
    batch_uid = uuid4().hex
    created_at = _now_iso()
    batch_runs = []
    for index, prompt_item in enumerate(normalized_prompts):
        batch_runs.append({
            "run_uid": uuid4().hex,
            "batch_uid": batch_uid,
            "batch_index": index,
            "request_uid": request_key,
            "title": prompt_item["title"],
            "prompt": prompt_item["prompt"],
            "requested_count": prompt_item["count"],
            "created_at": created_at,
            "model_key": _compact(job.get("model_key") or base_payload.get("model")),
            "model_key_tier": _compact(params.get("model_key_tier")),
            "size": _compact(params.get("size")),
            "ratio": _compact(params.get("ratio")),
            "quality": _compact(params.get("quality")),
            "response_format": _compact(params.get("response_format") or params.get("output_format")),
            "input_params": _workbench_input_snapshot(params),
            "generation_snapshot": _generation_snapshot(job, params, prompt_item['prompt'], prompt_item['count']),
            "connection": dict(job.get('_connection_info') or {}),
            "status": "queued",
            "provider_status": "pending_submission",
            "task_id": "",
            "poll_url": "",
            "poll_after": 5,
            "retry_count": 0,
            "retry_history": [],
            "image_urls": [],
            "output_files": [],
            "warning": "",
            "error": "",
        })

    with _workbench_job_lock(job_uid):
        latest_job = data_sink.get_ai_image_job(job_uid)
        if not latest_job:
            raise ValueError(f"AI image job not found: {job_uid}")
        # Reserve the request under the same lock as the summary write. The
        # earlier snapshot is only a fast path; concurrent requests can race it.
        duplicate = _deduplicated_workbench_batch(latest_job, request_key)
        if duplicate:
            return duplicate
        latest_summary = dict((latest_job or {}).get("summary") or {})
        previous_runs = [dict(run) for run in latest_summary.get("runs") or [] if isinstance(run, Mapping)]
        if not previous_runs:
            legacy_run = _legacy_run_from_summary(latest_job or job, latest_summary)
            if legacy_run:
                previous_runs.append(legacy_run)
        rebuilt, _ = _rebuild_workbench_summary(latest_summary, [*previous_runs, *batch_runs])
        fields = {key: job[key] for key in ("title", "prompt", "model_key", "output_dir", "params")
                  if input_snapshot is not None and key in input_snapshot}
        data_sink.update_ai_image_job(job_uid, {**fields, "status": "running", "summary": rebuilt})
        _WORKBENCH_ACTIVE_SUBMISSIONS.update((job_uid, run['run_uid']) for run in batch_runs)

    def create_one(run: Mapping[str, Any]) -> dict:
        payload = {**base_payload, 'prompt': compile_input_prompt(run['prompt'], params, normalize_inputs(params, assets))}
        if is_gemini_model(model):
            payload.pop('n', None)
        else:
            payload['n'] = int(run.get('requested_count') or 1)
        updated = _submit_workbench_attempt(job_uid, run, client, payload,
                                          f"ai_image_{job_uid}_{run['run_uid']}")
        latest = _find_workbench_run(updated, run['run_uid'])
        if latest.get('status') in {'queued', 'running'}:
            _schedule_workbench_poll(job_uid, run['run_uid'], client, poll_submitter=poll_submitter)
        return updated

    try:
        with executor_factory(max_workers=min(len(batch_runs), 3 if getattr(client, 'manages_submission_retries', False) else 100)) as executor:
            futures = [executor.submit(create_one, run) for run in batch_runs]
            for future in as_completed(futures):
                future.result()
    finally:
        with _workbench_job_lock(job_uid):
            for run in batch_runs:
                _WORKBENCH_ACTIVE_SUBMISSIONS.discard((job_uid, run['run_uid']))

    final_job = data_sink.get_ai_image_job(job_uid) or job
    final_runs = [
        dict(run)
        for run in (final_job.get("summary") or {}).get("runs") or []
        if isinstance(run, Mapping) and _compact(run.get("batch_uid")) == batch_uid
    ]
    return {
        "ok": any(run.get("status") != "failed" for run in final_runs),
        "accepted": True,
        "deduplicated": False,
        "job_uid": job_uid,
        "batch_uid": batch_uid,
        "runs": sorted(final_runs, key=lambda run: int(run.get("batch_index") or 0)),
        "job": final_job,
    }


def run_job_with_one_xm(
    job_uid: str,
    *,
    settings: Mapping[str, Any] | None = None,
    input_snapshot: Mapping[str, Any] | None = None,
    runner: Callable[..., dict[str, Any]] = run_image_task_until_done,
    downloader: Callable[[str, Path], None] = _default_downloader,
    file_to_data_url_fn: Callable[[str], str] = file_to_data_url,
) -> dict:
    job = data_sink.get_ai_image_job(job_uid)
    if not job:
        raise ValueError(f"AI image job not found: {job_uid}")
    if _params(job).get("workflow") == "buyer_show_ai_generate":
        with _workbench_job_lock(job_uid):
            latest_job = data_sink.get_ai_image_job(job_uid)
            if not latest_job:
                raise ValueError(f"AI image job not found: {job_uid}")
            return _run_direct_image_job(latest_job, settings, input_snapshot, runner, file_to_data_url_fn, buyer_show=True)
    return _run_direct_image_job(job, settings, input_snapshot, runner, file_to_data_url_fn)


def _buyer_show_receipt(job: Mapping[str, Any]) -> dict:
    summary = job.get("summary") or {}
    if summary.get("buyer_show_submission"):
        return dict(summary["buyer_show_submission"])
    if job.get("status") not in {"failed", "running", "completed"}:
        return {}
    # Pre-checkpoint builds saved individual runs and sometimes lost the provider handle.
    old_runs = [run for run in reversed(summary.get("runs") or []) if isinstance(run, Mapping)]
    handle = next((run for run in [summary, *old_runs] if run.get("task_id") or run.get("poll_url")), None)
    last = handle or summary
    if not handle and job.get("status") == "failed":
        # Old clients could discard the status code and handle after a successful POST.
        # Only positive evidence that every attempt was rejected or failed locally permits resubmission.
        def safe_to_resubmit(record):
            if record.get("error_code") in {"LOCAL_VALIDATION_FAILED", "PROVIDER_REJECTED"}:
                return True
            message = _compact(record.get("error"))
            return message == "AI image job prompt is required" or message.startswith((
                "设置菜单未配置 1XM 图片模型 API Key:", "设置菜单未配置图片模型 API Key:",
                "主图文件不存在，请重新选择文件", "参考图文件不存在，请重新选择文件",
            ))

        last = next((run for run in (old_runs or [summary]) if not safe_to_resubmit(run)), None)
        if last is None:
            return {}
    run_uid = last.get("run_uid") or summary.get("run_uid") or uuid4().hex
    return {"status": "query_pending" if handle else "unknown", "run_uid": run_uid,
            "idempotency_key": last.get("idempotency_key") or f"ai_image_{job['job_uid']}_{run_uid}",
            "task_id": last.get("task_id") or "", "poll_url": last.get("poll_url") or "",
            "requested_count": last.get("requested_count") or 1}


def _run_direct_image_job(job, settings, input_snapshot, runner, file_to_data_url_fn, *, buyer_show=False):
    job_uid = job["job_uid"]
    if input_snapshot is not None:
        job = {**job, **{key: input_snapshot[key] for key in ("title", "prompt", "model_key", "output_dir", "params") if key in input_snapshot}}
    previous = job.get("summary") or {}
    receipt = _buyer_show_receipt(job) if buyer_show else {}
    receipt_status = receipt.get("status")
    if receipt_status == "completed" and previous.get("ok") and previous.get("image_urls"):
        return {"ok": True, "job_uid": job_uid, "summary": previous}
    if receipt_status == "rejected":
        receipt = {}
    run_uid = receipt.get("run_uid") or uuid4().hex
    idempotency_key = receipt.get("idempotency_key") or f"ai_image_{job_uid}_{run_uid}"
    if receipt_status in {"submitting", "unknown"}:
        summary = _safe_summary({"run_uid": run_uid, "error_code": "UNKNOWN_SUBMIT_RESULT",
                                 "error": "远端提交回执未知，请核对原任务"}, [], _compact(previous.get("model_key_tier")))
        summary = _save_direct_image_run(job, summary, status="pending_review", receipt={**receipt, "status": "unknown"})
        return {"ok": False, "job_uid": job_uid, "summary": summary}

    resolved_settings = dict(settings or {})
    if not resolved_settings:
        from core.api_server import _resolve_one_xm_settings

        resolved_settings = _resolve_one_xm_settings()
    api_key = ""
    tier = _compact(_params(job).get("model_key_tier"))
    try:
        tier, api_key = select_model_key(job, resolved_settings)
    except MissingModelKeyError as exc:
        if not receipt:
            _record_workbench_failed_run(job, run_uid, exc, tier=exc.config_id)
        raise
    job = _attach_connection(job, resolved_settings, api_key, tier)
    job = {**job, '_started_at': _now_iso(), '_started_monotonic': time.monotonic()}
    assets = data_sink.list_ai_image_assets(job_uid)
    try:
        if receipt:
            payload = {}
            requested_count = int(receipt.get("requested_count") or 1)
        else:
            job = {**job, "_resolved_input_assets": normalize_inputs(_params(job), assets)}
            payload = build_one_xm_payload(job, assets, file_to_data_url_fn=file_to_data_url_fn)
            if not payload.get("prompt"):
                raise ValueError("AI image job prompt is required")
            requested_count = _requested_image_count(payload)
    except (AiImageInputAssetError, FileNotFoundError, PermissionError, OSError, OneXMImageError, ValueError) as exc:
        message = _record_workbench_failed_run(job, run_uid, exc, tier=tier, secrets=[api_key])
        raise ValueError(message) from exc

    client = create_image_client(job, resolved_settings, api_key, legacy_factory=OneXMImageClient)
    managed = bool(getattr(client, "manages_submission_retries", False))
    runner_options = {}
    if buyer_show:
        def save_receipt():
            latest = data_sink.get_ai_image_job(job_uid) or job
            data_sink.update_ai_image_job(job_uid, {"status": "running", "summary": {
                **(latest.get("summary") or {}), "buyer_show_submission": receipt,
            }})

        def acknowledge(task):
            receipt.update({
                "status": "acknowledged",
                "task_id": task["task_id"],
                "poll_url": task["poll_url"],
                "provider_status": _compact(task.get("status")),
                "image_urls": extract_image_urls(task),
            })
            save_receipt()

        runner_options["on_receipt"] = acknowledge
        if receipt:
            runner_options["receipt"] = {
                **receipt, "status": receipt.get("provider_status"),
                "data": [{"url": url} for url in receipt.get("image_urls") or []],
            }
        else:
            receipt.update({"status": "submitting", "run_uid": run_uid, "idempotency_key": idempotency_key,
                            "requested_count": requested_count})
            save_receipt()
    else:
        data_sink.update_ai_image_job(job_uid, {"status": "running"})
    try:
        result = runner(
            client,
            payload,
            idempotency_key=idempotency_key,
            task_attempts=1,
            request_retries=3,
            request_timeout_seconds=120,
            poll_timeout_seconds=600,
            **runner_options,
        )
    except Exception as exc:
        error_code = ""
        if receipt.get("poll_url") or receipt.get("task_id"):
            error_code = "RESULT_QUERY_PENDING"
        elif (buyer_show or managed) and not isinstance(exc, RejectedOneXMImageError):
            error_code = "UNKNOWN_SUBMIT_RESULT"
        result = {"ok": False, "error": _sanitize_error(exc, [api_key]),
             "task_id": receipt.get("task_id"), "poll_url": receipt.get("poll_url"),
             "submission_retries_managed": managed,
             "submission_attempts": getattr(exc, "submission_attempts", 0),
             "submission_retry_history": getattr(exc, "submission_retry_history", []),
             "error_code": error_code}

    normalized_result = dict(result or {})
    normalized_result["submission_retries_managed"] = bool(getattr(client, "manages_submission_retries", False))
    if normalized_result.get("ok"):
        normalized_result["image_urls"] = [
            str(url)
            for url in (normalized_result.get("image_urls") or [])
            if str(url or "").strip()
        ][:requested_count]

    summary = _safe_summary({**normalized_result, "run_uid": run_uid}, [], tier)
    if normalized_result.get("ok") and not summary["image_urls"]:
        summary["ok"] = False
        summary["error"] = "生成任务成功返回，但没有图片地址"
        if buyer_show:
            summary["task_id"] = summary["task_id"] or _compact(receipt.get("task_id"))
            summary["poll_url"] = summary["poll_url"] or _compact(receipt.get("poll_url"))
            summary["error_code"] = "RESULT_QUERY_PENDING" if summary["task_id"] or summary["poll_url"] else "UNKNOWN_SUBMIT_RESULT"
    status = "completed" if summary.get("ok") else "failed"
    if buyer_show:
        hold = {"RESULT_QUERY_PENDING": ("pending_query", "query_pending"),
                "UNKNOWN_SUBMIT_RESULT": ("pending_review", "unknown")}
        status, receipt_status = hold.get(summary.get("error_code"), (status, "completed" if summary.get("ok") else "rejected"))
        receipt.update({"status": receipt_status, "task_id": summary["task_id"], "poll_url": summary["poll_url"]})
        if receipt_status in {"completed", "rejected"}:
            receipt.pop("image_urls", None)
    summary = _save_direct_image_run(job, summary, status=status, receipt=receipt if buyer_show else None)
    return {"ok": bool(summary.get("ok")), "job_uid": job_uid, "summary": summary}


def _known_result_urls(job: Mapping[str, Any]) -> list[str]:
    summary = job.get("summary") if isinstance(job.get("summary"), Mapping) else {}
    urls = _string_list(summary.get("image_urls"))
    for run in summary.get("runs") or []:
        if isinstance(run, Mapping):
            urls.extend(_string_list(run.get("image_urls")))
    for asset in data_sink.list_ai_image_assets(_compact(job.get("job_uid"))) if job.get("job_uid") else []:
        if _compact(asset.get("kind")).lower() in {"output", "result"}:
            urls.extend(_string_list([asset.get("url")]))
    return _append_unique([], urls)


def materialize_remote_image(
    job_uid: str,
    url: str,
    *,
    allow_unlisted: bool = False,
    downloader: Callable[[str, Path], None] = _default_downloader,
) -> dict:
    job = data_sink.get_ai_image_job(job_uid)
    if not job:
        if not allow_unlisted:
            raise ValueError(f"AI image job not found: {job_uid}")
        job = {"job_uid": job_uid}
    source_url = _compact(url)
    if not source_url:
        raise ValueError("图片地址不能为空")
    if not source_url.startswith(("http://", "https://", "data:image/")):
        raise ValueError("仅支持 HTTP 或图片 data URL")
    if not allow_unlisted and source_url not in _known_result_urls(job):
        raise ValueError("图片 URL 不属于当前任务结果")

    if source_url.startswith("data:image/"):
        cache_key = hashlib.sha256(source_url.encode()).hexdigest()[:16]
        existing = (job.get("summary") or {}).get("result_cache", {}).get(cache_key)
        if existing and Path(existing).is_file():
            _validate_downloaded_image(Path(existing))
            return {"ok": True, "job_uid": job_uid, "path": existing}
        result = materialize_data_url_image(job_uid, source_url, filename="result", allow_unlisted=allow_unlisted)
        _save_result_cache_path(job_uid, cache_key, result["path"])
        return result

    cache_dir = runtime_paths.child_dir("ai-image-cache")
    suffix = _extension_from_url(source_url)
    cache_key = hashlib.sha256(source_url.encode("utf-8")).hexdigest()[:16]
    target = cache_dir / f"result-{_compact(job_uid)[:8] or 'job'}-{cache_key}{suffix}"
    if target.exists():
        try:
            _validate_downloaded_image(target)
        except Exception:
            target.unlink(missing_ok=True)
    if not target.exists():
        temporary = cache_dir / f".{target.name}-{uuid4().hex[:8]}.tmp"
        try:
            _download_cache_image(source_url, temporary, downloader)
            _validate_downloaded_image(temporary)
            temporary.replace(target)
        finally:
            temporary.unlink(missing_ok=True)

    _save_result_cache_path(job_uid, source_url, str(target))
    return {"ok": True, "job_uid": job_uid, "url": source_url, "path": str(target)}


def _save_result_cache_path(job_uid: str, cache_key: str, path: str) -> None:
    data_sink.record_ai_image_cache_path(job_uid, cache_key, path)


def _extension_from_mime(mime_type: str) -> str:
    normalized = _compact(mime_type).lower()
    if normalized == "image/png":
        return ".png"
    if normalized in {"image/jpg", "image/jpeg"}:
        return ".jpg"
    if normalized == "image/webp":
        return ".webp"
    return ".png"


def _safe_stem(filename: str, fallback: str = "annotation-edit") -> str:
    stem = Path(_compact(filename)).stem or fallback
    value = re.sub(r"[^a-zA-Z0-9._-]+", "-", stem).strip(".-_")
    return value[:80] or fallback


def materialize_data_url_image(
    job_uid: str,
    data_url: str,
    *,
    filename: str = "",
    allow_unlisted: bool = False,
    max_bytes: int = MAX_MATERIALIZED_DATA_URL_BYTES,
) -> dict:
    job = data_sink.get_ai_image_job(job_uid)
    if not job:
        if not allow_unlisted:
            raise ValueError(f"AI image job not found: {job_uid}")
        job = {"job_uid": job_uid}
    source = _compact(data_url)
    if not source:
        raise ValueError("图片 data URL 不能为空")
    match = re.match(r"^data:(image/(?:png|jpe?g|webp));base64,(.+)$", source, flags=re.IGNORECASE | re.DOTALL)
    if not match:
        raise ValueError("仅支持 PNG、JPG 或 WEBP 图片 data URL")
    mime_type = match.group(1).lower()
    if mime_type == "image/jpg":
        mime_type = "image/jpeg"
    encoded = re.sub(r"\s+", "", match.group(2))
    if len(encoded) * 3 // 4 > max_bytes:
        raise ValueError(f"图片超过 {max_bytes // (1024 * 1024)}MB，无法保存")
    try:
        payload = base64.b64decode(encoded, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise ValueError("图片 data URL 编码无效") from exc
    if len(payload) > max_bytes:
        raise ValueError(f"图片超过 {max_bytes // (1024 * 1024)}MB，无法保存")

    cache_dir = runtime_paths.child_dir("ai-image-cache")
    suffix = _extension_from_mime(mime_type)
    stem = _safe_stem(filename)
    target = _unique_path(cache_dir / f"{stem}-{_compact(job_uid)[:8] or 'job'}-{uuid4().hex[:8]}{suffix}")
    try:
        target.write_bytes(payload)
        _validate_downloaded_image(target)
    except Exception:
        if target.exists():
            target.unlink()
        raise
    return {"ok": True, "job_uid": job_uid, "mime_type": mime_type, "path": str(target)}


def copy_assets_to_directory(
    assets: list[Mapping[str, Any]],
    directory: str | Path,
    *,
    downloader: Callable[[str, Path], None] = _default_downloader,
) -> list[str]:
    target_dir = Path(directory).expanduser()
    target_dir.mkdir(parents=True, exist_ok=True)
    copied: list[str] = []
    for asset in assets or []:
        source_url = _compact(asset.get("url"))
        source_path = _compact(asset.get("path"))
        if source_url.startswith(("http://", "https://", "data:image/")):
            suffix = _extension_from_url(source_url)
            temporary = _unique_path(target_dir / f".download-{uuid4().hex[:12]}{suffix}")
            try:
                downloader(source_url, temporary)
                existing = _existing_same_content_path(target_dir, temporary)
                if existing:
                    temporary.unlink(missing_ok=True)
                    copied.append(str(existing))
                    continue
                target = _unique_path(target_dir / f"result-{len(copied) + 1:02d}{suffix}")
                temporary.replace(target)
                copied.append(str(target))
            except Exception:
                temporary.unlink(missing_ok=True)
                raise
            continue
        source = Path(source_path).expanduser()
        if not source_path or not source.is_file():
            continue
        existing = _existing_same_content_path(target_dir, source)
        if existing:
            copied.append(str(existing))
            continue
        target = _unique_path(target_dir / source.name)
        shutil.copy2(source, target)
        copied.append(str(target))
    return copied
