FROM python:3.12-slim

WORKDIR /app

# Install system dependency for LightGBM
RUN apt-get update && apt-get install -y --no-install-recommends \
    libgomp1 \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Pre-download the lightweight ONNX all-MiniLM-L6-v2 model (no PyTorch, fits Render 512MB Free)
RUN python -c "from fastembed import TextEmbedding; TextEmbedding(model_name='sentence-transformers/all-MiniLM-L6-v2')"

COPY main.py db.py rag_engine.py youtube_discovery.py storage.py ./
COPY models ./models
COPY extension_extractor ./extension_extractor

ENV PORT=10000
EXPOSE 10000

CMD ["sh", "-c", "uvicorn main:app --host 0.0.0.0 --port ${PORT:-10000}"]
