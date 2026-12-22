from fastapi import status
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from dance_crm.models import Group


async def test_group_list(client: AsyncClient) -> None:
    response = await client.get("/api/v1/groups")

    assert response.status_code == 200


async def test_group_list_ordering(client: AsyncClient) -> None:
    await client.post(
        "/api/v1/groups", json={"name": "WCS1", "default_duration_hours": 1}
    )
    await client.post(
        "/api/v1/groups", json={"name": "Hustle2", "default_duration_hours": 1}
    )

    response = await client.get("/api/v1/groups")

    assert response.status_code == status.HTTP_200_OK
    names = [group["name"] for group in response.json()]
    assert names == ["Hustle2", "WCS1"]


async def test_failed_group_search(client: AsyncClient) -> None:
    response = await client.get(f"/api/v1/groups/{33}")

    assert response.status_code == 404
    body = response.json()
    assert body["error"]["code"] == "NOT_FOUND"


async def test_group_search(client: AsyncClient, db_session: AsyncSession) -> None:
    group = Group(name="Zumba", default_duration_hours=1)
    db_session.add(group)
    await db_session.commit()
    await db_session.refresh(group)

    response = await client.get(f"/api/v1/groups/{group.id}")

    assert response.status_code == status.HTTP_200_OK
    assert response.json()["name"] == "Zumba"


async def test_success_creation_group(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    params = {"name": "Hustle friday", "default_duration_hours": 2}
    response = await client.post("/api/v1/groups", json=params)

    assert response.status_code == status.HTTP_201_CREATED
    assert response.json()["name"] == params["name"]


async def test_update_group_name_only(client: AsyncClient) -> None:
    created = await client.post(
        "/api/v1/groups", json={"name": "WCS1", "default_duration_hours": 2}
    )
    group_id = created.json()["id"]

    response = await client.patch(f"/api/v1/groups/{group_id}", json={"name": "WCS2"})

    assert response.status_code == status.HTTP_200_OK
    body = response.json()
    assert body["id"] == group_id
    assert body["name"] == "WCS2"
    assert body["default_duration_hours"] == 2
    assert body["created_at"] != body["updated_at"]


async def test_update_group_duration_only(client: AsyncClient) -> None:
    created = await client.post(
        "/api/v1/groups", json={"name": "WCS1", "default_duration_hours": 1}
    )
    group_id = created.json()["id"]

    response = await client.patch(
        f"/api/v1/groups/{group_id}", json={"default_duration_hours": 2}
    )

    assert response.status_code == status.HTTP_200_OK
    body = response.json()
    assert body["name"] == "WCS1"
    assert body["default_duration_hours"] == 2


async def test_update_group_visible_after_new_get(client: AsyncClient) -> None:
    created = await client.post(
        "/api/v1/groups", json={"name": "WCS1", "default_duration_hours": 1}
    )
    group_id = created.json()["id"]

    await client.patch(f"/api/v1/groups/{group_id}", json={"name": "Renamed"})

    response = await client.get(f"/api/v1/groups/{group_id}")
    assert response.status_code == status.HTTP_200_OK
    assert response.json()["name"] == "Renamed"


async def test_update_group_empty_payload(client: AsyncClient) -> None:
    created = await client.post(
        "/api/v1/groups", json={"name": "WCS1", "default_duration_hours": 1}
    )
    group_id = created.json()["id"]

    response = await client.patch(f"/api/v1/groups/{group_id}", json={})

    assert response.status_code == status.HTTP_400_BAD_REQUEST
    assert response.json()["error"]["code"] == "BAD_REQUEST"


async def test_update_group_invalid_duration(client: AsyncClient) -> None:
    created = await client.post(
        "/api/v1/groups", json={"name": "WCS1", "default_duration_hours": 1}
    )
    group_id = created.json()["id"]

    response = await client.patch(
        f"/api/v1/groups/{group_id}", json={"default_duration_hours": 3}
    )

    assert response.status_code == status.HTTP_400_BAD_REQUEST
    assert response.json()["error"]["code"] == "VALIDATION_ERROR"


async def test_update_group_not_found(client: AsyncClient) -> None:
    response = await client.patch("/api/v1/groups/999", json={"name": "Ghost"})

    assert response.status_code == status.HTTP_404_NOT_FOUND
    assert response.json()["error"]["code"] == "NOT_FOUND"
