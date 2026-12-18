# Packs the LaneSure React workspace, FastAPI web backend, and static data into one container for Cloud Run.
FROM node:22-slim AS frontend
WORKDIR /web
COPY app/frontend/package*.json ./
RUN npm ci
COPY app/frontend/ ./
RUN npm run build

FROM python:3.12-slim
# Tesseract reads scanned pages and images.
RUN apt-get update && apt-get install -y --no-install-recommends tesseract-ocr && rm -rf /var/lib/apt/lists/*
WORKDIR /srv
COPY app/requirements.txt app/requirements.txt
RUN pip install --no-cache-dir -r app/requirements.txt
COPY . .
COPY --from=frontend /web/dist app/frontend/dist
# Set RAG_API_URL, RAG_API_KEY, and APP_STATE_DIR as runtime environment variables.
CMD ["python", "app/webapp.py"]
