# Build from the repository root: docker compose build backend
FROM python:3.12-slim

RUN apt-get update \
    && apt-get install -y --no-install-recommends tesseract-ocr \
    && rm -rf /var/lib/apt/lists/*

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    HOME=/tmp

# The same folders as in the repository, because the application finds its files relative to them.
WORKDIR /app

# The packages only, so that a change of the code does not install them again.
COPY backend/pyproject.toml backend/
RUN mkdir backend/app && pip install -e ./backend

COPY backend backend
COPY scripts scripts
COPY sample-data sample-data
COPY evaluation evaluation

RUN mkdir data && chown 1000:1000 data
USER 1000:1000

EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=10s --start-period=60s --retries=3 \
    CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/api/v1/health', timeout=8)"]

# Open pages keep a connection for news; a stop waits 3 seconds for them, not forever.
# Migrations run when the application starts. One process only: the job worker lives inside it.
CMD ["uvicorn", "app.main:app", "--app-dir", "backend", "--host", "0.0.0.0", "--port", "8000", "--no-access-log", \
     "--timeout-graceful-shutdown", "3"]
