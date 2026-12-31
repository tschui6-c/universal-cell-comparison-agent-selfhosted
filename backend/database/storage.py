"""Decoupled object storage abstraction supporting immutable local storage and S3-compatible adapters."""

from __future__ import annotations

import hashlib
import shutil
from abc import ABC, abstractmethod
from pathlib import Path
from typing import Tuple

from backend.database.config import get_settings


class ObjectStorageAdapter(ABC):
    @abstractmethod
    def put_bytes(self, relative_key: str, data: bytes) -> Tuple[str, str]:
        """Store immutable bytes and return (storage_uri, sha256_digest)."""

    @abstractmethod
    def read_bytes(self, storage_uri: str) -> bytes:
        """Read bytes from storage URI."""

    @abstractmethod
    def resolve_local_path(self, storage_uri: str) -> Path:
        """Return a readable local path (downloading to temp cache for remote S3)."""

    @abstractmethod
    def exists(self, storage_uri: str) -> bool:
        """Check whether an object exists."""


class LocalObjectStorage(ObjectStorageAdapter):
    """Immutable local filesystem object store (default for self-hosted development & single-node deployments)."""

    def __init__(self, root_dir: Path) -> None:
        self.root_dir = root_dir.resolve()
        self.root_dir.mkdir(parents=True, exist_ok=True)

    def _safe_target(self, relative_key: str) -> Path:
        clean = relative_key.lstrip("/").replace("..", "")
        target = (self.root_dir / clean).resolve()
        if not str(target).startswith(str(self.root_dir)):
            raise ValueError("Invalid storage key escaping storage root")
        target.parent.mkdir(parents=True, exist_ok=True)
        return target

    def put_bytes(self, relative_key: str, data: bytes) -> Tuple[str, str]:
        digest = hashlib.sha256(data).hexdigest()
        target = self._safe_target(relative_key)
        target.write_bytes(data)
        return f"local://{relative_key.lstrip('/')}", digest

    def put_file(self, relative_key: str, source_path: Path) -> Tuple[str, str]:
        data = source_path.read_bytes()
        return self.put_bytes(relative_key, data)

    def resolve_local_path(self, storage_uri: str) -> Path:
        if storage_uri.startswith("local://"):
            rel = storage_uri[len("local://") :]
            return self._safe_target(rel)
        p = Path(storage_uri).resolve()
        if not str(p).startswith(str(self.root_dir)):
            raise ValueError("Unauthorized storage path access")
        return p

    def read_bytes(self, storage_uri: str) -> bytes:
        return self.resolve_local_path(storage_uri).read_bytes()

    def exists(self, storage_uri: str) -> bool:
        try:
            return self.resolve_local_path(storage_uri).exists()
        except ValueError:
            return False


class S3ObjectStorageAdapter(ObjectStorageAdapter):
    """S3-compatible object storage adapter (AWS S3 / MinIO / GCS Interop).

    Status: PENDING EXTERNAL CONFIGURATION unless S3 credentials and boto3 are configured.
    """

    def __init__(self, endpoint_url: str, bucket: str, access_key: str, secret_key: str, region: str) -> None:
        self.endpoint_url = endpoint_url
        self.bucket = bucket
        self.region = region
        if not access_key or not secret_key:
            raise RuntimeError(
                "S3ObjectStorageAdapter is PENDING EXTERNAL CONFIGURATION: "
                "set S3_ACCESS_KEY_ID, S3_SECRET_ACCESS_KEY, and S3_BUCKET_NAME."
            )
        try:
            import boto3  # type: ignore
        except ImportError as exc:
            raise RuntimeError("Install boto3 to enable S3ObjectStorageAdapter") from exc
        self.client = boto3.client(
            "s3",
            endpoint_url=endpoint_url or None,
            aws_access_key_id=access_key,
            aws_secret_access_key=secret_key,
            region_name=region,
        )
        self.cache_dir = get_settings().storage_root / "_s3_cache"
        self.cache_dir.mkdir(parents=True, exist_ok=True)

    def put_bytes(self, relative_key: str, data: bytes) -> Tuple[str, str]:
        digest = hashlib.sha256(data).hexdigest()
        key = relative_key.lstrip("/")
        self.client.put_object(Bucket=self.bucket, Key=key, Body=data)
        return f"s3://{self.bucket}/{key}", digest

    def resolve_local_path(self, storage_uri: str) -> Path:
        if not storage_uri.startswith(f"s3://{self.bucket}/"):
            raise ValueError("Invalid S3 URI")
        key = storage_uri[len(f"s3://{self.bucket}/") :]
        local_cached = (self.cache_dir / key.replace("/", "_")).resolve()
        self.client.download_file(self.bucket, key, str(local_cached))
        return local_cached

    def read_bytes(self, storage_uri: str) -> bytes:
        return self.resolve_local_path(storage_uri).read_bytes()

    def exists(self, storage_uri: str) -> bool:
        try:
            key = storage_uri[len(f"s3://{self.bucket}/") :]
            self.client.head_object(Bucket=self.bucket, Key=key)
            return True
        except Exception:
            return False


def get_storage() -> ObjectStorageAdapter:
    settings = get_settings()
    if settings.storage_backend.lower() == "s3":
        return S3ObjectStorageAdapter(
            endpoint_url=settings.s3_endpoint_url,
            bucket=settings.s3_bucket_name,
            access_key=settings.s3_access_key_id,
            secret_key=settings.s3_secret_access_key,
            region=settings.s3_region,
        )
    return LocalObjectStorage(settings.storage_root)
