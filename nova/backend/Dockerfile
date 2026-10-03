# ── Stage 1: builder ──────────────────────────────────────────────────
FROM python:3.11-slim AS builder

ENV PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /build

COPY pyproject.toml ./
RUN python -m pip install --upgrade pip \
    && python -m pip wheel --wheel-dir /build/wheels .

# ── Stage 2: runtime ──────────────────────────────────────────────────
FROM python:3.11-slim AS runtime

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

RUN groupadd --gid 1000 nova \
    && useradd --uid 1000 --gid nova --create-home nova

WORKDIR /app

COPY --from=builder /build/wheels /tmp/wheels
COPY pyproject.toml ./
RUN python -m pip install --upgrade pip \
    && python -m pip install --no-cache-dir /tmp/wheels/*.whl \
    && rm -rf /tmp/wheels

COPY alembic.ini ./
COPY alembic ./alembic
COPY app ./app

RUN chown -R nova:nova /app
USER nova

EXPOSE 8000

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
