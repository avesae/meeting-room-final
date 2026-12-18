from typing import Annotated

from fastapi import Depends, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
import jwt

from app.db import Session
from app.errors import unauthorized
from app.repositories.sql import one

bearer = HTTPBearer(auto_error=False)


async def db():
    async with Session() as session:
        yield session


async def principal(request: Request, credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)]):
    if not credentials:
        raise unauthorized()
    try:
        claims = jwt.decode(credentials.credentials, request.app.state.jwt_secret, algorithms=["HS256"],
                            options={"require": ["sub", "exp"]})
        user_id = int(claims["sub"])
        if not 0 < user_id < 2**63:
            raise ValueError
    except (jwt.InvalidTokenError, ValueError, TypeError):
        raise unauthorized() from None
    async with Session() as session:
        user = await one(session, "SELECT id, username, role FROM users WHERE id=:id", id=user_id)
    if not user:
        raise unauthorized()
    return user
