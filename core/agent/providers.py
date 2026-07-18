from __future__ import annotations

import http.client
import json
import posixpath
import socket
import ssl
from pathlib import Path
from urllib.parse import unquote, urljoin, urlparse

from core.agent.credential_store import AgentCredentialStore, CredentialOriginMismatch, normalize_origin
from core.agent.provider_network import ProviderNetworkError, is_forbidden_internet_ip, resolve_provider_route
from core.agent.store import AgentStore
from core.config import DEFAULT_CONFIG, _deep_merge, _expand_dotted_keys, load_config


DEFAULT_1XM_BASE_URL = "https://api.1xm.ai/v1"
EXPECTED_1XM_MODELS = [
    "gpt-5.5",
    "gpt-5.4-mini",
    "gpt-5.6-luna",
    "gpt-5.6-terra",
    "gpt-5.6-sol",
    "gpt-5.4",
    "gpt-5.5-openai-compact",
]
DEFAULT_AGENT_MODEL_REF = {"provider_id": "1xm", "model_id": "gpt-5.6-terra"}


class UnknownProviderError(KeyError):
    pass


class ProviderDisabledError(RuntimeError):
    pass


def _is_forbidden_internet_ip(address: str) -> bool:
    return is_forbidden_internet_ip(address)


def _provider_endpoint(url: str, network_profile: str, resolver=socket.getaddrinfo, environ: dict | None = None) -> dict:
    parsed = urlparse(str(url or "").strip())
    route = resolve_provider_route(url, network_profile, environ or {}, resolver=resolver)
    scheme = parsed.scheme.lower()
    port = parsed.port or (443 if scheme == "https" else 80)
    host = parsed.hostname.lower()
    return {
        "origin": normalize_origin(url),
        "scheme": scheme,
        "host": host,
        "port": port,
        "host_header": _host_header(host, port, scheme),
        "path": _request_path(parsed),
        "addresses": route.addresses,
        "route": route,
    }


def validate_provider_base_url(url: str, network_profile: str, resolver=socket.getaddrinfo, environ: dict | None = None) -> str:
    return _provider_endpoint(url, network_profile, resolver=resolver, environ=environ)["origin"]


def _request_path(parsed) -> str:
    path = parsed.path or "/"
    if parsed.query:
        path = f"{path}?{parsed.query}"
    return path


def _normalized_url_path(path: str) -> str:
    decoded = unquote(str(path or ""))
    if not decoded.startswith("/"):
        decoded = f"/{decoded}"
    normalized = posixpath.normpath(decoded)
    return "/" if normalized == "." else normalized


def _provider_proxy_path(base_path: str, provider_path: str) -> str:
    base = _normalized_url_path(base_path or "/")
    requested = _normalized_url_path(provider_path)
    if base != "/" and requested != base and not requested.startswith(f"{base}/"):
        raise ValueError("provider proxy path escapes configured base URL path")
    return requested


def _redact_streaming_bytes(chunks, secrets: list[bytes]):
    needles = [secret for secret in secrets if secret]
    if not needles:
        yield from chunks
        return
    max_len = max(len(secret) for secret in needles)
    pending = b""
    for chunk in chunks:
        pending += chunk
        emit_len = max(0, len(pending) - max_len + 1)
        if emit_len <= 0:
            continue
        output = pending[:emit_len]
        pending = pending[emit_len:]
        for secret in needles:
            output = output.replace(secret, b"[REDACTED_PROVIDER_SECRET]")
        if output:
            yield output
    for secret in needles:
        pending = pending.replace(secret, b"[REDACTED_PROVIDER_SECRET]")
    if pending:
        yield pending


def _host_header(host: str, port: int, scheme: str) -> str:
    value = f"[{host}]" if ":" in host and not host.startswith("[") else host
    default_port = (scheme == "https" and port == 443) or (scheme == "http" and port == 80)
    return value if default_port else f"{value}:{port}"


