import io

import pytest
from httpx import AsyncClient
from PIL import Image

from tests.fakes import InMemoryObjectStorage


def _png_bytes() -> bytes:
    img = Image.new("RGB", (240, 160), color=(40, 60, 90))
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


@pytest.mark.asyncio
async def test_workflow_api_lifecycle_approval_and_isolation(
    client: AsyncClient,
    auth_client_a: AsyncClient,
    auth_client_b: AsyncClient,
    fake_storage: InMemoryObjectStorage,
) -> None:
    project_id = (await auth_client_a.post("/api/v1/projects", json={"name": "WF API"})).json()[
        "id"
    ]
    raw = _png_bytes()
    intent = (
        await auth_client_a.post(
            "/api/v1/assets/upload-intents",
            json={
                "project_id": project_id,
                "filename": "wf.png",
                "content_type": "image/png",
                "byte_size": len(raw),
            },
        )
    ).json()
    fake_storage.objects[intent["object_key"]] = raw
    fake_storage.content_types[intent["object_key"]] = "image/png"
    assert (
        await auth_client_a.post(f"/api/v1/assets/{intent['asset_id']}/complete")
    ).status_code == 200

    # Start workflow via HTTP (pauses for user approval before consequential build)
    start_resp = await auth_client_a.post(
        f"/api/v1/projects/{project_id}/workflows",
        json={"asset_id": intent["asset_id"], "require_approval": True},
    )
    assert start_resp.status_code == 201
    wf_data = start_resp.json()
    wf_id = wf_data["id"]
    assert wf_data["status"] == "awaiting_approval"
    assert wf_data["current_stage"] == "request_build"

    # Cross-user & unauth blocked
    assert (await client.get(f"/api/v1/workflows/{wf_id}")).status_code == 401
    assert (await auth_client_b.get(f"/api/v1/workflows/{wf_id}")).status_code == 404
    assert (
        await auth_client_b.post(
            f"/api/v1/workflows/{wf_id}/approve",
            json={"approved": True},
        )
    ).status_code == 404
    assert (await auth_client_a.get("/api/v1/workflows/not-a-uuid")).status_code == 422

    # Approve and complete
    approve_resp = await auth_client_a.post(
        f"/api/v1/workflows/{wf_id}/approve",
        json={"approved": True, "reason": "Proceed with build"},
    )
    assert approve_resp.status_code == 200
    completed = approve_resp.json()
    assert completed["status"] == "completed"
    assert completed["progress"] == 100
    assert completed["build_id"] is not None

    list_resp = await auth_client_a.get(f"/api/v1/projects/{project_id}/workflows")
    assert list_resp.status_code == 200
    assert list_resp.json()["total"] == 1
