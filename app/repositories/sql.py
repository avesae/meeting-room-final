from sqlalchemy import text

BOOKING = "id, resource_id, user_id, starts_at, ends_at, created_at, status, comment, calendar_data_stale"
RESOURCE = "id, name, capacity, is_active, created_at"


async def run(session, query, **params):
    return await session.execute(text(query), params)


async def one(session, query, **params):
    row = (await run(session, query, **params)).mappings().one_or_none()
    return dict(row) if row is not None else None


async def many(session, query, **params):
    return [dict(row) for row in (await run(session, query, **params)).mappings()]


async def page(session, table, columns, clauses, order, params, limit, offset):
    where = (" WHERE " + " AND ".join(clauses)) if clauses else ""
    total = (await run(session, f"SELECT count(*) FROM {table}{where}", **params)).scalar_one()
    data = await many(session, f"SELECT {columns} FROM {table}{where} ORDER BY {order} LIMIT :limit OFFSET :offset",
                      **params, limit=limit, offset=offset)
    return {"data": data, "pagination": {"total": total, "limit": limit, "offset": offset,
                                          "has_more": offset + limit < total}}
