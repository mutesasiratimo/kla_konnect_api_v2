# Start from Python 3.12 slim, as in the legacy Kla Konnect API
FROM python:3.12-slim

# Service account JSON at repo root (commit it for a self-contained image). Override at build time if the filename differs.
ARG FIREBASE_CREDENTIALS_FILE=kcca-ug-firebase-adminsdk-fbsvc-781b0af203.json

ENV PYTHONDONTWRITEBYTECODE=1
ENV PYTHONUNBUFFERED=1
ENV DEBIAN_FRONTEND=noninteractive

WORKDIR /app

# Minimal OS deps:
# - build-essential + python3-dev: only if a wheel is missing and pip must compile (e.g. old pins).
# - curl: optional (healthchecks / debugging); remove if unused.
# - libpq-dev: NOT needed for psycopg2-binary (ships wheels).
# - python3-tk: removed — it pulls a huge GUI stack and is not used by FastAPI.
RUN apt-get update \
 && apt-get install -y --no-install-recommends \
    build-essential \
    python3-dev \
    curl \
 && rm -rf /var/lib/apt/lists/*

RUN pip install --upgrade pip setuptools wheel

# Install Python dependencies
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Copy application code (includes Firebase JSON at repo root when present)
COPY . .

# Absolute path: works without .env (dockerignored). App resolves relative paths from /app when set in .env locally.
ENV FCM_CREDENTIALS_PATH=/app/${FIREBASE_CREDENTIALS_FILE}

EXPOSE 8040

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8040"]
