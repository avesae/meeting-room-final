from datetime import datetime, time, timedelta, timezone
from hashlib import sha256
import json

from sqlalchemy.exc import IntegrityError

from app.config import settings
from app.db import Session
from app.errors import Error, forbidden, invalid, missing, overlap
from app.repositories.sql import BOOKING, RESOURCE, many, one, page, run
from app.schemas import BookingOutput

MSK = timezone(timedelta(hours=3))
ACTIVE = "status IN ('pending','confirmed')"


def as_booking(row):
    return BookingOutput.model_validate(row).model_dump(mode="json")


def fingerprint(payload):
    values = payload.model_dump(mode="json")
    for field in ("starts_at", "ends_at"):
        values[field] = getattr(payload, field).astimezone(timezone.utc).isoformat()
    raw = json.dumps(values, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return sha256(raw.encode()).hexdigest()


async def replay(session, owner, key, digest):
    saved = await one(session, """
        SELECT fingerprint, original_response FROM booking_requests
        WHERE user_id=:uid AND key=:key
    """, uid=owner, key=key)
    if saved and saved["fingerprint"] != digest:
        raise Error(409, "IDEMPOTENCY_MISMATCH", "Ключ уже использован для других данных")
    return saved["original_response"] if saved else None


async def validate_time(payload, calendar):
    start, end = payload.starts_at.astimezone(MSK), payload.ends_at.astimezone(MSK)
    if start <= datetime.now(MSK):
        raise invalid("starts_at", "Начало должно быть в будущем")
    if start.minute % 15 or start.second or start.microsecond:
        raise invalid("starts_at", "Начало должно быть кратно 15 минутам")
    if not timedelta(minutes=15) <= end - start <= timedelta(hours=8):
        raise invalid("ends_at", "Длительность должна быть от 15 минут до 8 часов")
    stale, day = False, start.date()
    last = (end - timedelta(microseconds=1)).date()
    while day <= last:
        workday, approximate = await calendar.is_workday(day)
        if not workday:
            raise Error(422, "NON_WORKING_DAY", "Нельзя бронировать в нерабочий день", [
                {"field": "starts_at", "issue": "business_rule", "message": f"{day}: нерабочий день"}
            ])
        stale |= approximate
        day += timedelta(days=1)
    return stale


async def create(session, owner, key, payload, calendar):
    digest = fingerprint(payload)
    # Повтор после подтверждения/истечения или сбоя календаря возвращает исходный ответ.
    async with session.begin():
        previous = await replay(session, owner, key, digest)
    if previous is not None:
        return previous

    stale = await validate_time(payload, calendar)
    try:
        async with session.begin():
            # Сериализуем попытки одного сотрудника (лимит и повтор ключа).
            await one(session, "SELECT id FROM users WHERE id=:uid FOR UPDATE", uid=owner)
            previous = await replay(session, owner, key, digest)
            if previous is not None:
                return previous
            if payload.starts_at <= datetime.now(timezone.utc):
                raise invalid("starts_at", "Начало уже прошло")
            resource = await one(session, "SELECT is_active FROM resources WHERE id=:id", id=payload.resource_id)
            if not resource:
                raise missing()
            if not resource["is_active"]:
                raise Error(409, "RESOURCE_INACTIVE", "Переговорка неактивна")
            # Если фоновый проход ещё не успел, снимаем истёкшие записи перед проверкой слота.
            await expire(session, resource_id=payload.resource_id, owner=owner)
            if await one(session, f"""
                SELECT id FROM bookings WHERE resource_id=:rid AND {ACTIVE}
                AND starts_at < :finish AND ends_at > :start LIMIT 1
            """, rid=payload.resource_id, start=payload.starts_at, finish=payload.ends_at):
                raise overlap()
            count = (await run(session, f"""
                SELECT count(*) FROM bookings WHERE user_id=:uid AND {ACTIVE} AND ends_at > now()
            """, uid=owner)).scalar_one()
            if count >= 5:
                raise Error(409, "BOOKING_LIMIT_REACHED", "У сотрудника уже пять активных броней")
            row = await one(session, f"""
                INSERT INTO bookings(resource_id,user_id,starts_at,ends_at,comment,calendar_data_stale)
                VALUES(:rid,:uid,:start,:finish,:comment,:stale)
                RETURNING {BOOKING}
            """, rid=payload.resource_id, uid=owner, start=payload.starts_at, finish=payload.ends_at,
                comment=payload.comment, stale=stale)
            answer = as_booking(row)
            await run(session, """
                INSERT INTO booking_requests(user_id,key,fingerprint,booking_id,original_response)
                VALUES(:uid,:key,:digest,:bid,CAST(:response AS jsonb))
            """, uid=owner, key=key, digest=digest, bid=row["id"], response=json.dumps(answer, ensure_ascii=False))
            return answer
    except IntegrityError as exc:
        # PostgreSQL EXCLUDE: другой пользователь мог занять интервал после нашего SELECT.
        if getattr(exc.orig, "sqlstate", None) == "23P01":
            raise overlap() from None
        raise


async def expire(session, resource_id=None, owner=None):
    restriction = " AND (resource_id=:rid OR user_id=:uid)" if resource_id is not None else ""
    bindings = {"rid": resource_id, "uid": owner} if restriction else {}
    await run(session, f"""
        UPDATE bookings SET status='cancelled'
        WHERE status='pending' AND created_at <= now() - make_interval(secs => :ttl)
        {restriction}
    """, ttl=float(settings.booking_expiry_seconds), **bindings)


async def expire_in_background():
    async with Session.begin() as session:
        await expire(session)


async def fetch(session, owner, booking_id):
    row = await one(session, f"SELECT {BOOKING} FROM bookings WHERE id=:id", id=booking_id)
    if row is None:
        raise missing()
    if row["user_id"] != owner:
        raise forbidden()
    return row


async def transition(session, owner, booking_id, target):
    expired = False
    async with session.begin():
        row = await one(session, f"SELECT {BOOKING} FROM bookings WHERE id=:id FOR UPDATE", id=booking_id)
        if row is None:
            raise missing()
        if row["user_id"] != owner:
            raise forbidden()
        expired = row["status"] == "pending" and row["created_at"] <= (
            datetime.now(timezone.utc) - timedelta(seconds=settings.booking_expiry_seconds)
        )
        if expired:
            await run(session, "UPDATE bookings SET status='cancelled' WHERE id=:id", id=booking_id)
        elif row["status"] == "cancelled" or (target == "confirmed" and row["status"] != "pending"):
            raise Error(409, "INVALID_STATE", "Переход из текущего состояния невозможен")
        else:
            changed = await one(session, f"UPDATE bookings SET status=:target WHERE id=:id RETURNING {BOOKING}",
                                id=booking_id, target=target)
    if expired:
        raise Error(409, "INVALID_STATE", "Срок подтверждения брони истёк")
    return changed


async def list_owned(session, owner, resource_id, status, date_from, date_to, sort, limit, offset):
    order = {"starts_at": "starts_at ASC, id ASC", "-starts_at": "starts_at DESC, id DESC",
             "created_at": "created_at ASC, id ASC", "-created_at": "created_at DESC, id DESC"}
    if sort not in order:
        raise Error(400, "INVALID_REQUEST", "Недопустимое поле сортировки")
    if date_from is not None and date_to is not None and date_from >= date_to:
        raise Error(400, "INVALID_REQUEST", "Начальная граница должна быть меньше конечной")
    clauses, params = ["user_id=:owner"], {"owner": owner}
    for sql, key, value in [("resource_id=:rid", "rid", resource_id), ("status=:state", "state", status),
                           ("starts_at >= :lower", "lower", date_from), ("starts_at < :upper", "upper", date_to)]:
        if value is not None:
            clauses.append(sql)
            params[key] = value
    return await page(session, "bookings", BOOKING, clauses, order[sort], params, limit, offset)


async def availability(session, resource_id, day):
    if not await one(session, f"SELECT {RESOURCE} FROM resources WHERE id=:id", id=resource_id):
        raise missing()
    left = datetime.combine(day, time.min, tzinfo=MSK)
    right = left + timedelta(days=1)
    rows = await many(session, f"""
        SELECT starts_at,ends_at FROM bookings WHERE resource_id=:id AND {ACTIVE}
          AND starts_at < :hi AND ends_at > :lo
          AND (status <> 'pending' OR created_at > now() - make_interval(secs => :ttl))
        ORDER BY starts_at
    """, id=resource_id, hi=right, lo=left, ttl=float(settings.booking_expiry_seconds))
    slots, cursor = [], left
    for row in rows:
        start, end = max(left, row["starts_at"]), min(right, row["ends_at"])
        if start > cursor:
            slots.append({"starts_at": cursor.astimezone(MSK), "ends_at": start.astimezone(MSK)})
        cursor = max(cursor, end)
    if cursor < right:
        slots.append({"starts_at": cursor.astimezone(MSK), "ends_at": right})
    return {"resource_id": resource_id, "date": day, "slots": slots}
