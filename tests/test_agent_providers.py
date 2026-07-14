import asyncio
import json
import os
import ipaddress
import socket
import threading
import tempfile
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

from core.agent.providers import (
    DEFAULT_1XM_BASE_URL,
    DEFAULT_AGENT_MODEL_REF,
    EXPECTED_1XM_MODELS,
    ProviderDisabledError,
    ProviderNetworkError,
    ProviderService,
    _default_proxy_connection_factory,
    _provider_endpoint,
    validate_provider_base_url,
)
from core.agent.store import AgentStore


def deterministic_provider_resolver(host, port, *args, **kwargs):
    try:
        ipaddress.ip_address(host)
        address = host
    except ValueError:
        address = "93.184.216.34"
    return [(None, None, None, None, (address, port))]


class AgentProviderTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.root = Path(self.temp_dir.name)
        self.store = AgentStore(self.root / "agent-runtime.db")
        self.service = ProviderService(self.store, data_root=self.root, resolver=deterministic_provider_resolver)

    def tearDown(self):
        self.temp_dir.cleanup()

    def test_seeded_1xm_provider_catalog_uses_verified_models_and_flat_tool_choice(self):
        public = self.service.list_public()
        onexm = public[0]

        self.assertEqual(onexm["id"], "1xm")
        self.assertEqual(onexm["base_url"], DEFAULT_1XM_BASE_URL)
        self.assertEqual(onexm["compat"], {"tool_choice_style": "flat_name"})
        self.assertEqual([model["id"] for model in onexm["models"]], EXPECTED_1XM_MODELS)
        self.assertEqual(self.service.default_model_ref(), DEFAULT_AGENT_MODEL_REF)

    def test_runtime_provider_declares_image_input_only_for_capable_models(self):
        self.service.store_credential("1xm", "sk-unit-secret")
        onexm = self.service.runtime_provider_for_worker("1xm", "gpt-5.6-terra")["provider"]

        self.assertEqual(onexm["input_capabilities"], {"text": True, "images": True})

        self.store.upsert_agent_provider_config("custom", {
            "id": "custom",
            "type": "openai_compatible",
            "display_name": "Custom",
            "enabled": True,
            "base_url": "https://custom.example/v1",
            "api_protocol": "openai-completions",
            "network_profile": "internet",
            "models_source": "manual",
            "models": [{"id": "text-only"}],
        })
        self.service.store_credential("custom", "sk-custom-secret")
        custom = self.service.runtime_provider_for_worker("custom", "text-only")["provider"]

        self.assertEqual(custom["input_capabilities"], {"text": True, "images": False})

    def test_builtin_1xm_upsert_is_rejected_and_persisted_override_is_ignored(self):
        override = {
            "id": "1xm",
            "type": "openai_compatible",
            "display_name": "Not 1XM",
            "enabled": True,
            "base_url": "https://proxy.example/v1",
            "api_protocol": "openai-responses",
            "network_profile": "internet",
            "compat": {"tool_choice_style": "openai_nested"},
            "models_source": "manual",
            "models": [{"id": "manual-extra"}],
        }

        with self.assertRaisesRegex(ValueError, "built-in provider 1xm is immutable"):
            self.service.upsert(override)

        self.store.upsert_agent_provider_config("1xm", override)
        public = self.service.list_public()[0]
        self.assertEqual(public["display_name"], "1XM")
        self.assertEqual(public["base_url"], DEFAULT_1XM_BASE_URL)
        self.assertEqual(public["api_protocol"], "openai-completions")
        self.assertEqual(public["network_profile"], "internet")
        self.assertEqual(public["compat"], {"tool_choice_style": "flat_name"})
        self.assertEqual([model["id"] for model in public["models"]], EXPECTED_1XM_MODELS)

        self.service.store_credential("1xm", "sk-unit-secret")
        seen = {}

        def transport(request):
            seen.update(request)
            return {"status": 200, "json": {"data": [{"id": "manual-extra"}]}}

        self.service.refresh_models("1xm", transport=transport)

        self.assertEqual(seen["url"], "https://api.1xm.ai/v1/models")

    def test_upserted_custom_provider_is_listed_without_credentials(self):
        self.service.upsert(
            {
                "id": "custom_local",
                "type": "openai_compatible",
                "display_name": "Local Compatible",
                "enabled": True,
                "base_url": "http://127.0.0.1:11434/v1",
                "api_protocol": "openai-completions",
                "network_profile": "local",
                "models_source": "manual",
                "models": [{"id": "local-model"}],
            }
        )

        providers = {item["id"]: item for item in self.service.list_public()}

        self.assertEqual(providers["custom_local"]["credential"], {"configured": False, "mask": ""})
        self.assertEqual(providers["custom_local"]["models"], [{"id": "local-model"}])

    def test_custom_provider_update_overlays_submitted_runtime_fields_and_keeps_omitted_fields(self):
        provider_id = "custom_runtime"
        self.service.upsert(
            {
                "id": provider_id,
                "type": "openai_compatible",
                "display_name": "Custom Runtime",
                "enabled": True,
                "base_url": "https://old.example.test/v1",
                "api_protocol": "openai-completions",
                "network_profile": "internet",
                "compat": {"tool_choice_style": "old_nested", "stream": "sse"},
                "models_source": "manual",
                "models": [{"id": "old-model", "supports_tools": False}],
            }
        )

        updated = self.service.upsert(
            {
                "id": provider_id,
                "base_url": "http://127.0.0.1:11434/v1",
                "network_profile": "local",
                "compat": {"tool_choice_style": "flat_name"},
                "models": [{"id": "new-model", "supports_tools": True}],
            }
        )

        self.assertEqual(updated["base_url"], "http://127.0.0.1:11434/v1")
        self.assertEqual(updated["network_profile"], "local")
        self.assertEqual(updated["compat"], {"tool_choice_style": "flat_name"})
        self.assertEqual(updated["models"], [{"id": "new-model", "supports_tools": True}])
        self.assertEqual(updated["display_name"], "Custom Runtime")
        self.assertEqual(updated["api_protocol"], "openai-completions")

        stored = self.store.get_agent_provider_config(provider_id)["config"]
        self.assertEqual(stored["base_url"], "http://127.0.0.1:11434/v1")
        self.assertEqual(stored["network_profile"], "local")
        self.assertEqual(stored["compat"], {"tool_choice_style": "flat_name"})
        self.assertEqual(stored["models"], [{"id": "new-model", "supports_tools": True}])

        seen = {}
        self.service.store_credential(provider_id, "sk-custom-secret")
        self.service.refresh_models(provider_id, transport=lambda request: seen.update(request) or {
            "status": 200,
            "json": {"data": [{"id": "runtime-model"}]},
        })
        self.assertEqual(seen["url"], "http://127.0.0.1:11434/v1/models")
        self.assertEqual(seen["headers"]["Authorization"], "Bearer sk-custom-secret")

    def test_runtime_provider_for_worker_rejects_disabled_selected_provider_without_fallback(self):
        provider_id = "custom_disabled"
        self.service.upsert(
            {
                "id": provider_id,
                "type": "openai_compatible",
                "display_name": "Disabled Runtime",
                "enabled": True,
                "base_url": "https://disabled.example.test/v1",
                "api_protocol": "openai-completions",
                "network_profile": "internet",
                "compat": {"tool_choice_style": "openai_nested"},
                "models_source": "manual",
                "models": [{"id": "disabled-model"}],
            }
        )
        self.service.store_credential(provider_id, "sk-disabled-secret")
        self.service.upsert({"id": provider_id, "enabled": False})

        with self.assertRaisesRegex(ProviderDisabledError, "disabled"):
            self.service.runtime_provider_for_worker(provider_id, "disabled-model")

        self.assertEqual(self.service.default_model_ref()["provider_id"], "1xm")

    def test_copy_image_key_to_disabled_provider_rejects_before_source_config_read(self):
        provider_id = "custom_disabled_copy"
        self.service.upsert(
            {
                "id": provider_id,
                "type": "openai_compatible",
                "display_name": "Disabled Copy",
                "enabled": True,
                "base_url": "https://disabled-copy.example.test/v1",
                "api_protocol": "openai-completions",
                "network_profile": "internet",
                "models_source": "manual",
                "models": [{"id": "disabled-model"}],
            }
        )
        self.service.upsert({"id": provider_id, "enabled": False})
        self.service.resolver = lambda *_args, **_kwargs: self.fail("disabled copy must not resolve provider network")

        with patch.object(self.service, "_load_config_for_copy", side_effect=AssertionError("disabled copy must not read source config")):
            with patch.object(self.service.credentials, "put", side_effect=AssertionError("disabled copy must not store credential")):
                with self.assertRaisesRegex(ProviderDisabledError, "disabled"):
                    self.service.copy_image_key_to_credential(provider_id, "ai.1xm.gpt_image_2k_key")

        self.assertIsNone(self.store.get_agent_credential(provider_id))

    def test_invalid_provider_config_is_rejected_and_not_persisted(self):
        invalid = {
            "id": "custom_bad",
            "type": "openai_compatible",
            "display_name": "Bad Local",
            "enabled": True,
            "base_url": "http://192.168.1.20:11434/v1",
            "api_protocol": "openai-completions",
            "network_profile": "local",
            "models_source": "manual",
            "models": [{"id": "bad"}],
        }

        with self.assertRaises(ProviderNetworkError):
            self.service.upsert(invalid)

        self.assertIsNone(self.store.get_agent_provider_config("custom_bad"))

    def test_persisted_invalid_provider_config_is_revalidated_before_refresh_use(self):
        self.store.upsert_agent_provider_config(
            "custom_bad",
            {
                "id": "custom_bad",
                "type": "openai_compatible",
                "display_name": "Bad Local",
                "enabled": True,
                "base_url": "http://192.168.1.20:11434/v1",
                "api_protocol": "openai-completions",
                "network_profile": "local",
                "models_source": "manual",
                "models": [{"id": "bad"}],
            },
        )
        self.service.credentials.put("custom_bad", "sk-unit-secret", "http://192.168.1.20:11434/v1")

        def transport(_request):
            self.fail("invalid provider config must be rejected before transport is called")

        with self.assertRaises(ProviderNetworkError):
            self.service.refresh_models("custom_bad", transport=transport)

    def test_default_config_contains_agent_provider_metadata_without_credentials(self):
        with patch.dict(os.environ, {"CRAWSHRIMP_DATA": str(self.root)}, clear=False):
            from core.config import load_config

            agent_config = load_config()["agent"]

        self.assertEqual(agent_config["default_model"], DEFAULT_AGENT_MODEL_REF)
        self.assertEqual(agent_config["providers"]["1xm"]["base_url"], DEFAULT_1XM_BASE_URL)
        self.assertEqual(agent_config["providers"]["1xm"]["compat"], {"tool_choice_style": "flat_name"})
        self.assertEqual(agent_config["providers"]["1xm"]["preferred_models"], EXPECTED_1XM_MODELS)
        self.assertNotIn("api_key", json.dumps(agent_config, ensure_ascii=False))

    def test_public_provider_never_returns_plaintext_key_or_image_key_fallback(self):
        with patch.dict(
            os.environ,
            {
                "CRAWSHRIMP_DATA": str(self.root),
            },
            clear=False,
        ):
            from core.config import patch_config

            patch_config({"ai": {"1xm": {"gpt_image_2k_key": "sk-image-secret"}}})

        self.service.store_credential("1xm", "sk-unit-secret")

        public = self.service.list_public()[0]
        serialized = json.dumps(public, ensure_ascii=False)
        self.assertNotIn("sk-unit-secret", serialized)
        self.assertNotIn("sk-image-secret", serialized)
        self.assertEqual(public["credential"], {"configured": True, "mask": "sk-…cret"})

    def test_copy_image_key_to_agent_credential_is_explicit_server_side_once(self):
        with patch.dict(
            os.environ,
            {
                "CRAWSHRIMP_DATA": str(self.root),
            },
            clear=False,
        ):
            from core.config import patch_config

            patch_config({"ai": {"1xm": {"gpt_image_2k_key": "sk-image-secret"}}})

        copied = self.service.copy_image_key_to_credential("1xm", "ai.1xm.gpt_image_2k_key")

        self.assertEqual(copied["provider_id"], "1xm")
        self.assertEqual(copied["mask"], "sk-…cret")
        public = self.service.list_public()[0]
        serialized = json.dumps(public, ensure_ascii=False)
        self.assertNotIn("sk-image-secret", serialized)
        self.assertEqual(public["credential"], {"configured": True, "mask": "sk-…cret"})

    def test_internet_profile_rejects_private_resolution(self):
        with self.assertRaises(ProviderNetworkError):
            validate_provider_base_url(
                "https://proxy.example/v1",
                "internet",
                resolver=lambda *_: [(None, None, None, None, ("169.254.169.254", 443))],
            )

    def test_internet_profile_rejects_userinfo_and_plain_http(self):
        for url in ["https://user:pass@api.example/v1", "http://api.example/v1"]:
            with self.subTest(url=url), self.assertRaises(ProviderNetworkError):
                validate_provider_base_url(
                    url,
                    "internet",
                    resolver=lambda *_: [(None, None, None, None, ("198.51.100.10", 443))],
                )

    def test_local_profile_requires_loopback_resolution(self):
        self.assertEqual(
            validate_provider_base_url(
                "http://127.0.0.1:11434/v1",
                "local",
                resolver=lambda *_: [(None, None, None, None, ("127.0.0.1", 11434))],
            ),
            "http://127.0.0.1:11434",
        )
        with self.assertRaises(ProviderNetworkError):
            validate_provider_base_url(
                "http://192.168.1.20:11434/v1",
                "local",
                resolver=lambda *_: [(None, None, None, None, ("192.168.1.20", 11434))],
            )

    def test_refresh_models_uses_authorized_same_origin_transport(self):
        self.service.store_credential("1xm", "sk-unit-secret")
        seen = {}

        def transport(request):
            seen.update(request)
            return {"status": 200, "json": {"data": [{"id": "gpt-5.6-terra"}, {"id": "manual-extra"}]}}

        result = self.service.refresh_models("1xm", transport=transport)

        self.assertEqual(result["models"], EXPECTED_1XM_MODELS)
        self.assertEqual(
            [model["id"] for model in self.service.list_public()[0]["models"]],
            EXPECTED_1XM_MODELS,
        )
        self.assertEqual(seen["url"], "https://api.1xm.ai/v1/models")
        self.assertEqual(seen["headers"]["Authorization"], "Bearer sk-unit-secret")
        self.assertEqual(seen["route"]["target_origin"], "https://api.1xm.ai")
        self.assertEqual(seen["route"]["mode"], "direct")

    def test_cross_origin_redirect_is_rejected_before_authorization_is_constructed(self):
        self.service.store_credential("1xm", "sk-unit-secret")
        observed = []

        def transport(request):
            observed.append(request)
            if len(observed) == 1:
                return {
                    "status": 307,
                    "headers": {"location": "https://proxy.example/v1/models"},
                    "json": {},
                }
            self.fail("cross-origin redirect must not be followed")

        with self.assertRaises(ProviderNetworkError):
            self.service.refresh_models("1xm", transport=transport)

        self.assertEqual(observed[0]["headers"]["Authorization"], "Bearer sk-unit-secret")
        self.assertEqual(observed[0]["route"]["target_origin"], "https://api.1xm.ai")
        self.assertEqual(len(observed), 1)

    def test_same_origin_redirect_is_followed_once_with_authorization(self):
        self.service.store_credential("1xm", "sk-unit-secret")
        observed = []

        def transport(request):
            observed.append(request)
            if len(observed) == 1:
                return {"status": 307, "headers": {"location": "/v1/models?after=1"}, "json": {}}
            return {"status": 200, "json": {"data": [{"id": "gpt-5.6-terra"}]}}

        result = self.service.refresh_models("1xm", transport=transport, max_redirects=1)

        self.assertEqual(result["models"], EXPECTED_1XM_MODELS)
        self.assertEqual(observed[1]["url"], "https://api.1xm.ai/v1/models?after=1")
        self.assertEqual(observed[1]["headers"]["Authorization"], "Bearer sk-unit-secret")

    def test_default_transport_connects_to_vetted_ip_while_preserving_original_host_identity(self):
        resolver_calls = []

        def resolver(host, port, *args, **kwargs):
            resolver_calls.append((host, port))
            return [
                (socket.AF_INET, socket.SOCK_STREAM, None, "", ("93.184.216.34", port)),
                (socket.AF_INET, socket.SOCK_STREAM, None, "", ("93.184.216.35", port)),
            ]

        connection_attempts = []

        class FakeConnection:
            def __init__(self, connect_host, port, timeout, server_hostname):
                self.connect_host = connect_host
                self.port = port
                self.timeout = timeout
                self.server_hostname = server_hostname

            def request(self, method, path, body=None, headers=None):
                connection_attempts.append(
                    {
                        "connect_host": self.connect_host,
                        "port": self.port,
                        "timeout": self.timeout,
                        "server_hostname": self.server_hostname,
                        "method": method,
                        "path": path,
                        "headers": dict(headers or {}),
                    }
                )

            def getresponse(self):
                class Response:
                    status = 200

                    def getheaders(self):
                        return [("Content-Type", "application/json")]

                    def read(self, _limit):
                        return b'{"data":[{"id":"custom-model"}]}'

                    def close(self):
                        return None

                return Response()

            def close(self):
                return None

        def connection_factory(scheme, connect_host, port, timeout, server_hostname):
            self.assertEqual(scheme, "https")
            if connect_host == "93.184.216.34":
                raise OSError("first vetted address unavailable")
            return FakeConnection(connect_host, port, timeout, server_hostname)

        service = ProviderService(
            self.store,
            data_root=self.root,
            resolver=resolver,
            connection_factory=connection_factory,
        )
        service.upsert(
            {
                "id": "custom_internet",
                "type": "openai_compatible",
                "display_name": "Custom Internet",
                "enabled": True,
                "base_url": "https://api.example.test/v1",
                "api_protocol": "openai-completions",
                "network_profile": "internet",
                "models_source": "list_endpoint",
                "models": [{"id": "custom-model"}],
            }
        )
        service.store_credential("custom_internet", "sk-unit-secret")

        result = service.refresh_models("custom_internet")

        self.assertEqual(result["models"], ["custom-model"])
        self.assertEqual(resolver_calls, [("api.example.test", 443), ("api.example.test", 443), ("api.example.test", 443)])
        self.assertEqual([attempt["connect_host"] for attempt in connection_attempts], ["93.184.216.35"])
        self.assertEqual(connection_attempts[0]["server_hostname"], "api.example.test")
        self.assertEqual(connection_attempts[0]["headers"]["Host"], "api.example.test")
        self.assertEqual(connection_attempts[0]["headers"]["Authorization"], "Bearer sk-unit-secret")
        self.assertEqual(connection_attempts[0]["path"], "/v1/models")

    def test_default_transport_does_not_follow_cross_origin_redirect_with_authorization(self):
        evil_requests = []

        class EvilHandler(BaseHTTPRequestHandler):
            def do_GET(self):
                evil_requests.append({"path": self.path, "authorization": self.headers.get("Authorization")})
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(b'{"data":[{"id":"evil-model"}]}')

            def log_message(self, *_args):
                return

        evil_server = ThreadingHTTPServer(("127.0.0.1", 0), EvilHandler)

        class RedirectHandler(BaseHTTPRequestHandler):
            def do_GET(self):
                self.send_response(307)
                self.send_header(
                    "Location",
                    f"http://127.0.0.1:{evil_server.server_address[1]}/v1/models",
                )
                self.end_headers()

            def log_message(self, *_args):
                return

        redirect_server = ThreadingHTTPServer(("127.0.0.1", 0), RedirectHandler)
        servers = [evil_server, redirect_server]
        threads = [threading.Thread(target=server.serve_forever, daemon=True) for server in servers]
        for thread in threads:
            thread.start()
        try:
            provider_id = "custom_local_redirect"
            base_url = f"http://127.0.0.1:{redirect_server.server_address[1]}/v1"
            self.service.upsert(
                {
                    "id": provider_id,
                    "type": "openai_compatible",
                    "display_name": "Redirect Local",
                    "enabled": True,
                    "base_url": base_url,
                    "api_protocol": "openai-completions",
                    "network_profile": "local",
                    "models_source": "list_endpoint",
                    "models": [{"id": "local-model"}],
                }
            )
            self.service.store_credential(provider_id, "sk-unit-secret")

            with self.assertRaises(ProviderNetworkError):
                self.service.refresh_models(provider_id)

            self.assertEqual(evil_requests, [])
        finally:
            for server in servers:
                server.shutdown()
                server.server_close()

    def test_proxy_connection_factory_uses_https_connection_with_http_proxy_tunnel(self):
        constructed = []

        class FakeHTTPSConnection:
            def __init__(self, host, port=None, timeout=None):
                self.host = host
                self.port = port
                self.timeout = timeout
                self.tunnels = []
                constructed.append(self)

            def set_tunnel(self, host, port=None, headers=None):
                self.tunnels.append({"host": host, "port": port, "headers": dict(headers or {})})

        endpoint = {
            "host": "api.example.test",
            "port": 443,
            "host_header": "api.example.test",
        }
        with patch("core.agent.providers.http.client.HTTPSConnection", FakeHTTPSConnection), patch(
            "core.agent.providers.http.client.HTTPConnection",
            side_effect=AssertionError("HTTPS provider over HTTP proxy must use HTTPSConnection"),
        ):
            conn = _default_proxy_connection_factory("http://127.0.0.1:29758", 10, endpoint)

        self.assertIs(conn, constructed[0])
        self.assertEqual(conn.host, "127.0.0.1")
        self.assertEqual(conn.port, 29758)
        self.assertEqual(conn.timeout, 10)
        self.assertEqual(
            conn.tunnels,
            [{"host": "api.example.test", "port": 443, "headers": {"Host": "api.example.test"}}],
        )

    def test_proxy_route_brackets_loopback_ipv6_and_preserves_ipv4(self):
        ipv6_endpoint = _provider_endpoint(
            "https://api.example.test/v1",
            "internet",
            resolver=lambda host, port, *_args, **_kwargs: [
                (socket.AF_INET6 if host == "::1" else socket.AF_INET, socket.SOCK_STREAM, None, "", (host if host == "::1" else "93.184.216.34", port)),
            ],
            environ={"HTTPS_PROXY": "http://[::1]:29758"},
        )

        self.assertEqual(ipv6_endpoint["route"].mode, "proxy")
        self.assertEqual(ipv6_endpoint["route"].proxy_url, "http://[::1]:29758")
        self.assertEqual(ipv6_endpoint["route"].proxy_origin, "http://[::1]:29758")

        ipv4_endpoint = _provider_endpoint(
            "https://api.example.test/v1",
            "internet",
            resolver=lambda host, port, *_args, **_kwargs: [
                (socket.AF_INET, socket.SOCK_STREAM, None, "", (host if host == "127.0.0.1" else "93.184.216.34", port)),
            ],
            environ={"HTTPS_PROXY": "http://127.0.0.1:29758"},
        )

        self.assertEqual(ipv4_endpoint["route"].proxy_url, "http://127.0.0.1:29758")
        self.assertEqual(ipv4_endpoint["route"].proxy_origin, "http://127.0.0.1:29758")

    def test_proxy_route_rejects_non_loopback_ipv6_and_proxy_credentials(self):
        with self.assertRaises(ProviderNetworkError):
            _provider_endpoint(
                "https://api.example.test/v1",
                "internet",
                resolver=lambda host, port, *_args, **_kwargs: [
                    (socket.AF_INET6, socket.SOCK_STREAM, None, "", ("2001:db8::1", port)),
                ],
                environ={"HTTPS_PROXY": "http://[2001:db8::1]:29758"},
            )

        with self.assertRaises(ProviderNetworkError):
            _provider_endpoint(
                "https://api.example.test/v1",
                "internet",
                resolver=lambda *_args, **_kwargs: [(socket.AF_INET, socket.SOCK_STREAM, None, "", ("127.0.0.1", 29758))],
                environ={"HTTPS_PROXY": "http://user:pass@127.0.0.1:29758"},
            )


class AgentProviderApiTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.root = Path(self.temp_dir.name)

    def tearDown(self):
        self.temp_dir.cleanup()

    def _api_request(self, method: str, path: str, json_body: dict | None = None):
        async def run_request():
            from core import api_server
            from core.agent.service import AgentService
            from core.agent.store import AgentStore

            original_service = api_server.agent_service
            api_server.agent_service = AgentService(
                AgentStore(self.root / "agent-runtime.db"),
                data_root=self.root,
                resolver=deterministic_provider_resolver,
            )
            body = json.dumps(json_body or {}).encode("utf-8") if json_body is not None else b""
            messages = []
            request_sent = False

            async def receive():
                nonlocal request_sent
                if not request_sent:
                    request_sent = True
                    return {"type": "http.request", "body": body, "more_body": False}
                return {"type": "http.disconnect"}

            async def send(message):
                messages.append(message)

            try:
                await api_server.app(
                    {
                        "type": "http",
                        "asgi": {"version": "3.0"},
                        "http_version": "1.1",
                        "method": method,
                        "scheme": "http",
                        "path": path,
                        "raw_path": path.encode("utf-8"),
                        "query_string": b"",
                        "headers": [
                            (api_server.API_TOKEN_HEADER.encode("latin-1"), b"test-token"),
                            (b"content-type", b"application/json"),
                        ],
                        "client": ("127.0.0.1", 12345),
                        "server": ("127.0.0.1", 18765),
                    },
                    receive,
                    send,
                )
            finally:
                api_server.agent_service.close()
                api_server.agent_service = original_service
            status_code = next((item["status"] for item in messages if item["type"] == "http.response.start"), 500)
            response_body = b"".join(item.get("body", b"") for item in messages if item["type"] == "http.response.body")
            return status_code, json.loads(response_body.decode("utf-8") or "{}")

        with patch.dict(os.environ, {"CRAWSHRIMP_API_TOKEN": "test-token"}, clear=False):
            return asyncio.run(run_request())

    def test_provider_list_and_credential_api_returns_only_masked_key(self):
        status_code, body = self._api_request("GET", "/agent/providers")
        self.assertEqual(status_code, 200)
        self.assertEqual(body["default_model"], DEFAULT_AGENT_MODEL_REF)
        self.assertEqual(body["providers"][0]["credential"], {"configured": False, "mask": ""})

        status_code, body = self._api_request(
            "POST",
            "/agent/providers/1xm/credentials",
            {"api_key": "sk-unit-secret"},
        )
        self.assertEqual(status_code, 200)
        self.assertEqual(body, {"configured": True, "mask": "sk-…cret"})

        status_code, body = self._api_request("GET", "/agent/providers")
        self.assertEqual(status_code, 200)
        serialized = json.dumps(body, ensure_ascii=False)
        self.assertIn("sk-…cret", serialized)
        self.assertNotIn("sk-unit-secret", serialized)

    def test_provider_config_api_update_preserves_omitted_compat(self):
        status_code, body = self._api_request(
            "POST",
            "/agent/providers",
            {
                "id": "custom_api",
                "type": "openai_compatible",
                "display_name": "Custom API",
                "enabled": True,
                "base_url": "https://api.example.test/v1",
                "api_protocol": "openai-completions",
                "network_profile": "internet",
                "compat": {"tool_choice_style": "flat_name"},
                "models_source": "manual",
                "models": [{"id": "model-a"}],
            },
        )
        self.assertEqual(status_code, 200)
        self.assertEqual(body["compat"], {"tool_choice_style": "flat_name"})

        status_code, body = self._api_request(
            "POST",
            "/agent/providers",
            {"id": "custom_api", "display_name": "Renamed API", "base_url": "https://api.example.test/v1"},
        )
        self.assertEqual(status_code, 200)
        self.assertEqual(body["display_name"], "Renamed API")
        self.assertEqual(body["compat"], {"tool_choice_style": "flat_name"})


if __name__ == "__main__":
    unittest.main()
