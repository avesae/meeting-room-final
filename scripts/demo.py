"""Repeatable local demo. Uses only course demo accounts and local HTTP."""
from datetime import datetime, time, timedelta, timezone
import os
from uuid import uuid4

import httpx

API = os.environ.get("BASE_URL", "http://127.0.0.1:8000/api/v1")
MSK = timezone(timedelta(hours=3))


def step(title, result, expected):
    data = result.json()
    if result.status_code != expected:
        raise RuntimeError(f"{title}: ожидался {expected}, получен {result.status_code}: {data}")
    marker = (data.get("error", {}).get("code") or data.get("status")
              or (f"id={data['id']}" if "id" in data else ""))
    print(f"{title}: {result.status_code} {marker}".rstrip())
    return data


def main():
    with httpx.Client(base_url=API, timeout=10, trust_env=False) as api:
        step("Сервис жив", api.get("/health"), 200)

        def login(name):
            r = api.post("/auth/token", json={"username": name, "password": name + "-secret"})
            r.raise_for_status()
            return {"Authorization": "Bearer " + r.json()["access_token"]}

        admin, alice, bob = map(login, ("admin", "alice", "bob"))
        room = step("Администратор создал переговорку",
                    api.post("/resources", headers=admin, json={
                        "name": f"Демо {uuid4().hex[:6]}", "capacity": 6}), 201)["id"]
        attach = f"/resources/{room}/equipment"
        equip = {"kind": "projector"}
        step("Добавили проектор", api.post(attach, headers=admin, json=equip), 201)
        step("Повтор проектора", api.post(attach, headers=admin, json=equip), 409)
        results = step("Сотрудник нашёл комнату с проектором",
                       api.get("/equipment/projector/resources", headers=alice, params={"limit": 100}), 200)
        # Repeated demos leave old rooms. Walk pages until this room is seen.
        while not any(r["id"] == room for r in results["data"]):
            page = results["pagination"]
            if not page["has_more"]:
                raise RuntimeError("Новая комната не попала в фильтр")
            results = api.get("/equipment/projector/resources", headers=alice,
                              params={"limit": 100, "offset": page["offset"] + page["limit"]}).json()

        day = datetime.now(MSK).date() + timedelta(days=2)
        while day.weekday() >= 5:
            day += timedelta(days=1)
        start = datetime.combine(day, time(10), tzinfo=MSK)
        payload = {"resource_id": room, "starts_at": start.isoformat(),
                   "ends_at": (start + timedelta(hours=1)).isoformat()}
        same = {**alice, "Idempotency-Key": str(uuid4())}
        booking = step(f"Алиса забронировала {day:%d.%m} 10:00–11:00",
                       api.post("/bookings", headers=same, json=payload), 201)
        booking_id = booking["id"]
        try:
            replay = step("Тот же ключ — тот же ответ", api.post("/bookings", headers=same, json=payload), 201)
            assert booking == replay
            print(f"  ID брони в обоих ответах: {booking_id}")
            step("Боб занял бы тот же слот",
                 api.post("/bookings", headers={**bob, "Idempotency-Key": str(uuid4())}, json=payload), 409)
            step("Боб не может отменить чужую бронь",
                 api.post(f"/bookings/{booking_id}/cancel", headers=bob), 403)
            step("Алиса подтвердила бронь", api.post(f"/bookings/{booking_id}/confirm", headers=alice), 200)
        finally:
            step("Алиса освободила слот", api.post(f"/bookings/{booking_id}/cancel", headers=alice), 200)


if __name__ == "__main__":
    main()
