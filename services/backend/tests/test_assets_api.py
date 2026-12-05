import hashlib
import io
import uuid

from httpx import AsyncClient
from PIL import Image
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.infrastructure.models import Asset, AuditEvent
from tests.fakes import InMemoryObjectStorage


def _make_png_bytes(width: int = 120, height: int = 80) -> bytes:
    buf = io.BytesIO()
    Image.new("RGBA", (width, height), (15, 82, 186, 255)).save(buf, format="PNG")
    return buf.getvalue()


def _make_exif_jpeg_bytes() -> bytes:
    img = Image.new("RGB", (90, 45), (14, 124, 71))
    exif = Image.Exif()
    exif[274] = 6  # Rotate 90 CW -> normalized becomes 45x90
    exif[305] = "PrivateEditorMetadata"
    buf = io.BytesIO()
    img.save(buf, format="JPEG", exif=exif.tobytes())
    return buf.getvalue()


async def _create_project(client: AsyncClient, name: str = "Upload Test Project") -> str:
    resp = await client.post("/api/v1/projects", json={"name": name})
    assert resp.status_code == 201
    return str(resp.json()["id"])


async def test_upload_intent_and_complete_normalizes_and_computes_sha256(
    auth_client_a: AsyncClient,
    fake_storage: InMemoryObjectStorage,
    db_session: AsyncSession,
) -> None:
    project_id = await _create_project(auth_client_a)
    jpeg_bytes = _make_exif_jpeg_bytes()

    intent_resp = await auth_client_a.post(
        "/api/v1/assets/upload-intents",
        json={
            "project_id": project_id,
            "filename": "../../nested/mobile-capture.jpg",
            "content_type": "image/jpeg",
            "byte_size": len(jpeg_bytes),
        },
    )
    assert intent_resp.status_code == 201
    intent = intent_resp.json()
    asset_id = intent["asset_id"]
    object_key = intent["object_key"]

    assert object_key == f"uploads/{project_id}/{asset_id}/original"
    assert ".." not in object_key
    assert intent["upload_method"] == "PUT"
    assert "X-Amz-Expires=" in intent["upload_url"]

    # Simulate direct client PUT into object storage
    fake_storage.put_raw(object_key, jpeg_bytes, content_type="image/jpeg")

    complete_resp = await auth_client_a.post(f"/api/v1/assets/{asset_id}/complete")
    assert complete_resp.status_code == 200
    asset = complete_resp.json()

    assert asset["id"] == asset_id
    assert asset["processing_status"] == "ready"
    assert asset["mime_type"] == "image/jpeg"
    assert asset["normalized_mime_type"] == "image/png"
    assert asset["width"] == 45
    assert asset["height"] == 90
    assert asset["exif_stripped"] is True
    assert asset["orientation_normalized"] is True
    assert asset["normalized_object_key"].startswith(f"normalized/{project_id}/{asset_id}/")
    assert asset["preview_url"] is not None

    norm_bytes = fake_storage.objects[asset["normalized_object_key"]]
    assert asset["checksum_sha256"] == hashlib.sha256(norm_bytes).hexdigest()

    # Completion is idempotent on an already-ready asset
    repeat_resp = await auth_client_a.post(f"/api/v1/assets/{asset_id}/complete")
    assert repeat_resp.status_code == 200
    assert repeat_resp.json()["checksum_sha256"] == asset["checksum_sha256"]

    # Audit events recorded
    events = (
        (
            await db_session.execute(
                select(AuditEvent).where(AuditEvent.resource_id == uuid.UUID(asset_id))
            )
        )
        .scalars()
        .all()
    )
    assert {ev.action for ev in events} >= {"asset.upload_intent_created", "asset.completed"}


async def test_oversized_upload_rejected_on_intent_and_stream(
    auth_client_a: AsyncClient,
    fake_storage: InMemoryObjectStorage,
    test_settings,
) -> None:
    project_id = await _create_project(auth_client_a)

    # 1. Oversized byte_size on upload-intent is rejected cleanly
    too_big_intent = await auth_client_a.post(
        "/api/v1/assets/upload-intents",
        json={
            "project_id": project_id,
            "filename": "huge.png",
            "content_type": "image/png",
            "byte_size": test_settings.upload_max_bytes + 1,
        },
    )
    assert too_big_intent.status_code in (413, 422)

    # 2. Small declared intent followed by oversized object upload is rejected on complete
    small_intent = await auth_client_a.post(
        "/api/v1/assets/upload-intents",
        json={
            "project_id": project_id,
            "filename": "deceptive-size.png",
            "content_type": "image/png",
            "byte_size": 1024,
        },
    )
    assert small_intent.status_code == 201
    asset_id = small_intent.json()["asset_id"]
    object_key = small_intent.json()["object_key"]

    fake_storage.put_raw(
        object_key,
        b"0" * (test_settings.upload_max_bytes + 512),
        content_type="image/png",
    )

    complete_resp = await auth_client_a.post(f"/api/v1/assets/{asset_id}/complete")
    assert complete_resp.status_code in (413, 422)
    assert complete_resp.json()["error"] == "image_too_large"
    assert object_key not in fake_storage.objects


