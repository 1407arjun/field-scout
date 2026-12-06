# FieldScout backend: Hugging Face Docker Space (or any container host).
# All state lives in Postgres (DATABASE_URL); the container itself is stateless.
FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 \
    HF_HOME=/opt/hf-cache TOKENIZERS_PARALLELISM=false

WORKDIR /app
COPY backend/requirements.txt backend/requirements.txt
# CPU-only torch keeps the image small; then the API deps and the embedding model library.
RUN pip install --index-url https://download.pytorch.org/whl/cpu torch \
 && pip install -r backend/requirements.txt "sentence-transformers>=2.7"
# Bake the embedding model into the image so cold starts don't download it.
RUN python -c "from sentence_transformers import SentenceTransformer; SentenceTransformer('sentence-transformers/all-MiniLM-L6-v2')" \
 && chmod -R a+rX /opt/hf-cache

COPY backend/ backend/
COPY extension/ extension/
COPY eval/fixtures/ eval/fixtures/

# Hugging Face runs Spaces as uid 1000.
RUN useradd -m -u 1000 app && mkdir -p /app/data && chown -R app /app/data
USER app

ENV PORT=7860 SECURE_COOKIES=1
EXPOSE 7860
CMD ["sh", "-c", "uvicorn app.api:app --app-dir backend --host 0.0.0.0 --port ${PORT}"]
