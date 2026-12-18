"""Equipment extension. The route, use case, and SQL helpers stay separate."""

from datetime import datetime
from enum import StrEnum
from typing import Annotated

from fastapi import APIRouter, Depends, Path, Query
from pydantic import BaseModel, ConfigDict
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.dependencies import db, principal
from app.errors import Error


class Kind(StrEnum):
    projector = "projector"
    whiteboard = "whiteboard"
    video_conference = "video_conference"


class AddEquipmentRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: Kind


class EquipmentAssignment(BaseModel):
    resource_id: int
    kind: Kind


class ResourceSummary(BaseModel):
    id: int
    name: str
    capacity: int
    is_active: bool
    created_at: datetime


class PageInfo(BaseModel):
    total: int
    limit: int
    offset: int
    has_more: bool


class ResourcePage(BaseModel):
    data: list[ResourceSummary]
    pagination: PageInfo


async def _room_active(session: AsyncSession, resource_id: int) -> bool | None:
    result = await session.execute(
        text("SELECT is_active FROM resources WHERE id = :resource_id FOR SHARE"),
        {"resource_id": resource_id},
    )
    return result.scalar_one_or_none()


async def _insert_equipment(
    session: AsyncSession, resource_id: int, kind: Kind
) -> bool:
    result = await session.execute(
        text(
            """
            INSERT INTO room_equipment(resource_id, kind)
            VALUES (:resource_id, :kind)
            ON CONFLICT (resource_id, kind) DO NOTHING
            RETURNING resource_id
            """
        ),
        {"resource_id": resource_id, "kind": kind.value},
    )
    return result.scalar_one_or_none() is not None


async def _room_page(
    session: AsyncSession, kind: Kind, limit: int, offset: int
) -> tuple[list[dict], int]:
    # Both reads use the same PostgreSQL statement snapshot, including empty pages.
    result = await session.execute(
        text(
            """
            WITH matching AS (
                SELECT r.id, r.name, r.capacity, r.is_active, r.created_at
                FROM room_equipment AS e JOIN resources AS r ON r.id = e.resource_id
                WHERE e.kind = :kind AND r.is_active
            ), page AS (
                SELECT * FROM matching ORDER BY id LIMIT :limit OFFSET :offset
            ), total AS (
                SELECT count(*) AS total FROM matching
            )
            SELECT page.*, total.total FROM total LEFT JOIN page ON true
            ORDER BY page.id
            """
        ),
        {"kind": kind.value, "limit": limit, "offset": offset},
    )
    rows = result.mappings().all()
    return [
        {key: value for key, value in row.items() if key != "total"}
        for row in rows
        if row["id"] is not None
    ], rows[0]["total"]


async def _attach(
    session: AsyncSession, role: str, resource_id: int, kind: Kind
) -> EquipmentAssignment:
    if role != "admin":
        raise Error(403, "FORBIDDEN", "Оборудование добавляет только администратор")
    async with session.begin():
        active = await _room_active(session, resource_id)
        if active is None:
            raise Error(404, "NOT_FOUND", "Переговорка не найдена")
        if not active:
            raise Error(409, "RESOURCE_INACTIVE", "Нельзя оснастить неактивную переговорку")
        if not await _insert_equipment(session, resource_id, kind):
            raise Error(409, "EQUIPMENT_ALREADY_ASSIGNED", "Это оборудование уже есть")
    return EquipmentAssignment(resource_id=resource_id, kind=kind)


router = APIRouter(tags=["equipment"])
Session = Annotated[AsyncSession, Depends(db)]
Principal = Annotated[dict, Depends(principal)]


@router.post(
    "/resources/{resource_id}/equipment",
    status_code=201,
    operation_id="addRoomEquipment",
)
async def add_room_equipment(
    resource_id: Annotated[int, Path(ge=1, le=9223372036854775807)],
    payload: AddEquipmentRequest,
    actor: Principal,
    session: Session,
) -> EquipmentAssignment:
    return await _attach(session, actor["role"], resource_id, payload.kind)


@router.get("/equipment/{kind}/resources", operation_id="listRoomsWithEquipment")
async def list_rooms_with_equipment(
    kind: Kind,
    actor: Principal,
    session: Session,
    limit: Annotated[int, Query(ge=1)] = 20,
    offset: Annotated[int, Query(ge=0, le=9223372036854775807)] = 0,
) -> ResourcePage:
    size = min(limit, 100)
    rows, total = await _room_page(session, kind, size, offset)
    return ResourcePage(
        data=[ResourceSummary(**row) for row in rows],
        pagination=PageInfo(
            total=total, limit=size, offset=offset, has_more=offset + len(rows) < total
        ),
    )
