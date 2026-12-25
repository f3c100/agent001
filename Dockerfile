# syntax=docker/dockerfile:1

FROM python:3.12-slim AS builder

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /build

COPY pyproject.toml README.md ./
COPY travel_concierge ./travel_concierge
COPY eval ./eval

RUN pip install --upgrade pip && \
    pip wheel --no-cache-dir --wheel-dir /wheels .

FROM python:3.12-slim AS runtime

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PORT=8080 \
    SESSION_BACKEND=sqlite \
    SESSION_DB_PATH=/tmp/travel_concierge/sessions.db \
    MEMORY_BACKEND=sqlite \
    MEMORY_DB_PATH=/tmp/travel_concierge/long_term_memory.db \
    OTEL_EXPORTER=console

WORKDIR /app

# Create a non-root user for secure container runtime
RUN useradd --create-home --shell /usr/sbin/nologin appuser && \
    mkdir -p /tmp/travel_concierge && \
    chown -R appuser:appuser /tmp/travel_concierge /app

COPY --from=builder /wheels /wheels
RUN pip install --no-cache-dir /wheels/*.whl && rm -rf /wheels

USER appuser

EXPOSE 8080

HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8080/healthz')" || exit 1

CMD ["uvicorn", "travel_concierge.server:app", "--host", "0.0.0.0", "--port", "8080"]
