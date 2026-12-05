from uuid import uuid4

import pytest
from httpx import ASGITransport, AsyncClient

from app.builds.preview import (
    PreviewConfigError,
    build_preview_csp,
    create_signed_preview_url,
    verify_preview_signature,
)
from app.core.config import Settings
from app.preview.host import create_preview_app
from tests.fakes import InMemoryObjectStorage


def test_preview_config_blocks_same_origin_as_app() -> None:
    same_origin_settings = Settings(
        environment="test",
        preview_origin="http://127.0.0.1:3000",
        app_origins=["http://127.0.0.1:3000"],
        preview_signing_secret="test-preview-signing-secret-32-chars!!",
    )
    with pytest.raises(PreviewConfigError):
        create_signed_preview_url(
            settings=same_origin_settings,
            project_id=uuid4(),
            generation_id=uuid4(),
            build_id=uuid4(),
        )


def test_preview_csp_blocks_outbound_network_and_frames() -> None:
    csp = build_preview_csp(["http://localhost:3000"])
    assert "default-src 'none'" in csp
    assert "connect-src 'none'" in csp
    assert "script-src 'self'" in csp
    assert "style-src 'self'" in csp
    assert "img-src 'self'" in csp
    assert "object-src 'none'" in csp
    assert "base-uri 'none'" in csp
    assert "form-action 'none'" in csp
    assert "frame-ancestors http://localhost:3000" in csp


@pytest.mark.asyncio
async def test_preview_host_serves_dist_and_blocks_tampered_or_private_paths() -> None:
    settings = Settings(
        environment="test",
        preview_origin="http://127.0.0.1:4100",
        app_origins=["http://localhost:3000"],
        preview_signing_secret="test-preview-signing-secret-32-chars!!",
    )
    storage = InMemoryObjectStorage()
    project_id = uuid4()
    generation_id = uuid4()
    build_id = uuid4()
    dist_prefix = f"artifacts/{project_id}/{generation_id}/{build_id}/dist"

    storage.objects[f"{dist_prefix}/index.html"] = (
        b'<!doctype html><html><script type="module" src="./assets/app.js"></script></html>'
    )
    storage.objects[f"{dist_prefix}/assets/app.js"] = b"console.log('isolated');"
    storage.objects[f"artifacts/{project_id}/{generation_id}/{build_id}/build.log"] = (
        b"internal runner log"
    )
    storage.objects[f"uploads/{project_id}/secret.png"] = b"private upload"

    signed = create_signed_preview_url(
        settings=settings,
        project_id=project_id,
        generation_id=generation_id,
        build_id=build_id,
    )
    assert signed.preview_url.startswith("http://127.0.0.1:4100/p/")
    assert verify_preview_signature(
        settings=settings,
        project_id=project_id,
        generation_id=generation_id,
        build_id=build_id,
        expires=signed.expires_epoch,
        signature=signed.signature,
    )

    preview_app = create_preview_app(settings=settings, object_storage=storage)
    async with AsyncClient(
        transport=ASGITransport(app=preview_app),
        base_url="http://127.0.0.1:4100",
    ) as client:
        path = signed.preview_url.removeprefix("http://127.0.0.1:4100")
        resp = await client.get(path)
        assert resp.status_code == 200
        assert "./assets/app.js" in resp.text
        assert resp.headers["x-content-type-options"] == "nosniff"
        assert resp.headers["referrer-policy"] == "no-referrer"
        assert resp.headers["cache-control"] == "no-store"
        assert "connect-src 'none'" in resp.headers["content-security-policy"]
        assert "set-cookie" not in {k.lower() for k in resp.headers}

        # Relative JS asset under the same signed prefix works
        asset_path = path.replace("/index.html", "/assets/app.js")
        asset_resp = await client.get(asset_path)
        assert asset_resp.status_code == 200
        assert "isolated" in asset_resp.text
        assert "javascript" in asset_resp.headers["content-type"]

        # Tampered signature rejected
        tampered = path.replace(signed.signature, "0" * len(signed.signature))
        assert (await client.get(tampered)).status_code == 403

        # Expired token rejected
        expired_path = path.replace(f"/{signed.expires_epoch}/", "/1/")
        assert (await client.get(expired_path)).status_code == 403

        # Traversal, encoded dot-segments, or internal log path cannot escape dist/
        assert (await client.get(path.replace("/index.html", "/build.log"))).status_code == 404
        assert (await client.get(path.replace("/index.html", "/../build.log"))).status_code in {
            403,
            404,
        }
        assert (await client.get(path.replace("/index.html", "/%2e%2e/build.log"))).status_code in {
            403,
            404,
        }
        assert (await client.get(path.replace("/index.html", "/.env"))).status_code in {403, 404}
