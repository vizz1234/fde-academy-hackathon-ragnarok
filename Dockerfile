# Packs LaneSure's System-1/System-2 Neuro-Symbolic & Legal-Git Graph-RAG assistant into one container.
FROM python:3.11-slim

# System libraries for Tesseract OCR, RapidOCR/OpenCV headless, and PyAV/faster-whisper audio decoding
RUN apt-get update && apt-get install -y --no-install-recommends \
    tesseract-ocr \
    libglib2.0-0 \
    libgomp1 \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /srv
COPY app/requirements.txt app/requirements.txt
RUN pip install --no-cache-dir -r app/requirements.txt

# Pre-warm small local ONNX embedding & cross-encoder models inside the image so Cloud Run cold starts are <3s
RUN python -c "from fastembed import TextEmbedding; from fastembed.rerank.cross_encoder import TextCrossEncoder; list(TextEmbedding('BAAI/bge-small-en-v1.5').embed(['warmup'])); list(TextCrossEncoder('Xenova/ms-marco-MiniLM-L-6-v2').rerank('warmup', ['warmup']))"

COPY . .

# Set keys as secrets / environment variables on Cloud Run or container host — never commit keys here.
ENV LLM_CHAIN="https://openrouter.ai/api/v1|google/gemma-4-26b-a4b-it:free|OPENROUTER_API_KEY,https://openrouter.ai/api/v1|google/gemma-4-26b-a4b-it|OPENROUTER_API_KEY,https://openrouter.ai/api/v1|qwen/qwen3.7-flash|OPENROUTER_API_KEY,https://openrouter.ai/api/v1|nvidia/nemotron-3.5-lightning:free|OPENROUTER_API_KEY"

CMD ["python", "app/app.py"]
