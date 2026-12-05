import asyncio
import hashlib
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

import boto3
import httpx
from botocore.config import Config
from botocore.exceptions import ClientError

from app.core.config import Settings
from app.core.errors import AppError, PayloadTooLargeError
from app.domain.assets import validate_object_key


@dataclass(frozen=True, slots=True)
class ObjectHead:
    """Minimal S3 object metadata retrieved without fetching body bytes."""

    content_length: int
    content_type: str | None
    etag: str | None


class ObjectStoragePort(Protocol):
    """Storage abstraction shared by local MinIO and production Cloudflare R2."""

    async def ensure_bucket(self) -> None: ...

    async def create_presigned_put_url(
        self,
        *,
        key: str,
        content_type: str,
        expires_in_seconds: int,
    ) -> str: ...

    async def create_presigned_get_url(
        self,
        *,
        key: str,
        expires_in_seconds: int,
    ) -> str: ...

    async def head_object(self, key: str) -> ObjectHead | None: ...

    async def download_to_file_bounded(
        self,
        key: str,
        dest_path: Path,
        *,
        max_bytes: int,
    ) -> tuple[int, str]: ...

    async def upload_from_file(
        self,
        key: str,
        source_path: Path,
        *,
        content_type: str,
        sha256_hex: str | None = None,
    ) -> None: ...

    async def delete_object(self, key: str) -> None: ...


