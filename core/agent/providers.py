from __future__ import annotations

import http.client
import ipaddress
import json
import socket
import ssl
from pathlib import Path
from urllib.parse import urljoin, urlparse

from core.agent.credential_store import AgentCredentialStore, CredentialOriginMismatch, normalize_origin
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


class ProviderNetworkError(RuntimeError):
    pass


class UnknownProviderError(KeyError):
    pass


def _is_forbidden_internet_ip(address: str) -> bool:
    ip = ipaddress.ip_address(address)
    return (
        ip.is_private
        or ip.is_loopback
        or ip.is_link_local
        or ip.is_multicast
        or ip.is_unspecified
        or ip.is_reserved
    )


def _provider_endpoint(url: str, network_profile: str, resolver=socket.getaddrinfo) -> dict:
    parsed = urlparse(str(url or "").strip())
    if parsed.username or parsed.password:
        raise ProviderNetworkError("provider base_url must not include userinfo")
    if not parsed.scheme or not parsed.hostname:
        raise ProviderNetworkError("provider base_url must include scheme and hostname")
    scheme = parsed.scheme.lower()
    profile = str(network_profile or "internet")
    if profile == "internet" and scheme != "https":
        raise ProviderNetworkError("internet provider base_url must use HTTPS")
    if profile == "local" and scheme not in {"http", "https"}:
        raise ProviderNetworkError("local provider base_url must use HTTP or HTTPS")
    if profile not in {"internet", "local"}:
        raise ProviderNetworkError(f"unsupported provider network profile: {profile}")

    port = parsed.port or (443 if scheme == "https" else 80)
    try:
        resolved = resolver(parsed.hostname, port, type=socket.SOCK_STREAM)
    except TypeError:
        resolved = resolver(parsed.hostname, port)
    except OSError as exc:
        raise ProviderNetworkError(f"provider host resolution failed: {parsed.hostname}") from exc
    addresses = []
    for item in resolved:
        address = item[4][0]
        if address not in addresses:
            addresses.append(address)
    if not addresses:
        raise ProviderNetworkError("provider host did not resolve")
    for address in addresses:
        ip = ipaddress.ip_address(address)
        if profile == "internet" and _is_forbidden_internet_ip(address):
            raise ProviderNetworkError(f"internet provider resolved to forbidden address: {address}")
        if profile == "local" and not ip.is_loopback:
            raise ProviderNetworkError(f"local provider must resolve to loopback: {address}")
    host = parsed.hostname.lower()
    return {
        "origin": normalize_origin(url),
        "scheme": scheme,
        "host": host,
        "port": port,
        "host_header": _host_header(host, port, scheme),
        "path": _request_path(parsed),
        "addresses": addresses,
    }


def validate_provider_base_url(url: str, network_profile: str, resolver=socket.getaddrinfo) -> str:
    return _provider_endpoint(url, network_profile, resolver=resolver)["origin"]


def _request_path(parsed) -> str:
    path = parsed.path or "/"
    if parsed.query:
        path = f"{path}?{parsed.query}"
    return path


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


def _default_transport(request: dict) -> dict:
    endpoint = request["endpoint"]
    timeout = request.get("timeout", 10)
    headers = dict(request.get("headers") or {})
    headers["Host"] = endpoint["host_header"]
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
    def __init__(self, store: AgentStore, data_root: str | Path, resolver=socket.getaddrinfo, connection_factory=None):
        self.store = store
        self.data_root = Path(data_root)
        self.resolver = resolver
        self.connection_factory = connection_factory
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
        self._validate_provider_config(provider)
        return self.credentials.put(provider_id, api_key, provider["base_url"])

    def credential_for_worker(self, provider_id: str, expected_origin: str) -> str:
        return self.credentials.read_for_worker(provider_id, expected_origin)

    def runtime_provider_for_worker(self, provider_id: str, model_id: str) -> dict:
        provider = self._provider_config(provider_id)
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
        }
        credential = self.credentials.read_for_worker(provider_id, provider["base_url"])
        selected_credential = {
            "id": f"credential-{provider_id}",
            "provider_id": provider_id,
            "origin": normalize_origin(provider["base_url"]),
            "apiKey": credential,
        }
        runtime["credentialRef"] = selected_credential["id"]
        return {"provider": runtime, "selected_credential": selected_credential}

    def refresh_models(self, provider_id: str, transport=None, max_redirects: int = 1) -> dict:
        provider = self._provider_config(provider_id)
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
            )
            credential = self.credentials.read_for_worker(provider_id, current_url)
            response = transport(
                {
                    "method": "GET",
                    "url": current_url,
                    "endpoint": endpoint,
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
                current_url = self.follow_provider_redirect(
                    provider_id,
                    current_url,
                    location,
                    provider.get("network_profile", "internet"),
                )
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
        )

    def _refreshed_model_ids(self, provider_id: str, remote_models: list[str]) -> list[str]:
        if provider_id == "1xm":
            return list(EXPECTED_1XM_MODELS)
        return remote_models

    def _model_infos_for_refresh(self, provider_id: str, model_ids: list[str], remote_models: set[str]) -> list[dict]:
        if provider_id == "1xm":
            return [
                {
                    "id": model_id,
                    "supports_tools": True,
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
            "models": [{"id": model_id, "supports_tools": True, "verified": True} for model_id in EXPECTED_1XM_MODELS],
        }
