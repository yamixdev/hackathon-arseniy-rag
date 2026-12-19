FROM ghcr.io/astral-sh/uv:0.13.14@sha256:c27ad011934a5ce853963fef628d402706dac38f6621bf9ccdae416e8fb225e8 AS uv
FROM python:3.12.16-slim-trixie@sha256:5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016

WORKDIR /app
ENV PATH="/app/.venv/bin:$PATH" \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    UV_PYTHON_DOWNLOADS=never \
    HOME=/app/data \
    XDG_CACHE_HOME=/app/data/cache \
    HF_HOME=/app/data/cache/huggingface \
    RAPIDOCR_MODEL_DIR=/app/data/cache/rapidocr

RUN groupadd --system --gid 10001 rag \
    && useradd --system --uid 10001 --gid rag --no-create-home rag \
    && install -d -o rag -g rag /app/data

COPY pyproject.toml uv.lock README.md ./
ARG INSTALL_PARSING=0
RUN if [ "$INSTALL_PARSING" = "1" ]; then \
      apt-get update && apt-get install -y --no-install-recommends libgomp1 \
      && rm -rf /var/lib/apt/lists/*; \
    fi
RUN --mount=from=uv,source=/uv,target=/usr/local/bin/uv \
    if [ "$INSTALL_PARSING" = "1" ]; then \
      uv sync --locked --no-dev --no-cache --group parsing; \
    else \
      uv sync --locked --no-dev --no-cache; \
    fi
COPY . .

USER rag
EXPOSE 8000
ENTRYPOINT ["python", "-m", "scripts.start"]
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--no-access-log"]
