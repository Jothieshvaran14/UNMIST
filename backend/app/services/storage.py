"""Private object storage for uploaded originals and derived artifacts.

Design constraints:
  * Keys are **app-generated** (document id + a random component). User input
    never reaches a filesystem path, so traversal and injection are impossible
    by construction, not by sanitisation.
  * The store is private: there are no public URLs, no CDN, and no bucket
    listing. Access always goes through an authorized API path.
  * Originals are immutable. ``put`` refuses to overwrite, so a document's
    bytes can never be silently replaced after ingestion.
  * Integrity is verified by content hash on read (``get_verified``), so silent
    corruption or tampering is detected rather than propagated.

The local backend is the default and works without any cloud credentials. A
future S3-compatible backend only needs to implement the same ``ObjectStore``
surface; nothing in the domain layer knows which backend is in use.
"""

from __future__ import annotations

import hashlib
import os
import re
import secrets
from abc import ABC, abstractmethod
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from ..config import Settings, get_settings
from ..errors import ConflictError, NotFoundError, ValidationError

# Characters permitted in a storage key. Deliberately restrictive: a key is a
# private internal identifier, not a user-facing filename.
_KEY_SEGMENT = r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}"


@dataclass(frozen=True)
class ObjectStat:
    size_bytes: int
    content_hash: str


class ObjectStoreError(Exception):
    """Backend failure (I/O, permissions). Never contains user content."""


class ObjectStore(ABC):
    """Minimal, auditable surface for private object storage."""

    @abstractmethod
    def put(self, key: str, data: bytes, *, expected_hash: Optional[str] = None) -> None:
        """Store bytes immutably. Raises if the key already exists."""

    @abstractmethod
    def get(self, key: str) -> bytes:
        """Return object bytes, or raise ``NotFoundError``."""

    @abstractmethod
    def exists(self, key: str) -> bool:
        ...

    @abstractmethod
    def delete(self, key: str) -> None:
        """Permanently delete. Raises ``NotFoundError`` if absent."""

    @abstractmethod
    def stat(self, key: str) -> ObjectStat:
        ...

    def healthcheck(self) -> None:
        """Verify the backend is reachable and writable.

        Readiness uses this rather than only checking a cached client, because
        a client object can exist while credentials, permissions, or the
        bucket are unusable. The probe is removed immediately.
        """
        key = f"health/probe-{secrets.token_hex(12)}"
        self.put(key, b"unmist-readiness-probe")
        self.delete(key)

    def get_verified(self, key: str, expected_hash: str) -> bytes:
        """Return bytes after verifying the stored SHA-256 matches."""
        data = self.get(key)
        actual = hashlib.sha256(data).hexdigest()
        if actual != expected_hash:
            raise ObjectStoreError(
                f"Integrity check failed for object '{key}': stored hash does not match"
            )
        return data


def _validate_key(key: str) -> str:
    """Reject any key that is not a clean, relative, app-generated path."""
    if not key or key.startswith("/") or key.startswith("\\"):
        raise ValidationError("Storage key must be a relative path", code="invalid_key")
    if "\x00" in key or "\\" in key:
        raise ValidationError("Storage key contains illegal characters", code="invalid_key")
    if ".." in key.split("/"):
        raise ValidationError("Storage key must not traverse directories", code="invalid_key")
    # Each segment must match the allowed pattern; no leading dots, so hidden
    # files and dot-directories can never appear under the private root.
    for segment in key.split("/"):
        if not re.fullmatch(_KEY_SEGMENT, segment):
            raise ValidationError("Storage key contains an illegal segment", code="invalid_key")
    return key


def generate_document_key(document_id: str, *, kind: str = "originals", suffix: str = "") -> str:
    """Build an opaque, app-generated key for a document artifact.

    The user's filename is never part of the key; it is kept only as display
    metadata on the document row. The key carries a random token, so two
    uploads of identical bytes still get distinct storage objects.
    """
    if kind not in {"originals", "pages", "derived"}:
        raise ValidationError(f"Unknown storage kind '{kind}'", code="invalid_key")
    token = secrets.token_hex(16)
    safe_id = _validate_key(document_id)
    tail = f"-{suffix}" if suffix else ""
    key = f"documents/{safe_id}/{kind}/{token}{tail}"
    return _validate_key(key)


def generate_page_key(document_id: str, page_number: int, *, content_hash: str) -> str:
    """Build a **deterministic** key for a preprocessed page artifact.

    Unlike ``generate_document_key`` the key is derived from ``(document,
    page_number, content_hash)`` rather than a random token. That makes page
    artifact writes idempotent: a redelivered or retried job recomputes the same
    key, finds the object already present, and reuses it instead of creating a
    duplicate. Because the content hash is part of the key, reprocessing a page
    whose pixels changed naturally produces a new object.
    """
    if page_number < 1:
        raise ValidationError("page_number must be >= 1", code="invalid_key")
    safe_id = _validate_key(document_id)
    safe_hash = content_hash.lower()[:64]
    if not re.fullmatch(r"[0-9a-f]{6,64}", safe_hash):
        raise ValidationError("content_hash must be hexadecimal", code="invalid_key")
    key = f"documents/{safe_id}/pages/p{page_number:05d}-{safe_hash}.png"
    return _validate_key(key)


