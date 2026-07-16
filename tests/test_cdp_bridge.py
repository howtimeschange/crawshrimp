import unittest
from unittest.mock import patch
import base64
import json

from core.cdp_bridge import CDPBridge, get_bridge, reset_bridge


class DummyResponse:
    def __init__(self, payload: bytes = b'{"id":"tab-1","type":"page"}'):
        self.payload = payload

    def read(self):
        return self.payload


class CDPBridgeTests(unittest.TestCase):
    def tearDown(self):
        reset_bridge()

    def test_embedded_bridge_authenticates_http_management_requests(self):
        bridge = CDPBridge(
            "http://127.0.0.1:43127",
            token="private-embedded-token",
        )

        with patch("core.cdp_bridge.cdp_urlopen", return_value=DummyResponse(b"[]")) as mocked_open:
            self.assertEqual(bridge.get_tabs(), [])

        request = mocked_open.call_args.args[0]
        self.assertEqual(request.full_url, "http://127.0.0.1:43127/json")
        self.assertEqual(request.get_header("X-crawshrimp-browser-token"), "private-embedded-token")

    def test_get_bridge_prefers_main_injected_embedded_runtime_over_legacy_config(self):
        env = {
            "CRAWSHRIMP_EMBEDDED_BROWSER_CDP_URL": "http://127.0.0.1:43127",
            "CRAWSHRIMP_EMBEDDED_BROWSER_TOKEN": "private-embedded-token",
        }
        with patch.dict("os.environ", env, clear=False):
            bridge = get_bridge()

        self.assertEqual(bridge.cdp_url, "http://127.0.0.1:43127")
        self.assertEqual(bridge.token, "private-embedded-token")

    def test_new_and_close_target_send_the_embedded_bridge_token(self):
        bridge = CDPBridge("http://127.0.0.1:43127", token="private-embedded-token")
        with patch("core.cdp_bridge.cdp_urlopen", return_value=DummyResponse()) as mocked_open:
            bridge.new_tab("https://example.test/")
            bridge.close_tab("target-one")

        new_request = mocked_open.call_args_list[0].args[0]
        close_request = mocked_open.call_args_list[1].args[0]
        self.assertEqual(new_request.get_header("X-crawshrimp-browser-token"), "private-embedded-token")
        self.assertEqual(close_request.get_header("X-crawshrimp-browser-token"), "private-embedded-token")

    def test_capture_screenshot_and_target_url_use_exact_target_websocket(self):
        tabs = [
            {
                "id": "target-a",
                "type": "page",
                "url": "https://seller-a.example.test/item",
                "webSocketDebuggerUrl": "ws://127.0.0.1:9222/devtools/page/target-a",
            },
            {
                "id": "target-b",
                "type": "page",
                "url": "https://seller-b.example.test/item",
                "webSocketDebuggerUrl": "ws://127.0.0.1:9222/devtools/page/target-b",
            },
        ]
        sent = []

        class FakeWs:
            def __init__(self, ws_url):
                self.ws_url = ws_url

            def __enter__(self):
                return self

            def __exit__(self, _exc_type, _exc, _tb):
                return False

            def send(self, payload):
                message = json.loads(payload)
                sent.append((self.ws_url, message))

            def recv(self):
                message = sent[-1][1]
                if message["method"] == "Page.captureScreenshot":
                    return json.dumps({
                        "id": message["id"],
                        "result": {"data": base64.b64encode(b"target-b-png").decode("ascii")},
                    })
                return json.dumps({"id": message["id"], "result": {}})

        bridge = CDPBridge("http://127.0.0.1:9222")
        with patch.object(bridge, "get_tabs", return_value=tabs), \
                patch("core.cdp_bridge.websocket_create_connection", side_effect=lambda url, timeout=5: FakeWs(url), create=True):
            screenshot = bridge.capture_screenshot("target-b")
            url = bridge.target_url("target-b")

        self.assertEqual(screenshot, b"target-b-png")
        self.assertEqual(url, "https://seller-b.example.test/item")
        self.assertTrue(sent)
        self.assertTrue(all(ws_url.endswith("/target-b") for ws_url, _ in sent))
        self.assertIn("Page.enable", [message["method"] for _, message in sent])
        self.assertIn("Page.captureScreenshot", [message["method"] for _, message in sent])

    def test_capture_screenshot_fails_closed_when_target_is_missing(self):
        bridge = CDPBridge("http://127.0.0.1:9222")
        with patch.object(bridge, "get_tabs", return_value=[{"id": "target-a", "type": "page"}]):
            with self.assertRaises(LookupError):
                bridge.capture_screenshot("target-b")

    def test_new_tab_encodes_full_target_url_query(self):
        target_url = (
            "https://www.temu.com/de-en/example-g-606106067809179.html"
            "?_oak_mp_inf=EJvn%2BIaB"
            "&top_gallery_url=https%3A%2F%2Fimg.kwcdn.com%2Fproduct%2Fopen%2Fgoods.jpeg"
            "&refer_page_name=goods"
        )

        with patch("core.cdp_bridge.cdp_urlopen", return_value=DummyResponse()) as mocked_open:
            bridge = CDPBridge("http://127.0.0.1:9222")
            bridge.new_tab(target_url)

        request = mocked_open.call_args.args[0]
        request_url = request.full_url
        self.assertIn("%26top_gallery_url%3Dhttps%253A%252F%252Fimg.kwcdn.com", request_url)
        self.assertIn("%26refer_page_name%3Dgoods", request_url)
        self.assertNotIn("&top_gallery_url=", request_url)

    def test_get_child_targets_filters_by_exact_opener_chain(self):
        payload = (
            b"["
            b"{\"id\":\"main-a\",\"type\":\"page\",\"url\":\"https://a.test\"},"
            b"{\"id\":\"main-b\",\"type\":\"page\",\"url\":\"https://b.test\"},"
            b"{\"id\":\"popup-a\",\"type\":\"page\",\"openerId\":\"main-a\",\"url\":\"https://a.test/popup\"},"
            b"{\"id\":\"popup-b\",\"type\":\"page\",\"openerId\":\"main-b\",\"url\":\"https://b.test/popup\"},"
            b"{\"id\":\"nested-b\",\"type\":\"page\",\"openerId\":\"popup-b\",\"url\":\"https://b.test/nested\"},"
            b"{\"id\":\"orphan\",\"type\":\"page\",\"url\":\"https://unknown.test\"}"
            b"]"
        )

        with patch("core.cdp_bridge.cdp_urlopen", return_value=DummyResponse(payload)):
            bridge = CDPBridge("http://127.0.0.1:9222")
            children = bridge.get_child_targets({"main-b"})

        self.assertEqual([item["id"] for item in children], ["popup-b", "nested-b"])
        self.assertEqual(children[0]["openerId"], "main-b")


if __name__ == "__main__":
    unittest.main()
