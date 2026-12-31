"""Metadata Privacy Filter ensuring Developer Monitoring NEVER receives raw biological data, matrices, PII, or private URLs."""

from __future__ import annotations

import re
from typing import Any, Dict, List

FORBIDDEN_KEYS = {
    "raw_matrix",
    "expression_matrix",
    "counts_matrix",
    "raw_bytes",
    "file_content",
    "patient_id",
    "patient_name",
    "email",
    "full_name",
    "password",
    "password_hash",
    "token",
    "api_key",
    "secret",
    "raw_storage_uri",
    "origin_url",
    "private_url",
    "chain_of_thought",
    "hidden_reasoning",
}

EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
URL_RE = re.compile(r"https?://[^\s\"'<>]+")
PATH_RE = re.compile(r"(?:/home/|/Users/|C:\\\\Users\\\\)[^\s\"'<>]+")


def sanitize_text_for_developer(text: str) -> str:
    """Strip emails, full URLs (keeping only protocol/redacted tag), and user filesystem paths."""
    cleaned = EMAIL_RE.sub("[REDACTED_EMAIL]", text)
    cleaned = URL_RE.sub("[REDACTED_URL]", cleaned)
    cleaned = PATH_RE.sub("[REDACTED_PATH]", cleaned)
    return cleaned[:1000]


def filter_metadata_payload(payload: Dict[str, Any]) -> Dict[str, Any]:
    """Recursively strip forbidden private keys and redact sensitive text patterns."""
    sanitized: Dict[str, Any] = {}
    for key, value in payload.items():
        lower_key = key.lower()
        if lower_key in FORBIDDEN_KEYS or any(tok in lower_key for tok in ("matrix", "secret", "password", "patient", "raw_data")):
            sanitized[key] = "[REDACTED_BY_PRIVACY_FILTER]"
            continue
        if isinstance(value, dict):
            sanitized[key] = filter_metadata_payload(value)
        elif isinstance(value, list):
            sanitized[key] = [
                filter_metadata_payload(v)
                if isinstance(v, dict)
                else (sanitize_text_for_developer(v) if isinstance(v, str) else v)
                for v in value[:50]
            ]
        elif isinstance(value, str):
            sanitized[key] = sanitize_text_for_developer(value)
        else:
            sanitized[key] = value
    return sanitized
