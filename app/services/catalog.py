from datetime import datetime, timedelta, timezone

import jwt
from starlette.concurrency import run_in_threadpool

from app.errors import forbidden, missing, unauthorized
from app.repositories.sql import RESOURCE, one, page
from app.security import password_hash, password_ok

DUMMY = password_hash("unused")


async def token(session, username, password, jwt_secret):
    row = await one(session, "SELECT id, password_hash FROM users WHERE username=:u", u=username)
    ok = await run_in_threadpool(password_ok, password, row["password_hash"] if row else DUMMY)
    if not ok or not row:
        raise unauthorized()
    value = jwt.encode({"sub": str(row["id"]), "exp": datetime.now(timezone.utc) + timedelta(hours=8)},
                       jwt_secret, algorithm="HS256")
    return {"access_token": value, "token_type": "bearer"}


async def create_resource(session, user, payload):
    if user["role"] != "admin":
        raise forbidden()
    async with session.begin():
        return await one(session, f"""
            INSERT INTO resources(name,capacity,is_active) VALUES(:name,:capacity,:is_active)
            RETURNING {RESOURCE}
        """, **payload.model_dump())


async def get_resource(session, resource_id):
    row = await one(session, f"SELECT {RESOURCE} FROM resources WHERE id=:id", id=resource_id)
    if row is None:
        raise missing()
    return row


async def list_resources(session, active, limit, offset):
    clauses, params = ([], {}) if active is None else (["is_active=:active"], {"active": active})
    return await page(session, "resources", RESOURCE, clauses, "id ASC", params, limit, offset)