class S3ObjectStorage:
    """S3-compatible object storage adapter for MinIO locally and Cloudflare R2."""

    def __init__(self, settings: Settings) -> None:
        self._bucket = settings.s3_bucket_name
        self._cors_origins = settings.cors_origins
        boto_cfg = Config(
            signature_version="s3v4",
            s3={"addressing_style": settings.s3_addressing_style},
            request_checksum_calculation="when_required",
            response_checksum_validation="when_required",
        )
        self._client: Any = boto3.client(
            "s3",
            endpoint_url=settings.s3_endpoint_url,
            aws_access_key_id=settings.s3_access_key_id,
            aws_secret_access_key=settings.s3_secret_access_key,
            region_name=settings.s3_region,
            config=boto_cfg,
        )
        presign_endpoint = settings.s3_presign_endpoint_url or settings.s3_endpoint_url
        if presign_endpoint == settings.s3_endpoint_url:
            self._presign_client = self._client
        else:
            self._presign_client = boto3.client(
                "s3",
                endpoint_url=presign_endpoint,
                aws_access_key_id=settings.s3_access_key_id,
                aws_secret_access_key=settings.s3_secret_access_key,
                region_name=settings.s3_region,
                config=boto_cfg,
            )

    def _ensure_bucket_sync(self) -> None:
        try:
            self._client.head_bucket(Bucket=self._bucket)
        except ClientError as exc:
            error_code = str(exc.response.get("Error", {}).get("Code", ""))
            if error_code in {"404", "NoSuchBucket", "NotFound"}:
                self._client.create_bucket(Bucket=self._bucket)
            else:
                raise
        if self._cors_origins:
            try:
                self._client.put_bucket_cors(
                    Bucket=self._bucket,
                    CORSConfiguration={
                        "CORSRules": [
                            {
                                "AllowedHeaders": ["Content-Type", "Content-Length"],
                                "AllowedMethods": ["GET", "PUT", "HEAD"],
                                "AllowedOrigins": self._cors_origins,
                                "ExposeHeaders": ["ETag"],
                                "MaxAgeSeconds": 3600,
                            }
                        ]
                    },
                )
            except ClientError as exc:
                code = str(exc.response.get("Error", {}).get("Code", ""))
                if code != "NotImplemented":
                    raise

    async def ensure_bucket(self) -> None:
        """Create bucket if missing and apply browser-upload CORS policy."""
        await asyncio.to_thread(self._ensure_bucket_sync)

    async def create_presigned_put_url(
        self,
        *,
        key: str,
        content_type: str,
        expires_in_seconds: int,
    ) -> str:
        """Issue a short-lived SigV4 presigned PUT URL constrained by Content-Type."""
        safe_key = validate_object_key(key)
        return await asyncio.to_thread(
            self._presign_client.generate_presigned_url,
            ClientMethod="put_object",
            Params={
                "Bucket": self._bucket,
                "Key": safe_key,
                "ContentType": content_type,
            },
            ExpiresIn=expires_in_seconds,
            HttpMethod="PUT",
        )

    async def create_presigned_get_url(
        self,
        *,
        key: str,
        expires_in_seconds: int,
    ) -> str:
        """Issue a short-lived SigV4 presigned GET URL for normalized asset previews."""
        safe_key = validate_object_key(key)
        return await asyncio.to_thread(
            self._presign_client.generate_presigned_url,
            ClientMethod="get_object",
            Params={"Bucket": self._bucket, "Key": safe_key},
            ExpiresIn=expires_in_seconds,
            HttpMethod="GET",
        )

    def _head_object_sync(self, key: str) -> ObjectHead | None:
        try:
            res = self._client.head_object(Bucket=self._bucket, Key=key)
        except ClientError as exc:
            error_code = str(exc.response.get("Error", {}).get("Code", ""))
            if error_code in {"404", "NoSuchKey", "NotFound"}:
                return None
            raise
        etag = res.get("ETag")
        if isinstance(etag, str):
            etag = etag.strip('"')
        return ObjectHead(
            content_length=int(res.get("ContentLength", 0)),
            content_type=res.get("ContentType"),
            etag=etag,
        )

    async def head_object(self, key: str) -> ObjectHead | None:
        """Inspect object size and metadata without downloading object content."""
        safe_key = validate_object_key(key)
        return await asyncio.to_thread(self._head_object_sync, safe_key)

    def _download_to_file_bounded_sync(
        self,
        key: str,
        dest_path: Path,
        *,
        max_bytes: int,
    ) -> tuple[int, str]:
        try:
            response = self._client.get_object(Bucket=self._bucket, Key=key)
        except ClientError as exc:
            error_code = str(exc.response.get("Error", {}).get("Code", ""))
            if error_code in {"404", "NoSuchKey", "NotFound"}:
                raise AppError(
                    "Uploaded object does not exist.",
                    error_code="upload_object_missing",
                ) from exc
            raise

        body = response["Body"]
        hasher = hashlib.sha256()
        total = 0
        try:
            with dest_path.open("wb") as dest:
                for chunk in body.iter_chunks(chunk_size=65_536):
                    if not chunk:
                        continue
                    total += len(chunk)
                    if total > max_bytes:
                        raise PayloadTooLargeError(
                            "Uploaded image exceeds the maximum allowed byte size."
                        )
                    hasher.update(chunk)
                    dest.write(chunk)
                dest.flush()
        finally:
            body.close()

        return total, hasher.hexdigest()

    async def download_to_file_bounded(
        self,
        key: str,
        dest_path: Path,
        *,
        max_bytes: int,
    ) -> tuple[int, str]:
        """Stream an object in chunks to disk while computing SHA-256 and enforcing max bytes."""
        safe_key = validate_object_key(key)
        return await asyncio.to_thread(
            self._download_to_file_bounded_sync,
            safe_key,
            dest_path,
            max_bytes=max_bytes,
        )

    def _upload_from_file_sync(
        self,
        key: str,
        source_path: Path,
        *,
        content_type: str,
        sha256_hex: str | None,
    ) -> None:
        extra_args: dict[str, Any] = {"ContentType": content_type}
        if sha256_hex:
            extra_args["Metadata"] = {"sha256": sha256_hex}
        self._client.upload_file(
            Filename=str(source_path),
            Bucket=self._bucket,
            Key=key,
            ExtraArgs=extra_args,
        )

    async def upload_from_file(
        self,
        key: str,
        source_path: Path,
        *,
        content_type: str,
        sha256_hex: str | None = None,
    ) -> None:
        """Stream a local file directly to S3/MinIO without buffering all bytes in Python RAM."""
        safe_key = validate_object_key(key)
        await asyncio.to_thread(
            self._upload_from_file_sync,
            safe_key,
            source_path,
            content_type=content_type,
            sha256_hex=sha256_hex,
        )

    async def delete_object(self, key: str) -> None:
        """Delete an object by validated key."""
        safe_key = validate_object_key(key)
        await asyncio.to_thread(self._client.delete_object, Bucket=self._bucket, Key=safe_key)


async def check_minio_health(
    endpoint_url: str, timeout_seconds: float = 2.0
) -> tuple[bool, str | None]:
    """Verify S3/MinIO object storage liveness via HTTP health endpoint."""
    url = f"{endpoint_url.rstrip('/')}/minio/health/live"
    try:
        async with httpx.AsyncClient(timeout=timeout_seconds) as client:
            response = await client.get(url)
            if response.status_code == 200:
                return True, None
            return False, f"http_{response.status_code}"
    except Exception as exc:
        return False, type(exc).__name__
