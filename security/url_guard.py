"""Strict SSRF, DNS-rebinding, redirect, size, timeout, and MIME guard for URL ingestion."""

from __future__ import annotations

import ipaddress
import socket
from dataclasses import dataclass
from typing import Optional, Tuple
from urllib.parse import urljoin, urlparse

import httpx

from backend.database.config import get_settings

ALLOWED_MIME_PREFIXES = (
    "text/csv",
    "text/tab-separated-values",
    "text/plain",
    "application/json",
    "application/octet-stream",
    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    "application/x-hdf",
    "application/x-hdf5",
    "application/gzip",
    "image/png",
    "image/tiff",
    "image/jpeg",
)

BLOCKED_HOSTNAMES = {
    "localhost",
    "localhost.localdomain",
    "ip6-localhost",
    "ip6-loopback",
    "metadata.google.internal",
    "metadata",
    "instance-data",
}


class UnsafeURLError(ValueError):
    """Raised whenever a URL violates SSRF, protocol, DNS, redirect, size, or MIME safety rules."""


@dataclass
class SafeFetchResult:
    final_url: str
    sanitized_domain: str
    content_type: str
    filename: str
    content: bytes


def _is_forbidden_ip(ip_str: str) -> bool:
    try:
        ip = ipaddress.ip_address(ip_str)
    except ValueError:
        return True
    return (
        ip.is_private
        or ip.is_loopback
        or ip.is_link_local
        or ip.is_multicast
        or ip.is_reserved
        or ip.is_unspecified
        or (isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None and _is_forbidden_ip(str(ip.ipv4_mapped)))
    )


def validate_url_target(url: str, *, allow_http: Optional[bool] = None) -> Tuple[str, list[str]]:
    """Validate URL scheme, hostname, and resolved IP addresses against SSRF & private network ranges."""
    settings = get_settings()
    if allow_http is None:
        allow_http = settings.allow_http_public_urls

    parsed = urlparse(url.strip())
    allowed_schemes = {"https"} | ({"http"} if allow_http else set())
    if parsed.scheme.lower() not in allowed_schemes:
        raise UnsafeURLError(
            f"Protocol '{parsed.scheme}' is not allowed. Allowed schemes: {sorted(allowed_schemes)}."
        )
    if parsed.username or parsed.password:
        raise UnsafeURLError("Credentials embedded in URLs are prohibited.")

    hostname = (parsed.hostname or "").strip().lower()
    if not hostname:
        raise UnsafeURLError("URL must include a valid hostname.")
    if hostname in BLOCKED_HOSTNAMES or hostname.endswith(".local") or hostname.endswith(".internal"):
        raise UnsafeURLError(f"Hostname '{hostname}' is blocked by private-network SSRF policy.")

    # Direct IP literal check
    try:
        ipaddress.ip_address(hostname)
        if _is_forbidden_ip(hostname):
            raise UnsafeURLError(f"IP address '{hostname}' belongs to a blocked private/loopback/link-local range.")
        return hostname, [hostname]
    except ValueError:
        pass

    # DNS resolution check (guards against DNS rebinding to internal IPs)
    try:
        addr_info = socket.getaddrinfo(hostname, parsed.port or (443 if parsed.scheme == "https" else 80), type=socket.SOCK_STREAM)
    except socket.gaierror as exc:
        raise UnsafeURLError(f"Unable to resolve hostname '{hostname}': {exc}") from exc

    resolved_ips = sorted({info[4][0] for info in addr_info})
    if not resolved_ips:
        raise UnsafeURLError(f"Hostname '{hostname}' resolved to no addresses.")
    for ip in resolved_ips:
        if _is_forbidden_ip(ip):
            raise UnsafeURLError(
                f"Hostname '{hostname}' resolved to forbidden private/internal IP '{ip}' (SSRF blocked)."
            )
    return hostname, resolved_ips


def _validate_mime_and_content(content_type: str, data: bytes) -> None:
    base_mime = content_type.split(";")[0].strip().lower()
    if base_mime and not any(base_mime.startswith(p) for p in ALLOWED_MIME_PREFIXES):
        raise UnsafeURLError(f"MIME type '{base_mime}' is not permitted for biological dataset ingestion.")
    # Reject HTML/script payloads masquerading as data files
    head = data[:512].lstrip().lower()
    if head.startswith((b"<!doctype html", b"<html", b"<script", b"<?php", b"\x7felf", b"mz\x90")):
        raise UnsafeURLError("Downloaded payload matches blocked executable or HTML/script signature.")


def fetch_url_safely(url: str, *, allow_http: Optional[bool] = None) -> SafeFetchResult:
    """Safely fetch a dataset from a remote URL with per-hop SSRF, redirect, timeout, size, and MIME enforcement."""
    settings = get_settings()
    current_url = url.strip()
    max_redirects = settings.url_fetch_max_redirects
    max_bytes = settings.url_fetch_max_bytes
    timeout = httpx.Timeout(settings.url_fetch_timeout_seconds)

    with httpx.Client(follow_redirects=False, timeout=timeout) as client:
        for hop in range(max_redirects + 1):
            hostname, _ = validate_url_target(current_url, allow_http=allow_http)
            with client.stream("GET", current_url, headers={"User-Agent": "UCCA-SafeFetcher/1.0"}) as resp:
                if resp.status_code in (301, 302, 303, 307, 308):
                    location = resp.headers.get("location")
                    if not location:
                        raise UnsafeURLError("Redirect response missing Location header.")
                    if hop >= max_redirects:
                        raise UnsafeURLError(f"Exceeded maximum redirect limit ({max_redirects}).")
                    current_url = urljoin(current_url, location)
                    continue

                if resp.status_code >= 400:
                    raise UnsafeURLError(f"Remote server returned HTTP {resp.status_code}.")

                content_length = resp.headers.get("content-length")
                if content_length and content_length.isdigit() and int(content_length) > max_bytes:
                    raise UnsafeURLError(f"Remote file exceeds max allowed size ({max_bytes} bytes).")

                chunks = bytearray()
                for chunk in resp.iter_bytes(chunk_size=65536):
                    chunks.extend(chunk)
                    if len(chunks) > max_bytes:
                        raise UnsafeURLError(f"Streamed response exceeded max allowed size ({max_bytes} bytes).")

                data = bytes(chunks)
                content_type = resp.headers.get("content-type", "application/octet-stream")
                _validate_mime_and_content(content_type, data)
                parsed_final = urlparse(current_url)
                filename = parsed_final.path.rsplit("/", 1)[-1] or "remote_dataset.tsv"
                return SafeFetchResult(
                    final_url=current_url,
                    sanitized_domain=hostname,
                    content_type=content_type,
                    filename=filename,
                    content=data,
                )

    raise UnsafeURLError("URL fetch failed due to excessive redirects.")
