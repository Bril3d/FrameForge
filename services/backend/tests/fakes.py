import asyncio
import hashlib
from pathlib import Path
from typing import Any

from app.core.errors import AppError
from app.domain.assets import validate_object_key
from app.infrastructure.storage import ObjectHead


class InMemoryObjectStorage:
    """In-memory ObjectStoragePort fake for fast deterministic tests."""

    def __init__(self) -> None:
        self.objects: dict[str, bytes] = {}
        self.content_types: dict[str, str] = {}
        self.bucket_ensured = False

    async def ensure_bucket(self) -> None:
        self.bucket_ensured = True

    async def create_presigned_put_url(
        self,
        *,
        key: str,
        content_type: str,
        expires_in_seconds: int,
    ) -> str:
        validate_object_key(key)
        return (
            f"http://minio.test/frameforge-test/{key}"
            f"?X-Amz-Expires={expires_in_seconds}&Content-Type={content_type}"
        )

    async def create_presigned_get_url(
        self,
        *,
        key: str,
        expires_in_seconds: int,
    ) -> str:
        validate_object_key(key)
        return f"http://minio.test/frameforge-test/{key}?X-Amz-Expires={expires_in_seconds}"

    async def head_object(self, key: str) -> ObjectHead | None:
        validate_object_key(key)
        payload = self.objects.get(key)
        if payload is None:
            return None
        etag = hashlib.md5(payload).hexdigest()
        return ObjectHead(
            content_length=len(payload),
            content_type=self.content_types.get(key),
            etag=etag,
        )

    async def download_to_file_bounded(
        self,
        key: str,
        dest_path: Path,
        *,
        max_bytes: int,
    ) -> tuple[int, str]:
        validate_object_key(key)
        payload = self.objects.get(key)
        if payload is None:
            raise AppError("Uploaded object does not exist.", error_code="upload_object_missing")
        hasher = hashlib.sha256()
        total = 0
        chunk_size = 65_536

        def _write() -> None:
            nonlocal total
            with dest_path.open("wb") as dest:
                for idx in range(0, len(payload), chunk_size):
                    chunk = payload[idx : idx + chunk_size]
                    total += len(chunk)
                    if total > max_bytes:
                        raise AppError(
                            "Uploaded image exceeds the maximum allowed byte size.",
                            error_code="image_too_large",
                        )
                    hasher.update(chunk)
                    dest.write(chunk)

        await asyncio.to_thread(_write)
        return total, hasher.hexdigest()

    async def upload_from_file(
        self,
        key: str,
        source_path: Path,
        *,
        content_type: str,
        sha256_hex: str | None = None,
    ) -> None:
        validate_object_key(key)
        _ = sha256_hex
        self.objects[key] = await asyncio.to_thread(source_path.read_bytes)
        self.content_types[key] = content_type

    async def delete_object(self, key: str) -> None:
        validate_object_key(key)
        self.objects.pop(key, None)
        self.content_types.pop(key, None)

    def put_raw(
        self, key: str, data: bytes, content_type: str = "application/octet-stream"
    ) -> None:
        validate_object_key(key)
        self.objects[key] = data
        self.content_types[key] = content_type


class FakeArqRedis:
    """Minimal ARQ Redis pool fake supporting `_job_id` deduplication."""

    def __init__(self, *, fail_enqueue: bool = False) -> None:
        self.fail_enqueue = fail_enqueue
        self.seen_job_ids: set[str] = set()
        self.enqueued: list[tuple[str, tuple[Any, ...], dict[str, Any]]] = []

    async def ping(self) -> bool:
        return not self.fail_enqueue

    async def enqueue_job(
        self,
        function: str,
        *args: Any,
        _job_id: str | None = None,
        **kwargs: Any,
    ) -> dict[str, Any] | None:
        if self.fail_enqueue:
            raise ConnectionError("Redis unavailable")
        if _job_id is not None and _job_id in self.seen_job_ids:
            return None
        if _job_id is not None:
            self.seen_job_ids.add(_job_id)
        record = {"function": function, "args": args, "job_id": _job_id, "kwargs": kwargs}
        self.enqueued.append((function, args, kwargs))
        return record
