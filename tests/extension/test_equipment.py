"""Black-box tests for the equipment extension."""

import asyncio
import os
from uuid import uuid4

import httpx
import pytest
import pytest_asyncio

pytestmark = pytest.mark.asyncio


@pytest_asyncio.fixture
async def api():
    base_url = os.environ.get("BASE_URL", "http://localhost:8000/api/v1")
    async with httpx.AsyncClient(base_url=base_url, timeout=15) as client:
        yield client


@pytest_asyncio.fixture
async def headers(api):
    async def login(username):
        response = await api.post(
            "/auth/token", json={"username": username, "password": f"{username}-secret"}
        )
        assert response.status_code == 200, response.text
        return {"Authorization": f"Bearer {response.json()['access_token']}"}

    return {"admin": await login("admin"), "alice": await login("alice")}


@pytest_asyncio.fixture
async def make_room(api, headers):
    async def create(active=True):
        response = await api.post(
            "/resources",
            json={
                "name": f"Equipment-{uuid4().hex[:8]}",
                "capacity": 4,
                "is_active": active,
            },
            headers=headers["admin"],
        )
        assert response.status_code == 201, response.text
        return response.json()["id"]

    return create


async def attach(api, headers, room, kind="projector"):
    return await api.post(
        f"/resources/{room}/equipment", json={"kind": kind}, headers=headers
    )


async def test_attach_returns_equipment(api, headers, make_room):
    room = await make_room()
    result = await attach(api, headers["admin"], room)
    assert result.status_code == 201, result.text
    assert result.json() == {"resource_id": room, "kind": "projector"}


async def test_filter_includes_only_matching_rooms(api, headers, make_room):
    target, other = await make_room(), await make_room()
    assert (await attach(api, headers["admin"], target, "video_conference")).status_code == 201
    assert (await attach(api, headers["admin"], other, "whiteboard")).status_code == 201
    matches, offset = set(), 0
    while True:
        response = await api.get(
            "/equipment/video_conference/resources",
            params={"limit": 1, "offset": offset},
            headers=headers["alice"],
        )
        assert response.status_code == 200, response.text
        page = response.json()
        matches.update(room["id"] for room in page["data"])
        if not page["pagination"]["has_more"]:
            break
        offset += 1
        assert offset < page["pagination"]["total"]
    assert target in matches
    assert other not in matches


async def test_duplicate_equipment_conflicts_even_concurrently(api, headers, make_room):
    room = await make_room()
    results = await asyncio.gather(
        *(attach(api, headers["admin"], room) for _ in range(2))
    )
    assert sorted(result.status_code for result in results) == [201, 409]
    failure = next(result for result in results if result.status_code == 409)
    assert failure.json()["error"]["code"] == "EQUIPMENT_ALREADY_ASSIGNED"


async def test_inactive_room_conflicts(api, headers, make_room):
    room = await make_room(active=False)
    result = await attach(api, headers["admin"], room)
    assert result.status_code == 409, result.text
    assert result.json()["error"]["code"] == "RESOURCE_INACTIVE"


async def test_employee_cannot_attach_equipment(api, headers, make_room):
    room = await make_room()
    result = await attach(api, headers["alice"], room)
    assert result.status_code == 403, result.text


async def test_unknown_kind_is_rejected(api, headers, make_room):
    room = await make_room()
    result = await attach(api, headers["admin"], room, "unknown")
    assert result.status_code == 422, result.text


async def test_filter_requires_authentication(api):
    result = await api.get("/equipment/projector/resources")
    assert result.status_code == 401, result.text


async def test_missing_room_is_not_found(api, headers):
    result = await attach(api, headers["admin"], 9223372036854775807)
    assert result.status_code == 404, result.text


async def test_room_accepts_two_distinct_equipment_kinds(api, headers, make_room):
    room = await make_room()
    first = await attach(api, headers["admin"], room, "projector")
    second = await attach(api, headers["admin"], room, "whiteboard")
    assert [first.status_code, second.status_code] == [201, 201]


async def test_oversize_page_is_capped(api, headers):
    result = await api.get(
        "/equipment/projector/resources",
        params={"limit": 999, "offset": 999_999_999},
        headers=headers["alice"],
    )
    assert result.status_code == 200, result.text
    data = result.json()
    assert data["data"] == []
    assert data["pagination"]["limit"] == 100
    assert data["pagination"]["has_more"] is False


async def test_attachment_rejects_fields_not_in_contract(api, headers, make_room):
    room = await make_room()
    result = await api.post(
        f"/resources/{room}/equipment",
        json={"kind": "video_conference", "resource_id": room},
        headers=headers["admin"],
    )
    assert result.status_code == 422, result.text
