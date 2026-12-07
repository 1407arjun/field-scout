# FieldScout backend for any container host (Hugging Face Docker Space, Render, Cloud Run, ...).
# The main deployment target is Vercel (vercel.json); this image is the alternative.
# All state lives in Postgres (DATABASE_URL); the container itself is stateless.
FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 \
    EMBED_CACHE_DIR=/opt/models TOKENIZERS_PARALLELISM=false

WORKDIR /app
COPY requirements.txt requirements.txt
RUN pip install -r requirements.txt

COPY backend/ backend/
# Bake the (pinned, checksum-verified) ONNX embedding model into the image so cold starts don't download it.
RUN cd backend && python -c "from app import encoder; encoder.model_file('onnx/model.onnx'); encoder.model_file('tokenizer.json')" \
 && chmod -R a+rX /opt/models
COPY extension/ extension/
COPY eval/fixtures/ eval/fixtures/

# Hugging Face runs Spaces as uid 1000.
RUN useradd -m -u 1000 app && mkdir -p /app/data && chown -R app /app/data
USER app

ENV PORT=7860 SECURE_COOKIES=1
EXPOSE 7860
CMD ["sh", "-c", "uvicorn app.api:app --app-dir backend --host 0.0.0.0 --port ${PORT}"]
