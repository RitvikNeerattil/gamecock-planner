FROM python:3.14-slim AS build
WORKDIR /src
RUN python -m venv /opt/venv
COPY apps/api/pyproject.toml ./
COPY apps/api/gamecock ./gamecock
RUN /opt/venv/bin/pip install --no-cache-dir .

FROM python:3.14-slim AS runtime
ENV PATH="/opt/venv/bin:$PATH" \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    CATALOG_DIR=/app/data/catalog
RUN groupadd --gid 10001 gamecock \
    && useradd --uid 10001 --gid gamecock --no-create-home gamecock
WORKDIR /app
COPY --from=build /opt/venv /opt/venv
COPY apps/api/alembic.ini ./
COPY apps/api/migrations ./migrations
COPY data/catalog ./data/catalog
USER 10001:10001
EXPOSE 8000
CMD ["uvicorn", "gamecock.http.app:create_app", "--factory", "--host", "0.0.0.0", "--port", "8000", "--no-access-log", "--no-proxy-headers"]
