import uuid

from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.infrastructure.models import AuditEvent


async def test_me_endpoint_returns_provisioned_user(auth_client_a: AsyncClient) -> None:
    response = await auth_client_a.get("/api/v1/me")
    assert response.status_code == 200
    body = response.json()
    assert body["auth_user_id"] == "better-auth-user-a"
    assert body["email"] == "usera@example.com"


async def test_unauthenticated_requests_are_rejected(client: AsyncClient) -> None:
    response = await client.get("/api/v1/projects")
    assert response.status_code == 401
    body = response.json()
    assert body["error"] == "authentication_required"
    assert body["request_id"]


async def test_spoofed_user_header_without_jwt_is_rejected(client: AsyncClient) -> None:
    response = await client.get(
        "/api/v1/projects",
        headers={"X-User-Id": str(uuid.uuid4())},
    )
    assert response.status_code == 401


async def test_malformed_project_id_returns_consistent_422(
    auth_client_a: AsyncClient,
) -> None:
    response = await auth_client_a.get("/api/v1/projects/not-a-uuid")
    assert response.status_code == 422
    body = response.json()
    assert body["error"] == "validation_error"
    assert body["request_id"]


async def test_project_crud_and_cross_user_isolation(
    auth_client_a: AsyncClient,
    auth_client_b: AsyncClient,
    db_session: AsyncSession,
) -> None:
    # User A creates a project
    create_resp = await auth_client_a.post(
        "/api/v1/projects",
        json={"name": "User A App", "description": "Initial"},
    )
    assert create_resp.status_code == 201
    created = create_resp.json()
    project_id = created["id"]
    assert created["name"] == "User A App"
    assert created["status"] == "draft"

    # User A sees it in list and detail
    list_a = await auth_client_a.get("/api/v1/projects")
    assert list_a.status_code == 200
    assert [item["id"] for item in list_a.json()["items"]] == [project_id]

    detail_a = await auth_client_a.get(f"/api/v1/projects/{project_id}")
    assert detail_a.status_code == 200
    assert detail_a.json()["id"] == project_id

    # User B cannot see, read, update, or delete User A's project
    list_b = await auth_client_b.get("/api/v1/projects")
    assert list_b.status_code == 200
    assert list_b.json()["items"] == []

    get_b = await auth_client_b.get(f"/api/v1/projects/{project_id}")
    assert get_b.status_code == 404
    assert get_b.json()["error"] == "not_found"

    patch_b = await auth_client_b.patch(
        f"/api/v1/projects/{project_id}",
        json={"name": "Hijacked"},
    )
    assert patch_b.status_code == 404

    delete_b = await auth_client_b.delete(f"/api/v1/projects/{project_id}")
    assert delete_b.status_code == 404

    # User A can update and delete their own project
    patch_a = await auth_client_a.patch(
        f"/api/v1/projects/{project_id}",
        json={"name": "User A App v2", "status": "active"},
    )
    assert patch_a.status_code == 200
    assert patch_a.json()["name"] == "User A App v2"
    assert patch_a.json()["status"] == "active"

    delete_a = await auth_client_a.delete(f"/api/v1/projects/{project_id}")
    assert delete_a.status_code == 204

    after_delete = await auth_client_a.get(f"/api/v1/projects/{project_id}")
    assert after_delete.status_code == 404

    audit_actions = list(
        (await db_session.execute(select(AuditEvent.action).order_by(AuditEvent.created_at)))
        .scalars()
        .all()
    )
    assert audit_actions == ["project.created", "project.updated", "project.deleted"]
