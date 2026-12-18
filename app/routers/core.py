from datetime import date as Date
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Path, Query, Request, Response
from pydantic import AwareDatetime
from sqlalchemy.ext.asyncio import AsyncSession

from app.dependencies import db, principal
from app.schemas import BookingInput, BookingOutput, BookingStatus, ResourceInput, ResourceOutput, TokenRequest
from app.services import booking, catalog

router = APIRouter()
Db = Annotated[AsyncSession, Depends(db)]
User = Annotated[dict, Depends(principal)]
Id = Annotated[int, Path(gt=0, le=2**63 - 1)]
Limit = Annotated[int, Query(ge=1)]
Offset = Annotated[int, Query(ge=0, le=2**63 - 1)]


@router.get("/health")
async def health():
    return {"status": "ok"}


@router.post("/auth/token")
async def token(payload: TokenRequest, request: Request, session: Db):
    return await catalog.token(session, payload.username, payload.password, request.app.state.jwt_secret)


@router.post("/resources", status_code=201, response_model=ResourceOutput)
async def create_resource(payload: ResourceInput, response: Response, user: User, session: Db):
    resource = await catalog.create_resource(session, user, payload)
    response.headers["Location"] = f"/api/v1/resources/{resource['id']}"
    return resource


@router.get("/resources")
async def resources(user: User, session: Db, is_active: bool | None = None, limit: Limit = 20, offset: Offset = 0):
    return await catalog.list_resources(session, is_active, min(100, limit), offset)


@router.get("/resources/{resource_id}", response_model=ResourceOutput)
async def resource(resource_id: Id, user: User, session: Db):
    return await catalog.get_resource(session, resource_id)


@router.get("/resources/{resource_id}/availability")
async def free(resource_id: Id, date: Date, user: User, session: Db):
    return await booking.availability(session, resource_id, date)


@router.post("/bookings", status_code=201, response_model=BookingOutput)
async def create(payload: BookingInput, request: Request, response: Response, user: User, session: Db,
                 key: Annotated[UUID, Header(alias="Idempotency-Key")]):
    result = await booking.create(session, user["id"], key, payload, request.app.state.calendar)
    response.headers["Location"] = f"/api/v1/bookings/{result['id']}"
    return result


@router.get("/bookings")
async def bookings(user: User, session: Db, resource_id: Annotated[int | None, Query(gt=0, le=2**63 - 1)] = None,
                   status: BookingStatus | None = None,
                   date_from: Annotated[AwareDatetime | None, Query(alias="from")] = None,
                   date_to: Annotated[AwareDatetime | None, Query(alias="to")] = None,
                   sort: str = "starts_at", limit: Limit = 20, offset: Offset = 0):
    return await booking.list_owned(session, user["id"], resource_id, status, date_from, date_to,
                                    sort, min(100, limit), offset)


@router.get("/bookings/{booking_id}", response_model=BookingOutput)
async def get_booking(booking_id: Id, user: User, session: Db):
    return await booking.fetch(session, user["id"], booking_id)


@router.post("/bookings/{booking_id}/confirm", response_model=BookingOutput)
async def confirm(booking_id: Id, user: User, session: Db):
    return await booking.transition(session, user["id"], booking_id, "confirmed")


@router.post("/bookings/{booking_id}/cancel", response_model=BookingOutput)
async def cancel(booking_id: Id, user: User, session: Db):
    return await booking.transition(session, user["id"], booking_id, "cancelled")