class LocalObjectStore(ObjectStore):
    """Filesystem-backed store rooted at a single private directory."""

    def __init__(self, root: Path):
        self.root = root.resolve()

    def _path(self, key: str) -> Path:
        _validate_key(key)
        candidate = (self.root / key).resolve()
        # Defence in depth: even with a validated key, confirm containment.
        if not candidate.is_relative_to(self.root):
            raise ValidationError("Storage key escapes the storage root", code="invalid_key")
        return candidate

    def put(self, key: str, data: bytes, *, expected_hash: Optional[str] = None) -> None:
        if expected_hash is not None:
            actual = hashlib.sha256(data).hexdigest()
            if actual != expected_hash:
                raise ObjectStoreError("Refusing to store bytes that fail the hash check")
        path = self._path(key)
        if path.exists():
            raise ConflictError("Storage object already exists", code="object_exists")
        path.parent.mkdir(parents=True, exist_ok=True)
        # Write to a private temp file then atomically rename, so a crash never
        # leaves a partially-written object visible under the final key.
        tmp = path.with_name(path.name + f".tmp{os.getpid()}{secrets.token_hex(4)}")
        try:
            with open(tmp, "wb") as handle:
                handle.write(data)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(tmp, path)
        finally:
            if tmp.exists():
                try:
                    tmp.unlink()
                except OSError:
                    pass
        os.chmod(path, 0o600)

    def get(self, key: str) -> bytes:
        path = self._path(key)
        if not path.is_file():
            raise NotFoundError("Storage object not found", code="object_not_found")
        try:
            return path.read_bytes()
        except OSError as exc:
            raise ObjectStoreError(f"Failed to read object '{key}'") from exc

    def exists(self, key: str) -> bool:
        return self._path(key).is_file()

    def delete(self, key: str) -> None:
        path = self._path(key)
        if not path.is_file():
            raise NotFoundError("Storage object not found", code="object_not_found")
        try:
            path.unlink()
        except OSError as exc:
            raise ObjectStoreError(f"Failed to delete object '{key}'") from exc

    def stat(self, key: str) -> ObjectStat:
        path = self._path(key)
        if not path.is_file():
            raise NotFoundError("Storage object not found", code="object_not_found")
        data = path.read_bytes()
        return ObjectStat(size_bytes=len(data), content_hash=hashlib.sha256(data).hexdigest())


