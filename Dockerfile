FROM python:3.12-slim

RUN pip install --no-cache-dir uv==0.11.28

ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_CACHE_DIR=/root/.cache/uv \
    UV_CONCURRENT_DOWNLOADS=2 \
    UV_HTTP_TIMEOUT=180 \
    UV_HTTP_RETRIES=5 \
    MLFLOW_DISABLE_TELEMETRY=true \
    PATH="/app/.venv/bin:$PATH"

WORKDIR /app

COPY pyproject.toml uv.lock README.md ./
COPY src/ ./src/
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --no-dev

COPY policy.toml lineage.json ./
COPY reports/ ./reports/
COPY audit/ ./audit/
COPY state/ ./state/
COPY models/ ./models/

RUN useradd --create-home --shell /bin/sh app \
    && mkdir -p /app/data /app/mlflow_store /app/outputs \
    && chown -R app:app /app

USER app

EXPOSE 8000

HEALTHCHECK --interval=15s --timeout=5s --start-period=10s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=3)"

CMD ["uvicorn", "dtm_sentinel.serve:app", "--host", "0.0.0.0", "--port", "8000"]
