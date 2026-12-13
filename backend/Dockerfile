# Backend + mock services image. Build from the repository root:
#   docker build -f backend/Dockerfile -t storage_v1-api:local .
FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1 \
    REPO_ROOT=/app

WORKDIR /app

# Install locked dependencies first so application changes do not rebuild them.
RUN pip install --no-cache-dir uv
COPY backend/pyproject.toml backend/requirements.lock backend/README.md ./
RUN uv pip install --system -r requirements.lock

# Application code, migrations, scripts and mocks; fixtures live at the repo root.
COPY backend/app ./app
COPY backend/alembic ./alembic
COPY backend/alembic.ini ./
COPY backend/scripts ./scripts
COPY backend/mock_services ./mock_services
COPY backend/docker ./backend/docker
COPY fixtures ./fixtures
RUN uv pip install --system --no-deps .

# The API only needs to read its files at runtime.
RUN useradd --create-home --uid 10001 appuser \
    && chown -R appuser:appuser /app
USER appuser

EXPOSE 8000
CMD ["sh", "backend/docker/entrypoint.sh"]
