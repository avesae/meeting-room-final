import asyncio
from contextlib import asynccontextmanager, suppress
import logging
from pathlib import Path
import secrets
from uuid import uuid4

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, RedirectResponse
from starlette.exceptions import HTTPException
import yaml

from app.calendar import Calendar
from app.config import settings
from app.db import engine
from app.errors import Error
from app.routers import core
from app.services.booking import expire_in_background

logger = logging.getLogger(__name__)


async def sweeper():
    while True:
        try:
            await expire_in_background()
        except Exception:
            logger.exception("Фоновая отмена не выполнена; будет повтор")
        await asyncio.sleep(settings.cleanup_interval_seconds)


@asynccontextmanager
async def lifespan(app):
    app.state.jwt_secret = settings.jwt_secret or secrets.token_urlsafe(48)
    if not settings.demo_seed and not settings.jwt_secret:
        raise RuntimeError("Укажи JWT_SECRET для запуска без учебных учёток")
    app.state.calendar = Calendar(settings.calendar_base_url)
    cleanup = asyncio.create_task(sweeper())
    try:
        yield
    finally:
        cleanup.cancel()
        with suppress(asyncio.CancelledError):
            await cleanup
        await app.state.calendar.close()
        await engine.dispose()


app = FastAPI(title="Сервис бронирования переговорок", lifespan=lifespan)
app.include_router(core.router, prefix="/api/v1")
from app.equipment import router as equipment_router

app.include_router(equipment_router, prefix="/api/v1")


@app.middleware("http")
async def request_id(request, call_next):
    request.state.rid = "req_" + uuid4().hex[:16]
    response = await call_next(request)
    response.headers["X-Request-ID"] = request.state.rid
    return response


def error_response(request, error):
    headers = {"WWW-Authenticate": "Bearer"} if error.status == 401 else {}
    return JSONResponse(status_code=error.status, headers=headers, content={"error": {
        "code": error.code, "message": error.message, "details": error.details,
        "request_id": request.state.rid,
    }})


@app.exception_handler(Error)
async def domain_error(request: Request, error: Error):
    return error_response(request, error)


@app.exception_handler(RequestValidationError)
async def validation(request: Request, error: RequestValidationError):
    details = []
    for issue in error.errors():
        field = ".".join(str(i) for i in issue["loc"][1:])
        details.append({"field": field, "issue": ("required" if issue["type"] == "missing" else "format"),
                        "message": "Поле обязательно" if issue["type"] == "missing" else "Проверьте значение"})
    return error_response(request, Error(422, "VALIDATION_ERROR", "Проверьте параметры запроса", details))


@app.exception_handler(HTTPException)
async def http_error(request: Request, error: HTTPException):
    codes = {404: "NOT_FOUND", 405: "METHOD_NOT_ALLOWED"}
    return error_response(request, Error(error.status_code, codes.get(error.status_code, "INVALID_REQUEST"),
                                        "Маршрут или метод не поддерживается"))


@app.exception_handler(Exception)
async def unexpected(request: Request, error: Exception):
    logger.error("Ошибка обработки %s", request.state.rid, exc_info=error)
    return error_response(request, Error(500, "INTERNAL_ERROR", "Внутренняя ошибка сервиса"))


def contract():
    if app.openapi_schema is None:
        spec = Path(__file__).resolve().parents[1] / "openapi.yaml"
        app.openapi_schema = yaml.safe_load(spec.read_text(encoding="utf-8"))
    return app.openapi_schema


app.openapi = contract


@app.get("/", include_in_schema=False)
async def root():
    return RedirectResponse("/docs")
