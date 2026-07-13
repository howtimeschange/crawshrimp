import unittest
import ipaddress

from core.agent.provider_network import (
    ProviderNetworkError,
    is_forbidden_internet_ip,
    resolve_provider_route,
)


def resolver_for(mapping):
    def resolve(host, port, *args, **kwargs):
        try:
            address = str(ipaddress.ip_address(host))
        except ValueError:
            address = mapping[host]
        return [(None, None, None, None, (address, port))]

    return resolve


class AgentProviderNetworkRouteTests(unittest.TestCase):
    def test_internet_direct_rejects_cgnat_literal_target(self):
        with self.assertRaisesRegex(ProviderNetworkError, "literal"):
            resolve_provider_route(
                "https://100.64.1.2/v1",
                "internet",
                {},
                resolver=resolver_for({}),
            )

    def test_internet_direct_rejects_cgnat_resolved_target(self):
        with self.assertRaisesRegex(ProviderNetworkError, "forbidden address"):
            resolve_provider_route(
                "https://api.1xm.ai/v1",
                "internet",
                {},
                resolver=resolver_for({"api.1xm.ai": "100.64.1.2"}),
            )

    def test_internet_global_public_addresses_are_allowed(self):
        route = resolve_provider_route(
            "https://api.1xm.ai/v1",
            "internet",
            {},
            resolver=resolver_for({"api.1xm.ai": "8.8.8.8"}),
        )
        self.assertEqual(route.mode, "direct")
        self.assertEqual(route.addresses, ["8.8.8.8"])

        route = resolve_provider_route(
            "https://api.cloudflare.com/v1",
            "internet",
            {},
            resolver=resolver_for({"api.cloudflare.com": "2606:4700:4700::1111"}),
        )
        self.assertEqual(route.mode, "direct")
        self.assertEqual(route.addresses, ["2606:4700:4700::1111"])

        self.assertFalse(is_forbidden_internet_ip("8.8.8.8"))
        self.assertFalse(is_forbidden_internet_ip("2606:4700:4700::1111"))

    def test_internet_direct_rejects_nat64_embedded_forbidden_targets(self):
        for address in [
            "64:ff9b::10.0.0.1",
            "64:ff9b::127.0.0.1",
            "64:ff9b::169.254.169.254",
            "64:ff9b::100.64.1.2",
            "64:ff9b::198.18.1.10",
            "64:ff9b::224.0.0.1",
        ]:
            with self.subTest(address=address):
                self.assertTrue(is_forbidden_internet_ip(address))
                with self.assertRaisesRegex(ProviderNetworkError, "literal"):
                    resolve_provider_route(
                        f"https://[{address}]/v1",
                        "internet",
                        {},
                        resolver=resolver_for({}),
                    )
                with self.assertRaisesRegex(ProviderNetworkError, "forbidden address"):
                    resolve_provider_route(
                        "https://api.1xm.ai/v1",
                        "internet",
                        {},
                        resolver=resolver_for({"api.1xm.ai": address}),
                    )

    def test_internet_direct_allows_public_nat64_targets(self):
        self.assertFalse(is_forbidden_internet_ip("64:ff9b::8.8.8.8"))

        route = resolve_provider_route(
            "https://api.1xm.ai/v1",
            "internet",
            {},
            resolver=resolver_for({"api.1xm.ai": "64:ff9b::8.8.8.8"}),
        )

        self.assertEqual(route.mode, "direct")
        self.assertEqual(route.addresses, ["64:ff9b::8.8.8.8"])

    def test_internet_direct_rejects_global_multicast_literal_targets(self):
        for url in ["https://224.0.0.1/v1", "https://239.255.255.250/v1", "https://[ff0e::1]/v1"]:
            with self.subTest(url=url), self.assertRaisesRegex(ProviderNetworkError, "literal"):
                resolve_provider_route(
                    url,
                    "internet",
                    {},
                    resolver=resolver_for({}),
                )

        self.assertTrue(is_forbidden_internet_ip("224.0.0.1"))
        self.assertTrue(is_forbidden_internet_ip("239.255.255.250"))
        self.assertTrue(is_forbidden_internet_ip("ff0e::1"))

    def test_internet_direct_rejects_global_multicast_resolved_targets(self):
        for address in ["224.0.0.1", "239.255.255.250", "ff0e::1"]:
            with self.subTest(address=address), self.assertRaisesRegex(ProviderNetworkError, "forbidden address"):
                resolve_provider_route(
                    "https://api.1xm.ai/v1",
                    "internet",
                    {},
                    resolver=resolver_for({"api.1xm.ai": address}),
                )

    def test_loopback_proxy_mode_skips_cgnat_and_nat64_target_dns_resolution(self):
        calls = []

        def proxy_only_resolver(host, port, *args, **kwargs):
            calls.append((host, port))
            if host == "127.0.0.1":
                return [(None, None, None, None, ("127.0.0.1", port))]
            if host == "api.1xm.ai":
                raise AssertionError("proxy route must not resolve private NAT64 target host locally")
            raise AssertionError(f"unexpected DNS lookup: {host}")

        route = resolve_provider_route(
            "https://api.1xm.ai/v1",
            "internet",
            {"HTTPS_PROXY": "http://127.0.0.1:29758"},
            resolver=proxy_only_resolver,
        )

        self.assertEqual(route.mode, "proxy")
        self.assertEqual(route.addresses, [])
        self.assertEqual(calls, [("127.0.0.1", 29758)])

    def test_loopback_proxy_mode_skips_multicast_target_dns_resolution(self):
        calls = []

        def proxy_only_resolver(host, port, *args, **kwargs):
            calls.append((host, port))
            if host == "127.0.0.1":
                return [(None, None, None, None, ("127.0.0.1", port))]
            if host == "api.1xm.ai":
                raise AssertionError("proxy route must not resolve target host locally")
            raise AssertionError(f"unexpected DNS lookup: {host}")

        route = resolve_provider_route(
            "https://api.1xm.ai/v1",
            "internet",
            {"HTTPS_PROXY": "http://127.0.0.1:29758"},
            resolver=proxy_only_resolver,
        )

        self.assertEqual(route.mode, "proxy")
        self.assertEqual(route.addresses, [])
        self.assertEqual(calls, [("127.0.0.1", 29758)])

    def test_direct_fake_ip_resolution_is_rejected_for_internet_profile(self):
        with self.assertRaisesRegex(ProviderNetworkError, "forbidden address"):
            resolve_provider_route(
                "https://api.1xm.ai/v1",
                "internet",
                {},
                resolver=resolver_for({"api.1xm.ai": "198.18.1.10"}),
            )

    def test_loopback_https_proxy_does_not_resolve_target_hostname_locally(self):
        calls = []

        def proxy_only_resolver(host, port, *args, **kwargs):
            calls.append((host, port))
            if host == "127.0.0.1":
                return [(None, None, None, None, ("127.0.0.1", port))]
            raise AssertionError(f"proxy route must not resolve target host locally: {host}")

        route = resolve_provider_route(
            "https://api.1xm.ai/v1",
            "internet",
            {"HTTPS_PROXY": "http://127.0.0.1:29758"},
            resolver=proxy_only_resolver,
        )

        self.assertEqual(route.mode, "proxy")
        self.assertEqual(route.proxy_url, "http://127.0.0.1:29758")
        self.assertEqual(route.proxy_origin, "http://127.0.0.1:29758")
        self.assertEqual(route.target_origin, "https://api.1xm.ai")
        self.assertEqual(route.addresses, [])
        self.assertEqual(calls, [("127.0.0.1", 29758)])

    def test_proxy_route_works_when_only_proxy_endpoint_has_local_dns(self):
        route = resolve_provider_route(
            "https://unresolvable-by-local-dns.example/v1",
            "internet",
            {"HTTPS_PROXY": "http://127.0.0.1:29758"},
            resolver=resolver_for({}),
        )

        self.assertEqual(route.mode, "proxy")
        self.assertEqual(route.addresses, [])
        self.assertEqual(route.target_origin, "https://unresolvable-by-local-dns.example")

    def test_private_literal_target_is_rejected_even_with_loopback_proxy(self):
        for url in ["https://192.168.1.20/v1", "https://127.0.0.1/v1", "https://169.254.169.254/v1"]:
            with self.subTest(url=url), self.assertRaisesRegex(ProviderNetworkError, "literal"):
                resolve_provider_route(
                    url,
                    "internet",
                    {"HTTPS_PROXY": "http://127.0.0.1:29758"},
                    resolver=resolver_for({}),
                )

    def test_remote_proxy_is_rejected_for_internet_profile(self):
        with self.assertRaisesRegex(ProviderNetworkError, "proxy"):
            resolve_provider_route(
                "https://api.1xm.ai/v1",
                "internet",
                {"HTTPS_PROXY": "http://proxy.example.test:8080"},
                resolver=resolver_for({"api.1xm.ai": "198.18.1.10", "proxy.example.test": "203.0.113.9"}),
            )

    def test_cross_origin_redirect_target_is_rejected_with_proxy_route(self):
        with self.assertRaisesRegex(ProviderNetworkError, "redirect"):
            resolve_provider_route(
                "https://evil.example.test/v1/models",
                "internet",
                {"HTTPS_PROXY": "http://127.0.0.1:29758"},
                resolver=resolver_for({"evil.example.test": "198.18.1.11"}),
                expected_origin="https://api.1xm.ai",
            )


if __name__ == "__main__":
    unittest.main()