class _PinnedHTTPSConnection(http.client.HTTPConnection):
    def __init__(self, connect_host: str, port: int, timeout: float, server_hostname: str, context=None):
        super().__init__(connect_host, port=port, timeout=timeout)
        self._server_hostname = server_hostname
        self._context = context or ssl.create_default_context()

    def connect(self):
        sock = socket.create_connection((self.host, self.port), self.timeout, self.source_address)
        self.sock = self._context.wrap_socket(sock, server_hostname=self._server_hostname)


def _default_connection_factory(scheme: str, connect_host: str, port: int, timeout: float, server_hostname: str):
    if scheme == "https":
        return _PinnedHTTPSConnection(connect_host, port, timeout, server_hostname)
    return http.client.HTTPConnection(connect_host, port=port, timeout=timeout)


def _default_proxy_connection_factory(proxy_url: str, timeout: float, endpoint: dict):
    parsed = urlparse(proxy_url)
    if parsed.scheme.lower() != "http" or not parsed.hostname:
        raise ProviderNetworkError("provider proxy must be an HTTP proxy URL")
    # HTTPSConnection sends CONNECT to the HTTP proxy first, then wraps the
    # established tunnel with TLS for the provider host.
    conn = http.client.HTTPSConnection(parsed.hostname, port=parsed.port or 80, timeout=timeout)
    conn.set_tunnel(endpoint["host"], endpoint["port"], headers={"Host": endpoint["host_header"]})
    return conn


def _default_transport(request: dict) -> dict:
    endpoint = request["endpoint"]
    route = endpoint["route"]
    timeout = request.get("timeout", 10)
    headers = dict(request.get("headers") or {})
    headers["Host"] = endpoint["host_header"]
    if route.mode == "proxy":
        conn = None
        try:
            conn = _default_proxy_connection_factory(route.proxy_url, timeout, endpoint)
            conn.request(request.get("method") or "GET", endpoint["path"], body=None, headers=headers)
            response = conn.getresponse()
            raw = response.read(1024 * 1024)
            data = json.loads(raw.decode("utf-8") or "{}") if raw else {}
            return {"status": response.status, "headers": dict(response.getheaders()), "json": data}
        finally:
            if conn is not None:
                conn.close()
    factory = request.get("connection_factory") or _default_connection_factory
    last_error = None
    for address in endpoint["addresses"]:
        conn = None
        try:
            conn = factory(endpoint["scheme"], address, endpoint["port"], timeout, endpoint["host"])
            conn.request(request.get("method") or "GET", endpoint["path"], body=None, headers=headers)
            response = conn.getresponse()
            raw = response.read(1024 * 1024)
            data = json.loads(raw.decode("utf-8") or "{}") if raw else {}
            return {"status": response.status, "headers": dict(response.getheaders()), "json": data}
        except OSError as exc:
            last_error = exc
            continue
        finally:
            if conn is not None:
                conn.close()
    raise ProviderNetworkError("provider connection failed for all validated addresses") from last_error


