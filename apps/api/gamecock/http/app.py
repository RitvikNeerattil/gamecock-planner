from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Literal

from fastapi import FastAPI, Request, Response
from fastapi.exceptions import RequestValidationError
from pydantic import BaseModel
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from starlette.middleware.cors import CORSMiddleware
from starlette.responses import JSONResponse

from gamecock.catalog.database import make_engine
from gamecock.catalog.postgres import PostgresCatalogRepository
from gamecock.catalog.repository import CatalogRepository
from gamecock.domain.base import CatalogYear
from gamecock.http.audit import router as audit_router
from gamecock.http.errors import ErrorDetail, error
from gamecock.http.middleware import HTTPPolicy
from gamecock.settings import Settings


class Health(BaseModel):
    status: Literal["ok"]
    database: Literal["ok", "unavailable"]


class Meta(BaseModel):
    catalog_years: list[CatalogYear]


def create_app(settings: Settings | None = None) -> FastAPI:
    config = settings if settings is not None else Settings.from_env()
    engine = make_engine(config)
    repository: CatalogRepository = PostgresCatalogRepository(engine)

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
    app.include_router(audit_router)

    @app.exception_handler(RequestValidationError)
    async def invalid_request(_request: Request, _error: Exception) -> JSONResponse:
        return error(422, "invalid_request", "Invalid request")

    @app.get("/healthz", responses={503: {"model": Health}}, operation_id="getHealth")
    def health(response: Response) -> Health:
        try:
            with engine.connect() as connection:
                connection.execute(text("SELECT 1"))
        except SQLAlchemyError:
            response.status_code = 503
            return Health(status="ok", database="unavailable")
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
            return error(503, "catalog_unavailable", "Catalog unavailable")

    return app
