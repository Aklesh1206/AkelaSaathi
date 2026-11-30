# Stage 1: Build React + Vite frontend
FROM node:24-alpine AS frontend-build
WORKDIR /frontend
COPY frontend/package*.json ./
RUN npm ci --no-audit --no-fund || npm install
COPY frontend ./
RUN npm run build

# Stage 2: Python virtual environment + ML pipeline + API + built React UI
FROM python:3.12-slim
WORKDIR /app

RUN python -m venv /app/.venv
ENV PATH="/app/.venv/bin:$PATH" \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

COPY requirements.txt ./
RUN pip install --no-cache-dir --upgrade pip && \
    pip install --no-cache-dir --extra-index-url https://download.pytorch.org/whl/cpu -r requirements.txt

COPY app ./app
COPY tests ./tests
COPY .env.example ARCHITECTURE.md README.md ./
COPY --from=frontend-build /frontend/dist ./frontend/dist

RUN mkdir -p /app/data

ENV PORT=3000 \
    HOST=0.0.0.0 \
    DB_PATH=/app/data/akelasaathi.db \
    DEFAULT_TIMEZONE=Asia/Kolkata \
    DIGEST_HOUR_LOCAL=20

EXPOSE 3000

HEALTHCHECK --interval=30s --timeout=5s --start-period=15s --retries=3 \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:3000/api/health').read()" || exit 1

CMD ["python", "-m", "app.main"]