async def test_deceptive_svg_and_malformed_uploads_are_rejected(
    auth_client_a: AsyncClient,
    fake_storage: InMemoryObjectStorage,
    db_session: AsyncSession,
) -> None:
    project_id = await _create_project(auth_client_a)

    # Claim image/png, upload SVG markup
    svg_intent = await auth_client_a.post(
        "/api/v1/assets/upload-intents",
        json={
            "project_id": project_id,
            "filename": "not-really-png.png",
            "content_type": "image/png",
            "byte_size": 128,
        },
    )
    assert svg_intent.status_code == 201
    svg_asset_id = svg_intent.json()["asset_id"]
    svg_key = svg_intent.json()["object_key"]
    fake_storage.put_raw(
        svg_key,
        b'<svg xmlns="http://www.w3.org/2000/svg"><script>alert(1)</script></svg>',
        content_type="image/png",
    )

    svg_complete = await auth_client_a.post(f"/api/v1/assets/{svg_asset_id}/complete")
    assert svg_complete.status_code == 422
    assert svg_complete.json()["error"] == "unsupported_image_format"
    assert svg_key not in fake_storage.objects

    db_asset = await db_session.get(Asset, uuid.UUID(svg_asset_id))
    assert db_asset is not None
    assert db_asset.processing_status == "rejected"

    # Claim image/jpeg, upload corrupt bytes
    corrupt_intent = await auth_client_a.post(
        "/api/v1/assets/upload-intents",
        json={
            "project_id": project_id,
            "filename": "broken.jpg",
            "content_type": "image/jpeg",
            "byte_size": 64,
        },
    )
    assert corrupt_intent.status_code == 201
    corrupt_asset_id = corrupt_intent.json()["asset_id"]
    corrupt_key = corrupt_intent.json()["object_key"]
    fake_storage.put_raw(corrupt_key, b"\xff\xd8\xff\xe0corrupt-data", content_type="image/jpeg")

    corrupt_complete = await auth_client_a.post(f"/api/v1/assets/{corrupt_asset_id}/complete")
    assert corrupt_complete.status_code == 422
    assert corrupt_complete.json()["error"] == "malformed_image"


async def test_cross_user_asset_access_and_unauthenticated_are_blocked(
    client: AsyncClient,
    auth_client_a: AsyncClient,
    auth_client_b: AsyncClient,
    fake_storage: InMemoryObjectStorage,
) -> None:
    project_id = await _create_project(auth_client_a)
    png_bytes = _make_png_bytes()

    unauth = await client.post(
        "/api/v1/assets/upload-intents",
        json={
            "project_id": project_id,
            "filename": "shot.png",
            "content_type": "image/png",
            "byte_size": len(png_bytes),
        },
    )
    assert unauth.status_code == 401

    intent_a = await auth_client_a.post(
        "/api/v1/assets/upload-intents",
        json={
            "project_id": project_id,
            "filename": "shot.png",
            "content_type": "image/png",
            "byte_size": len(png_bytes),
        },
    )
    assert intent_a.status_code == 201
    asset_id = intent_a.json()["asset_id"]
    fake_storage.put_raw(intent_a.json()["object_key"], png_bytes, content_type="image/png")

    # User B cannot create an intent under User A's project
    intent_b = await auth_client_b.post(
        "/api/v1/assets/upload-intents",
        json={
            "project_id": project_id,
            "filename": "hijack.png",
            "content_type": "image/png",
            "byte_size": len(png_bytes),
        },
    )
    assert intent_b.status_code == 404

    # User B cannot complete, get, or list User A's assets
    assert (await auth_client_b.post(f"/api/v1/assets/{asset_id}/complete")).status_code == 404
    assert (await auth_client_b.get(f"/api/v1/assets/{asset_id}")).status_code == 404
    assert (await auth_client_b.get(f"/api/v1/projects/{project_id}/assets")).status_code == 404
