from __future__ import annotations

import os
import stat
import threading
from pathlib import Path
from urllib.parse import urlparse

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from core.agent.store import AgentStore


class AgentCredentialStoreError(RuntimeError):
    pass


_MASTER_KEY_LOCK = threading.Lock()


class CredentialOriginMismatch(RuntimeError):
    def __init__(self, provider_id: str):
        self.provider_id = provider_id
        super().__init__(f"credential origin mismatch for provider {provider_id}")


def mask_api_key(api_key: str) -> str:
    value = str(api_key or "")
    if not value:
        return ""
    if len(value) < 8:
        return "••••"
    return f"{value[:3]}…{value[-4:]}"


def normalize_origin(url: str) -> str:
    parsed = urlparse(str(url or "").strip())
    if not parsed.scheme or not parsed.hostname:
        raise ValueError("provider URL must include scheme and hostname")
    if parsed.username or parsed.password:
        raise ValueError("provider URL must not include userinfo")
    scheme = parsed.scheme.lower()
    host = parsed.hostname.lower()
    port = parsed.port
    if ":" in host and not host.startswith("["):
        host = f"[{host}]"
    default_port = (scheme == "https" and port == 443) or (scheme == "http" and port == 80)
    if port and not default_port:
        return f"{scheme}://{host}:{port}"
    return f"{scheme}://{host}"


class AgentCredentialStore:
    def __init__(self, store: AgentStore, data_root: str | Path):
        self.store = store
        self.data_root = Path(data_root)

    def put(self, provider_id: str, api_key: str, origin: str) -> dict:
        normalized_origin = normalize_origin(origin)
        nonce = os.urandom(12)
        ciphertext = AESGCM(self._master_key()).encrypt(
            nonce,
            str(api_key or "").encode("utf-8"),
            normalized_origin.encode("utf-8"),
        )
        mask = mask_api_key(api_key)
        self.store.upsert_agent_credential(provider_id, normalized_origin, nonce + ciphertext, mask)
        return {"configured": True, "mask": mask}

    def read_for_worker(self, provider_id: str, expected_origin: str) -> str:
        row = self.store.get_agent_credential(provider_id)
        normalized_origin = normalize_origin(expected_origin)
        if not row or row["origin"] != normalized_origin:
            raise CredentialOriginMismatch(provider_id)
        blob = row["encrypted_blob"]
        plaintext = AESGCM(self._master_key()).decrypt(
            blob[:12],
            blob[12:],
            row["origin"].encode("utf-8"),
        )
        return plaintext.decode("utf-8")

    def public_status(self, provider_id: str) -> dict:
        row = self.store.get_agent_credential(provider_id)
        if not row:
            return {"configured": False, "mask": ""}
        return {"configured": True, "mask": row["mask"]}

    def _master_key(self) -> bytes:
        path = self.data_root / "agent-master.key"
        self.data_root.mkdir(parents=True, exist_ok=True)
        with _MASTER_KEY_LOCK:
            while True:
                try:
                    return self._read_existing_master_key(path)
                except FileNotFoundError:
                    pass

                key = os.urandom(32)
                try:
                    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
                except FileExistsError:
                    continue
                try:
                    with os.fdopen(fd, "wb") as f:
                        f.write(key)
                except Exception:
                    try:
                        path.unlink()
                    except OSError:
                        pass
                    raise
                if os.name == "posix":
                    os.chmod(path, 0o600)
                return key

    def _read_existing_master_key(self, path: Path) -> bytes:
        mode = path.lstat().st_mode
        if not stat.S_ISREG(mode):
            raise AgentCredentialStoreError("agent-master.key must be a regular file")
        if os.name == "posix":
            os.chmod(path, 0o600)
            mode = path.lstat().st_mode
            if stat.S_IMODE(mode) != 0o600:
                raise AgentCredentialStoreError("agent-master.key must have POSIX mode 0600")
        key = path.read_bytes()
        if len(key) != 32:
            raise AgentCredentialStoreError("agent-master.key must be exactly 32 bytes")
        return key
