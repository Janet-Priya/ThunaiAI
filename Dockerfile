FROM python:3.11-slim
WORKDIR /app
RUN pip install --no-cache-dir torch --index-url https://download.pytorch.org/whl/cpu
COPY backend/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
# Bake the multilingual (XLM-R) embedding model into the image so first start needs no download.
ENV EMBED_MODEL=sentence-transformers/paraphrase-multilingual-mpnet-base-v2
RUN python -c "from sentence_transformers import SentenceTransformer as S; S('${EMBED_MODEL}')"
COPY backend/app ./app
COPY frontend ./frontend
RUN mkdir -p media/replies media/legacy data
ENV PORT=8000 APP_ROOT=/app
EXPOSE 8000
CMD ["sh","-c","uvicorn app.main:app --host 0.0.0.0 --port ${PORT}"]
