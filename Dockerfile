# Packs the LaneSure React workspace, Voice AI layer, Dual-Architecture RAG engine, and static data into one container for Cloud Run.
FROM node:22-slim AS frontend
WORKDIR /web
COPY app/frontend/package*.json ./
RUN npm ci
COPY app/frontend/ ./
RUN npm run build

FROM python:3.11-slim
# System libraries for Tesseract OCR, RapidOCR/OpenCV headless, and PyAV/faster-whisper audio decoding
RUN apt-get update && apt-get install -y --no-install-recommends \
    tesseract-ocr \
    libgl1 \
    libglib2.0-0 \
    libgomp1 \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /srv
COPY app/requirements.txt app/requirements.txt
RUN pip install --no-cache-dir -r app/requirements.txt

# Pre-warm small local ONNX embedding & cross-encoder models inside the image so Cloud Run cold starts are <3s
RUN python -c "from fastembed import TextEmbedding; from fastembed.rerank.cross_encoder import TextCrossEncoder; list(TextEmbedding('BAAI/bge-small-en-v1.5').embed(['warmup'])); list(TextCrossEncoder('Xenova/ms-marco-MiniLM-L-6-v2').rerank('warmup', ['warmup']))"

COPY . .
COPY --from=frontend /web/dist app/frontend/dist

# Default RAG_API_URL=local connects the React/FastAPI workspace directly to our built-in Dual-Architecture RAG engine in-process
# (can also be overridden to http://127.0.0.1:8000/api/rag/ask or an external service URL at runtime).
ENV RAG_API_URL="local"
ENV RETRIEVAL_MODE="hybrid_graph"
# Behind Cloud Run every request arrives from Google's proxy: use X-Forwarded-For so the voice rate limits are per visitor
ENV VOICE_TRUST_PROXY="1"
ENV LLM_CHAIN="https://openrouter.ai/api/v1|google/gemma-4-26b-a4b-it:free|OPENROUTER_API_KEY,https://openrouter.ai/api/v1|google/gemma-4-26b-a4b-it|OPENROUTER_API_KEY,https://openrouter.ai/api/v1|qwen/qwen3.7-flash|OPENROUTER_API_KEY,https://openrouter.ai/api/v1|nvidia/nemotron-3.5-lightning:free|OPENROUTER_API_KEY"

# Pass OPENROUTER_API_KEY (and optional GROQ_API_KEY / SARVAM_API_KEY / DATABASE_URL / GCS_BUCKET) via Cloud Run env vars.
CMD ["python", "app/webapp.py"]
