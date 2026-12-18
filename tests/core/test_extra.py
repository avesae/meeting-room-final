import asyncio
from datetime import date

import httpx
import pytest

from app.calendar import Calendar
from tests.acceptance.conftest import (  # fixtures used by pytest
    admin, alice, anon, bob, idem, resource, slot,
)


@pytest.mark.asyncio
async def test_two_different_users_cannot_win_same_slot(alice, bob, resource):
    request = slot(resource["id"])
    a, b = await asyncio.gather(alice.post("/bookings", json=request, headers=idem()),
                                bob.post("/bookings", json=request, headers=idem()))
    try:
        assert sorted([a.status_code, b.status_code]) == [201, 409]
        assert next(r for r in (a, b) if r.status_code == 409).json()["error"]["code"] == "SLOT_TAKEN"
    finally:
        if b.status_code == 201:
            await bob.post(f"/bookings/{b.json()['id']}/cancel")


@pytest.mark.asyncio
async def test_replay_preserves_original_response_after_confirmation(alice, resource):
    request, key = slot(resource["id"]), idem()
    first = await alice.post("/bookings", json=request, headers=key)
    assert first.status_code == 201
    booking_id = first.json()["id"]
    assert (await alice.post(f"/bookings/{booking_id}/confirm")).json()["status"] == "confirmed"
    again = await alice.post("/bookings", json=request, headers=key)
    assert again.status_code == 201 and again.json() == first.json()
    assert (await alice.get(f"/bookings/{booking_id}")).json()["status"] == "confirmed"


@pytest.mark.asyncio
async def test_official_calendar_result_cached_and_shared():
    calls = []

    async def upstream(request):
        calls.append(request.url.path)
        await asyncio.sleep(.01)
        return httpx.Response(200, text="1")

    calendar = Calendar("http://calendar.test", transport=httpx.MockTransport(upstream))
    try:
        day = date(2027, 1, 1)
        assert await asyncio.gather(*[calendar.is_workday(day) for _ in range(5)]) == [(False, False)] * 5
        assert await calendar.is_workday(day) == (False, False)
        assert calls == ["/20270101"]
    finally:
        await calendar.close()


@pytest.mark.asyncio
async def test_calendar_4xx_is_not_retried_and_fallback_is_stale():
    calls = []

    def upstream(request):
        calls.append(request.url.path)
        return httpx.Response(404)

    calendar = Calendar("http://calendar.test", transport=httpx.MockTransport(upstream))
    try:
        assert await calendar.is_workday(date(2027, 1, 4)) == (True, True)
        assert len(calls) == 1
    finally:
        await calendar.close()


@pytest.mark.asyncio
async def test_background_expires_pending_without_user_action(bob, resource):
    import asyncpg
    from app.config import settings

    result = await bob.post("/bookings", json=slot(resource["id"]), headers=idem())
    assert result.status_code == 201
    booking_id = result.json()["id"]
    try:
        # Age one test row rather than waiting 15 minutes. Only use the test DB.
        conn = await asyncpg.connect(settings.database_url.replace("postgresql+asyncpg://", "postgresql://"))
        try:
            await conn.execute("""
                UPDATE bookings SET created_at=now() - interval '16 minutes'
                WHERE id=$1
            """, booking_id)
        finally:
            await conn.close()
        for _ in range(35):
            state = (await bob.get(f"/bookings/{booking_id}")).json()["status"]
            if state == "cancelled":
                return
            await asyncio.sleep(.2)
        pytest.fail("Background job did not expire pending booking")
    finally:
        await bob.post(f"/bookings/{booking_id}/cancel")
