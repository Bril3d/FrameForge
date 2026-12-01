import httpx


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
