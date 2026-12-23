FROM python:3.15.3-slim

# uv installs the exact versions pinned in uv.lock.
COPY --from=ghcr.io/astral-sh/uv:0.14.0 /uv /usr/local/bin/uv

WORKDIR /srv

ENV PYTHONUNBUFFERED=1 \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    PATH="/srv/.venv/bin:$PATH"

# Dependencies come first so that a code change does not reinstall them.
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project

# The code belongs to the service user so that `docker compose watch` can update it in place.
RUN useradd --system --no-create-home service
COPY --chown=service app ./app
COPY --chown=service alembic ./alembic
COPY alembic.ini ./
USER service

EXPOSE 8000

# Migrations run here so that one command starts the project with an up-to-date schema.
CMD ["sh", "-c", "alembic upgrade head && exec uvicorn app.main:app --host 0.0.0.0 --port 8000"]
