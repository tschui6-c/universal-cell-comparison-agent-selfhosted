"""Symmetric encryption and hashing helpers for sensitive metadata and integrity verification."""

from __future__ import annotations

import base64
import hashlib
from cryptography.fernet import Fernet

from backend.database.config import get_settings


def _get_fernet() -> Fernet:
    settings = get_settings()
    if settings.encryption_master_key:
        key = settings.encryption_master_key.encode("utf-8")
    else:
        # Derive deterministic dev Fernet key from JWT secret if master key unset
        digest = hashlib.sha256(settings.jwt_secret_key.encode("utf-8")).digest()
        key = base64.urlsafe_b64encode(digest)
    return Fernet(key)


def encrypt_secret(plaintext: str) -> str:
    return _get_fernet().encrypt(plaintext.encode("utf-8")).decode("utf-8")


def decrypt_secret(ciphertext: str) -> str:
    return _get_fernet().decrypt(ciphertext.encode("utf-8")).decode("utf-8")


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()
