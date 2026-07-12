import os
import ipaddress
import stat
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from core.agent.credential_store import (
    AgentCredentialStore,
    AgentCredentialStoreError,
    CredentialOriginMismatch,
    mask_api_key,
    normalize_origin,
)
from core.agent.providers import ProviderService
from core.agent.store import AgentStore


def deterministic_provider_resolver(host, port, *args, **kwargs):
    try:
        ipaddress.ip_address(host)
        address = host
    except ValueError:
        address = "93.184.216.34"
    return [(None, None, None, None, (address, port))]


class AgentCredentialStoreTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.root = Path(self.temp_dir.name)
        self.store = AgentStore(self.root / "agent-runtime.db")
        self.credentials = AgentCredentialStore(self.store, self.root)

    def tearDown(self):
        self.temp_dir.cleanup()

    def test_round_trip_encrypts_at_rest_and_binds_exact_normalized_origin(self):
        result = self.credentials.put("1xm", "sk-unit-secret", "https://api.1xm.ai/v1")

        self.assertEqual(result, {"configured": True, "mask": "sk-…cret"})
        raw = self.store.get_agent_credential("1xm")
        self.assertEqual(raw["origin"], "https://api.1xm.ai")
        self.assertNotIn(b"sk-unit-secret", raw["encrypted_blob"])
        self.assertEqual(
            self.credentials.read_for_worker("1xm", "https://api.1xm.ai/chat/completions"),
            "sk-unit-secret",
        )

    def test_credential_origin_mismatch_rejects_worker_read(self):
        self.credentials.put("1xm", "sk-unit-secret", "https://api.1xm.ai/v1")

        with self.assertRaises(CredentialOriginMismatch):
            self.credentials.read_for_worker("1xm", "https://proxy.example/v1")

    def test_master_key_is_random_persisted_32_bytes_and_posix_0600(self):
        self.credentials.put("1xm", "sk-unit-secret", "https://api.1xm.ai/v1")
        key_path = self.root / "agent-master.key"

        first = key_path.read_bytes()
        self.assertEqual(len(first), 32)
        if os.name == "posix":
            self.assertEqual(stat.S_IMODE(key_path.stat().st_mode), 0o600)

        reopened = AgentCredentialStore(AgentStore(self.root / "agent-runtime.db"), self.root)
        self.assertEqual(reopened.read_for_worker("1xm", "https://api.1xm.ai/v1/models"), "sk-unit-secret")

    def test_existing_master_key_with_wrong_length_fails_closed(self):
        key_path = self.root / "agent-master.key"
        key_path.write_bytes(b"too-short")

        with self.assertRaisesRegex(AgentCredentialStoreError, "agent-master.key must be exactly 32 bytes"):
            self.credentials.put("1xm", "sk-unit-secret", "https://api.1xm.ai/v1")

        self.assertEqual(key_path.read_bytes(), b"too-short")

    def test_existing_master_key_posix_mode_is_tightened_before_use(self):
        if os.name != "posix":
            self.skipTest("POSIX mode tightening is only meaningful on POSIX")
        key_path = self.root / "agent-master.key"
        key_path.write_bytes(b"k" * 32)
        os.chmod(key_path, 0o644)

        self.credentials.put("1xm", "sk-unit-secret", "https://api.1xm.ai/v1")

        self.assertEqual(stat.S_IMODE(key_path.stat().st_mode), 0o600)

    def test_existing_master_key_symlink_fails_closed(self):
        key_path = self.root / "agent-master.key"
        external_key = self.root / "external-agent-master.key"
        external_key.write_bytes(b"k" * 32)
        try:
            key_path.symlink_to(external_key)
        except (NotImplementedError, OSError) as exc:
            self.skipTest(f"symlink creation is unavailable: {exc}")

        with self.assertRaisesRegex(AgentCredentialStoreError, "agent-master.key must be a regular file"):
            self.credentials.put("1xm", "sk-unit-secret", "https://api.1xm.ai/v1")

        self.assertTrue(key_path.is_symlink())
        self.assertEqual(external_key.read_bytes(), b"k" * 32)

    def test_first_time_master_key_creation_rereads_concurrent_winner(self):
        key_path = self.root / "agent-master.key"
        real_open = os.open
        created_by_winner = b"w" * 32

        def racing_open(path, flags, mode=0o777, *args, **kwargs):
            if Path(path) == key_path and flags & os.O_EXCL:
                key_path.write_bytes(created_by_winner)
                if os.name == "posix":
                    os.chmod(key_path, 0o600)
                raise FileExistsError(path)
            return real_open(path, flags, mode, *args, **kwargs)

        with patch("core.agent.credential_store.os.open", side_effect=racing_open):
            self.credentials.put("1xm", "sk-unit-secret", "https://api.1xm.ai/v1")

        self.assertEqual(key_path.read_bytes(), created_by_winner)
        reopened = AgentCredentialStore(AgentStore(self.root / "agent-runtime.db"), self.root)
        self.assertEqual(reopened.read_for_worker("1xm", "https://api.1xm.ai/v1/models"), "sk-unit-secret")

    def test_normalize_origin_rejects_userinfo_and_handles_default_ports_and_ipv6(self):
        self.assertEqual(normalize_origin("https://api.1xm.ai:443/v1"), "https://api.1xm.ai")
        self.assertEqual(normalize_origin("http://127.0.0.1:80/v1"), "http://127.0.0.1")
        self.assertEqual(normalize_origin("http://[::1]:11434/v1"), "http://[::1]:11434")
        with self.assertRaises(ValueError):
            normalize_origin("https://user:pass@api.1xm.ai/v1")

    def test_redirect_never_carries_authorization_to_a_new_origin(self):
        service = ProviderService(self.store, data_root=self.root, resolver=deterministic_provider_resolver)
        service.store_credential("1xm", "sk-unit-secret")

        with self.assertRaises(CredentialOriginMismatch):
            service.follow_provider_redirect(
                "1xm",
                "https://api.1xm.ai/v1/chat/completions",
                "https://proxy.example/v1/chat/completions",
            )

    def test_mask_api_key_keeps_only_public_preview(self):
        self.assertEqual(mask_api_key("sk-unit-secret"), "sk-…cret")
        self.assertEqual(mask_api_key("short"), "••••")
        self.assertEqual(mask_api_key(""), "")


if __name__ == "__main__":
    unittest.main()