class S3ObjectStore(ObjectStore):
    """Private S3-compatible object storage (AWS S3, MinIO, and compatible).

    Objects are never made public: no ACLs or bucket policies are created by
    this adapter, and there are no public URLs. Encryption at rest is applied
    only when explicitly configured; the adapter does not claim it otherwise.
    """

    def __init__(self, settings: Settings):
        try:
            import boto3
            from botocore.config import Config
            from botocore.exceptions import ClientError, ParamValidationError
        except ImportError as exc:  # pragma: no cover - depends on deployment image
            raise ObjectStoreError(
                "STORAGE_BACKEND=s3 requires the 'boto3' package to be installed"
            ) from exc

        self._client_error = ClientError
        self._param_validation_error = ParamValidationError
        self.bucket = settings.storage_s3_bucket
        self.server_side_encryption = settings.storage_s3_server_side_encryption
        self.kms_key_id = settings.storage_s3_kms_key_id

        client_kwargs: dict = {
            "region_name": settings.storage_s3_region,
            "use_ssl": settings.storage_s3_use_ssl,
            "config": Config(
                signature_version="s3v4",
                s3={"addressing_style": settings.storage_s3_addressing_style},
                connect_timeout=settings.storage_s3_connect_timeout_seconds,
                read_timeout=settings.storage_s3_read_timeout_seconds,
                retries={
                    "max_attempts": settings.storage_s3_max_attempts,
                    "mode": "standard",
                },
            ),
        }
        if settings.storage_s3_endpoint_url:
            client_kwargs["endpoint_url"] = settings.storage_s3_endpoint_url
        if settings.storage_s3_access_key_id:
            client_kwargs["aws_access_key_id"] = settings.storage_s3_access_key_id
            client_kwargs["aws_secret_access_key"] = (
                settings.storage_s3_secret_access_key
            )
        self.client = boto3.client("s3", **client_kwargs)

    @staticmethod
    def _error_code(exc: Exception) -> str:
        response = getattr(exc, "response", None) or {}
        return str((response.get("Error") or {}).get("Code") or "")

    def _is_not_found(self, exc: Exception) -> bool:
        return self._error_code(exc) in {"404", "NoSuchKey", "NotFound"}

    def _is_precondition(self, exc: Exception) -> bool:
        return self._error_code(exc) in {
            "412",
            "PreconditionFailed",
            "ConditionalRequestConflict",
        }

    def healthcheck(self) -> None:
        """Validate reachability, credentials, and bucket access.

        Deliberately read-only: a readiness probe may run every few seconds and
        must not write objects on every tick. Runtime write failures are still
        surfaced as ``ObjectStoreError`` on the operation that needs them.
        """
        try:
            self.client.head_bucket(Bucket=self.bucket)
        except self._client_error as exc:
            raise ObjectStoreError("S3 bucket is not reachable") from exc

    def _put_kwargs(self, key: str, data: bytes) -> dict:
        actual = hashlib.sha256(data).hexdigest()
        kwargs: dict = {
            "Bucket": self.bucket,
            "Key": key,
            "Body": data,
            "ContentType": "application/octet-stream",
            # Stored server-side so stat() can report integrity without
            # downloading the object.
            "Metadata": {"sha256": actual},
        }
        if self.server_side_encryption:
            kwargs["ServerSideEncryption"] = self.server_side_encryption
        if self.kms_key_id:
            kwargs["SSEKMSKeyId"] = self.kms_key_id
        return kwargs

    def put(self, key: str, data: bytes, *, expected_hash: Optional[str] = None) -> None:
        _validate_key(key)
        if expected_hash is not None:
            actual = hashlib.sha256(data).hexdigest()
            if actual != expected_hash:
                raise ObjectStoreError("Refusing to store bytes that fail the hash check")
        # Fail fast on the common retry path. The conditional write below is
        # still the race-safe guarantee on AWS S3 and MinIO; this check also
        # covers compatible services that ignore If-None-Match.
        if self.exists(key):
            raise ConflictError("Storage object already exists", code="object_exists")
        kwargs = self._put_kwargs(key, data)
        try:
            # Conditional create preserves the ObjectStore immutability contract
            # without a read-then-write race. MinIO and AWS S3 both support it;
            # if a compatible service rejects the parameter, fall back to a
            # checked write.
            self.client.put_object(IfNoneMatch="*", **kwargs)
        except self._param_validation_error:
            if self.exists(key):
                raise ConflictError("Storage object already exists", code="object_exists")
            try:
                self.client.put_object(**kwargs)
            except self._client_error as exc:  # pragma: no cover - backend-specific
                raise ObjectStoreError(f"Failed to store object '{key}'") from exc
        except self._client_error as exc:
            if self._is_precondition(exc):
                raise ConflictError("Storage object already exists", code="object_exists")
            raise ObjectStoreError(f"Failed to store object '{key}'") from exc

    def get(self, key: str) -> bytes:
        _validate_key(key)
        try:
            response = self.client.get_object(Bucket=self.bucket, Key=key)
            return response["Body"].read()
        except self._client_error as exc:
            if self._is_not_found(exc):
                raise NotFoundError("Storage object not found", code="object_not_found")
            raise ObjectStoreError(f"Failed to read object '{key}'") from exc

    def exists(self, key: str) -> bool:
        _validate_key(key)
        try:
            self.client.head_object(Bucket=self.bucket, Key=key)
            return True
        except self._client_error as exc:
            if self._is_not_found(exc):
                return False
            raise ObjectStoreError(f"Failed to inspect object '{key}'") from exc

    def delete(self, key: str) -> None:
        _validate_key(key)
        if not self.exists(key):
            raise NotFoundError("Storage object not found", code="object_not_found")
        try:
            self.client.delete_object(Bucket=self.bucket, Key=key)
        except self._client_error as exc:
            raise ObjectStoreError(f"Failed to delete object '{key}'") from exc

    def stat(self, key: str) -> ObjectStat:
        _validate_key(key)
        try:
            response = self.client.head_object(Bucket=self.bucket, Key=key)
        except self._client_error as exc:
            if self._is_not_found(exc):
                raise NotFoundError("Storage object not found", code="object_not_found")
            raise ObjectStoreError(f"Failed to inspect object '{key}'") from exc
        size = int(response.get("ContentLength") or 0)
        metadata = response.get("Metadata") or {}
        digest = str(metadata.get("sha256") or "")
        if not digest:
            # Older objects written before metadata was recorded: compute it
            # once from the bytes rather than returning a misleading value.
            digest = hashlib.sha256(self.get(key)).hexdigest()
        return ObjectStat(size_bytes=size, content_hash=digest)


_store: Optional[ObjectStore] = None


def get_object_store(settings: Optional[Settings] = None) -> ObjectStore:
    """Return the configured store, constructing it on first use."""
    global _store
    if _store is not None:
        return _store
    resolved = settings or get_settings()
    backend = resolved.storage_backend.lower()
    if backend == "local":
        root = Path(resolved.storage_local_dir).expanduser()
        root.mkdir(parents=True, exist_ok=True)
        _store = LocalObjectStore(root)
    elif backend == "s3":
        _store = S3ObjectStore(resolved)
    else:
        # Fail loudly rather than silently writing to an unexpected location.
        raise ObjectStoreError(f"Unsupported storage backend '{resolved.storage_backend}'")
    return _store


def reset_object_store_for_tests() -> None:
    global _store
    _store = None
