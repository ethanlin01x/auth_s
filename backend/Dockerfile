# Build from the repository root so the SpiceDB schema can be bundled:
#   docker build -f backend/Dockerfile -t pdp-backend .
FROM ghcr.io/astral-sh/uv:0.5.11 AS uv

FROM python:3.12-slim

COPY --from=uv /uv /usr/local/bin/uv

ENV PYTHONUNBUFFERED=1 \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PROJECT_ENVIRONMENT=/srv/venv \
    PATH="/srv/venv/bin:${PATH}"

# Mirror the repo layout (/srv/backend, /srv/spicedb) so scripts.push_schema finds the schema
WORKDIR /srv/backend

COPY backend/pyproject.toml backend/uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project

COPY backend/ ./
COPY spicedb/ /srv/spicedb/

RUN useradd --system --uid 10001 --no-create-home app
USER 10001

EXPOSE 8000
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers"]
