"""Field-level encryption for sensitive values (PAN, bank account numbers, marketplace credentials)."""

import json

from cryptography.fernet import Fernet, InvalidToken

from app.core.config import settings

KEY_VERSION = 1


def _fernet() -> Fernet:
    return Fernet(settings.data_encryption_key.get_secret_value().encode())


def encrypt_str(value: str) -> bytes:
    return _fernet().encrypt(value.encode())


def decrypt_str(token: bytes) -> str:
    try:
        return _fernet().decrypt(token).decode()
    except InvalidToken as exc:  # pragma: no cover - indicates key rotation/misconfiguration
        raise RuntimeError("Unable to decrypt value: wrong DATA_ENCRYPTION_KEY?") from exc


def encrypt_json(value: dict) -> bytes:
    return encrypt_str(json.dumps(value))


def decrypt_json(token: bytes) -> dict:
    return json.loads(decrypt_str(token))


def last4(value: str) -> str:
    return value[-4:] if value else ""