class ProviderService:
    def __init__(self, store: AgentStore, data_root: str | Path, resolver=socket.getaddrinfo, connection_factory=None, environ: dict | None = None):
        self.store = store
        self.data_root = Path(data_root)
        self.resolver = resolver
        self.connection_factory = connection_factory
        self.environ = dict(environ or {})
        self.credentials = AgentCredentialStore(store, self.data_root)

    def default_model_ref(self) -> dict:
        return dict(DEFAULT_AGENT_MODEL_REF)

    def list_public(self) -> list[dict]:
        providers = [self._public_provider(self._provider_config("1xm"))]
        for stored in self.store.list_agent_provider_configs():
            if stored["provider_id"] == "1xm":
                continue
            providers.append(self._public_provider(stored["config"]))
        return providers

    def upsert(self, config: dict) -> dict:
        provider_id = str(config.get("id") or "").strip()
        if not provider_id:
            raise ValueError("provider id is required")
        if provider_id == "1xm":
            raise ValueError("built-in provider 1xm is immutable")
        merged = self._merge_provider_config(config)
        self._validate_provider_config(merged)
        self.store.upsert_agent_provider_config(provider_id, merged)
        return self._public_provider(merged)

    def copy_image_key_to_credential(self, provider_id: str, source_key: str) -> dict:
        provider = self._provider_config(provider_id)
        self._ensure_provider_enabled(provider)
        key_path = str(source_key or "").strip()
        if key_path not in {
            "ai.1xm.gpt_image_2k_key",
            "ai.1xm.gpt_image_4k_key",
            "ai.1xm.gemini_3_1_flash_image_preview_key",
            "ai.1xm.gemini_3_pro_image_preview_key",
        }:
            raise ValueError("unsupported image key source")
        value = self._load_config_for_copy()
        for part in key_path.split("."):
            value = value.get(part) if isinstance(value, dict) else None
        api_key = str(value or "").strip()
        if not api_key:
            raise ValueError("image key source is empty")
        credential = self.store_credential(provider_id, api_key)
        return {"provider_id": provider_id, **credential}

    def _load_config_for_copy(self) -> dict:
        config_path = self.data_root / "config.json"
        if config_path.exists():
            try:
                return _deep_merge(DEFAULT_CONFIG, _expand_dotted_keys(json.loads(config_path.read_text(encoding="utf-8"))))
            except (OSError, json.JSONDecodeError):
                pass
        return load_config()

    def store_credential(self, provider_id: str, api_key: str) -> dict:
        provider = self._provider_config(provider_id)
        self._ensure_provider_enabled(provider)
        self._validate_provider_config(provider)
        return self.credentials.put(provider_id, api_key, provider["base_url"])

    def credential_for_worker(self, provider_id: str, expected_origin: str) -> str:
        return self.credentials.read_for_worker(provider_id, expected_origin)

    def runtime_provider_for_worker(self, provider_id: str, model_id: str, turn_id: str = "") -> dict:
        provider = self._provider_config(provider_id)
        self._ensure_provider_enabled(provider)
        self._validate_provider_config(provider)
        runtime = {
            "id": provider["id"],
            "type": provider["type"],
            "name": provider["display_name"],
            "model": str(model_id or ""),
            "baseUrl": provider["base_url"],
            "apiProtocol": provider["api_protocol"],
            "networkProfile": provider.get("network_profile", "internet"),
            "compat": provider.get("compat") or {},
            "models": provider.get("models") or [],
            "input_capabilities": self._input_capabilities_for_model(provider, str(model_id or "")),
        }
        runtime["networkRoute"] = resolve_provider_route(
            provider["base_url"],
            provider.get("network_profile", "internet"),
            self.environ,
            resolver=self.resolver,
        ).to_worker_dict()
        self.credentials.read_for_worker(provider_id, provider["base_url"])
        selected_credential = {
            "id": f"credential-{provider_id}",
            "provider_id": provider_id,
            "origin": normalize_origin(provider["base_url"]),
            "scope": "worker_provider_proxy",
        }
        runtime["credentialRef"] = selected_credential["id"]
        if turn_id:
            runtime["proxyBaseUrl"] = f"/agent/worker/turns/{turn_id}/providers/{provider_id}/proxy{urlparse(provider['base_url']).path or ''}"
        return {"provider": runtime, "selected_credential": selected_credential}

    def worker_proxy_request(
        self,
        provider_id: str,
        provider_path: str,
        query_string: str,
        method: str,
        headers: dict,
        body: bytes,
    ) -> dict:
        provider = self._provider_config(provider_id)
        self._ensure_provider_enabled(provider)
        self._validate_provider_config(provider)
        base_origin = normalize_origin(provider["base_url"])
        safe_path = _provider_proxy_path(urlparse(provider["base_url"]).path or "/", provider_path)
        target_url = base_origin + safe_path
        if query_string:
            target_url = f"{target_url}?{query_string}"
        endpoint = _provider_endpoint(
            target_url,
            provider.get("network_profile", "internet"),
            resolver=self.resolver,
            environ=self.environ,
        )
        if endpoint["origin"] != base_origin:
            raise CredentialOriginMismatch(provider_id)
        credential = self.credentials.read_for_worker(provider_id, provider["base_url"])
        request_headers = {
            "Accept": str(headers.get("accept") or "text/event-stream, application/json"),
            "Authorization": f"Bearer {credential}",
            "Host": endpoint["host_header"],
        }
        content_type = str(headers.get("content-type") or "").strip()
        if content_type:
            request_headers["Content-Type"] = content_type
        route = endpoint["route"]
        conn = None
        try:
            if route.mode == "proxy":
                conn = _default_proxy_connection_factory(route.proxy_url, 60, endpoint)
            else:
                address = endpoint["addresses"][0]
                conn = (self.connection_factory or _default_connection_factory)(
                    endpoint["scheme"],
                    address,
                    endpoint["port"],
                    60,
                    endpoint["host"],
                )
            conn.request(method.upper(), endpoint["path"], body=body, headers=request_headers)
            response = conn.getresponse()

            def chunks():
                try:
                    while True:
                        chunk = response.read(65536)
                        if not chunk:
                            break
                        yield chunk
                finally:
                    conn.close()

            return {
                "status": response.status,
                "headers": dict(response.getheaders()),
                "body": _redact_streaming_bytes(chunks(), [credential.encode("utf-8")]),
            }
        except Exception:
            if conn is not None:
                conn.close()
            raise

    def refresh_models(self, provider_id: str, transport=None, max_redirects: int = 1) -> dict:
        provider = self._provider_config(provider_id)
        self._ensure_provider_enabled(provider)
        url = provider["base_url"].rstrip("/") + "/models"
        response = self._authorized_request(provider, url, transport or _default_transport, max_redirects)
        payload = response.get("json") or {}
        remote_models = [str(item.get("id")) for item in payload.get("data", []) if isinstance(item, dict) and item.get("id")]
        models = self._refreshed_model_ids(provider_id, remote_models)
        if models:
            provider["models"] = self._model_infos_for_refresh(provider_id, models, set(remote_models))
            if provider_id != "1xm":
                self.store.upsert_agent_provider_config(provider_id, provider)
        return {"provider_id": provider_id, "models": models}

    def test_provider(self, provider_id: str, transport=None) -> dict:
        result = self.refresh_models(provider_id, transport=transport)
        return {"ok": True, "provider_id": provider_id, "models": result["models"]}

    def follow_provider_redirect(self, provider_id: str, current_url: str, location: str, network_profile: str | None = None) -> str:
        next_url = urljoin(current_url, location)
        if network_profile is not None:
            validate_provider_base_url(next_url, network_profile, resolver=self.resolver)
        if normalize_origin(current_url) != normalize_origin(next_url):
            raise CredentialOriginMismatch(provider_id)
        return next_url

    def _authorized_request(self, provider: dict, url: str, transport, max_redirects: int) -> dict:
        provider_id = provider["id"]
        current_url = url
        for _ in range(max_redirects + 1):
            endpoint = _provider_endpoint(
                current_url,
                provider.get("network_profile", "internet"),
                resolver=self.resolver,
                environ=self.environ,
            )
            credential = self.credentials.read_for_worker(provider_id, current_url)
            response = transport(
                {
                    "method": "GET",
                    "url": current_url,
                    "endpoint": endpoint,
                    "route": endpoint["route"].to_public_dict(),
                    "headers": {"Authorization": f"Bearer {credential}"},
                    "timeout": 10,
                    "connection_factory": self.connection_factory,
                }
            )
            status = int(response.get("status") or 0)
            if status not in {301, 302, 303, 307, 308}:
                if status >= 400:
                    raise ProviderNetworkError(f"provider request failed with HTTP {status}")
                return response
            location = (response.get("headers") or {}).get("location") or (response.get("headers") or {}).get("Location")
            if not location:
                raise ProviderNetworkError("provider redirect missing Location")
            try:
                current_url = self.follow_provider_redirect(provider_id, current_url, location)
            except CredentialOriginMismatch as exc:
                raise ProviderNetworkError(str(exc)) from exc
        raise ProviderNetworkError("provider redirect limit exceeded")

    def _provider_config(self, provider_id: str) -> dict:
        if provider_id != "1xm":
            stored = self.store.get_agent_provider_config(provider_id)
            if stored:
                return stored["config"]
            raise UnknownProviderError(provider_id)
        return self._seed_1xm()

    def _merge_provider_config(self, config: dict) -> dict:
        provider_id = str(config.get("id") or "")
        stored = self.store.get_agent_provider_config(provider_id)
        if stored:
            merged = dict(stored["config"])
            merged.update(config)
            merged["id"] = stored["config"].get("id") or provider_id
            return merged
        return dict(config)

    def _public_provider(self, provider: dict) -> dict:
        return {
            "id": provider["id"],
            "type": provider["type"],
            "display_name": provider["display_name"],
            "enabled": bool(provider.get("enabled")),
            "base_url": provider.get("base_url", ""),
            "api_protocol": provider["api_protocol"],
            "network_profile": provider.get("network_profile", "internet"),
            "compat": provider.get("compat") or {},
            "models_source": provider.get("models_source", "static"),
            "models": provider.get("models") or [],
            "credential": self.credentials.public_status(provider["id"]),
        }

    def _validate_provider_config(self, provider: dict) -> str:
        return validate_provider_base_url(
            provider.get("base_url", ""),
            provider.get("network_profile") or "internet",
            resolver=self.resolver,
            environ=self.environ,
        )

    def _ensure_provider_enabled(self, provider: dict) -> None:
        if provider.get("enabled") is False:
            raise ProviderDisabledError(f"provider {provider.get('id') or ''} is disabled")

    def _refreshed_model_ids(self, provider_id: str, remote_models: list[str]) -> list[str]:
        if provider_id == "1xm":
            return list(EXPECTED_1XM_MODELS)
        return remote_models

    def _input_capabilities_for_model(self, provider: dict, model_id: str) -> dict:
        for model in provider.get("models") or []:
            if str(model.get("id") or "") != str(model_id or ""):
                continue
            caps = model.get("input_capabilities") or model.get("inputCapabilities") or {}
            if isinstance(caps, dict):
                return {"text": True, "images": bool(caps.get("images") or caps.get("image") or caps.get("vision"))}
            inputs = model.get("input") or []
            if isinstance(inputs, list):
                return {"text": True, "images": any(str(item).lower() in {"image", "images", "vision"} for item in inputs)}
        return {"text": True, "images": provider.get("id") == "1xm"}

    def _model_infos_for_refresh(self, provider_id: str, model_ids: list[str], remote_models: set[str]) -> list[dict]:
        if provider_id == "1xm":
            return [
                {
                    "id": model_id,
                    "supports_tools": True,
                    "input_capabilities": {"text": True, "images": True},
                    "verified": True,
                    "available": model_id in remote_models,
                }
                for model_id in EXPECTED_1XM_MODELS
            ]
        return [{"id": model_id, "supports_tools": "unknown"} for model_id in model_ids]

    def _seed_1xm(self) -> dict:
        return {
            "id": "1xm",
            "type": "openai_compatible",
            "display_name": "1XM",
            "enabled": True,
            "base_url": DEFAULT_1XM_BASE_URL,
            "api_protocol": "openai-completions",
            "network_profile": "internet",
            "compat": {"tool_choice_style": "flat_name"},
            "models_source": "list_endpoint",
            "models": [
                {
                    "id": model_id,
                    "supports_tools": True,
                    "input_capabilities": {"text": True, "images": True},
                    "verified": True,
                }
                for model_id in EXPECTED_1XM_MODELS
            ],
        }
