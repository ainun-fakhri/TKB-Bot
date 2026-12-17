# syntax=docker/dockerfile:1

FROM python:3.11-slim AS builder

ENV PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    POETRY_VIRTUALENVS_CREATE=false

RUN pip install --no-cache-dir poetry==2.5.2

WORKDIR /app

COPY pyproject.toml poetry.lock ./

RUN python -m venv /opt/venv \
    && VIRTUAL_ENV=/opt/venv poetry install --only main --no-root --no-interaction --no-ansi

FROM denoland/deno:bin-2.9.9 AS deno

FROM python:3.11-slim AS runtime

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PATH="/opt/venv/bin:${PATH}"

RUN apt-get update \
    && apt-get install -y --no-install-recommends ca-certificates ffmpeg \
    && rm -rf /var/lib/apt/lists/*

COPY --from=deno /deno /usr/local/bin/deno
COPY --from=builder /opt/venv /opt/venv

RUN useradd --create-home --shell /usr/sbin/nologin --uid 10001 app

WORKDIR /app

COPY --chown=app:app main.py config.py utils.py ./
COPY --chown=app:app cogs ./cogs
COPY --chown=app:app data ./data

USER app

CMD ["python", "main.py"]
