from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Literal

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from pydantic import BaseModel
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from starlette.exceptions import HTTPException
from starlette.middleware.cors import CORSMiddleware
from starlette.responses import JSONResponse

from gamecock.catalog.database import make_engine
from gamecock.catalog.postgres import PostgresCatalogRepository
from gamecock.catalog.repository import CachedCatalogRepository, CatalogRepository
from gamecock.domain.base import CatalogYear
from gamecock.http.audit import router as audit_router
from gamecock.http.errors import ErrorDetail, error_response
from gamecock.http.middleware import HTTPPolicy
from gamecock.http.plan import router as plan_router
from gamecock.http.transcripts import router as transcript_router
from gamecock.settings import Settings


class Health(BaseModel):
    status: Literal["ok"]
    database: Literal["ok", "unavailable"]


class Meta(BaseModel):
    catalog_years: list[CatalogYear]


def create_app(settings: Settings | None = None) -> FastAPI:
    config = settings if settings is not None else Settings.from_env()
    engine = make_engine(config)
    repository: CatalogRepository = CachedCatalogRepository(PostgresCatalogRepository(engine))

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        try:
            yield
        finally:
            engine.dispose()

    app = FastAPI(
        title="Gamecock Planner API",
        version="0.1.0",
        lifespan=lifespan,
        docs_url=None,
        redoc_url=None,
        redirect_slashes=False,
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=list(config.cors_origins),
        allow_methods=["GET", "POST"],
        allow_headers=["Content-Type"],
    )
    # Register HTTP policy outside CORS so it also covers preflights.
    app.add_middleware(HTTPPolicy)
    app.state.catalog = repository
    app.include_router(transcript_router)
    app.include_router(audit_router)
    app.include_router(plan_router)

    @app.exception_handler(HTTPException)
    async def http_error(_request: Request, error: Exception) -> JSONResponse:
        if isinstance(error, HTTPException):
            return error_response(
                error.status_code,
                f"http-{error.status_code}",
                "Request rejected.",
                dict(error.headers or {}),
            )
        return error_response(500, "internal-error", "Internal server error")

    @app.exception_handler(RequestValidationError)
    async def invalid_request(_request: Request, _error: Exception) -> JSONResponse:
        return error_response(422, "invalid-request", "Invalid request")

    @app.get(
        "/healthz",
        response_model=Health,
        responses={503: {"model": ErrorDetail}},
        operation_id="getHealth",
    )
    def health() -> Health | JSONResponse:
        try:
            with engine.connect() as connection:
                connection.execute(text("SELECT 1"))
        except SQLAlchemyError:
            return error_response(503, "database-unavailable", "Database unavailable")
        return Health(status="ok", database="ok")

    @app.get(
        "/api/v1/meta",
        response_model=Meta,
        responses={503: {"model": ErrorDetail}},
        operation_id="getMeta",
    )
    def meta() -> Meta | JSONResponse:
        try:
            return Meta(catalog_years=repository.list_years())
        except SQLAlchemyError:
            return error_response(503, "catalog-unavailable", "Catalog unavailable")

    return app
