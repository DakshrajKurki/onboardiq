# One container: builds the UI, serves UI + API. Works on Hugging Face Spaces (Docker), Render, Railway, Fly.
FROM node:22-slim AS web
WORKDIR /web
COPY web/package.json web/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY web/ ./
RUN npm run build

FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PORT=7860 \
    ONBOARDIQ_MEMORY_DB=/tmp/onboardiq/memory.db HOME=/tmp
WORKDIR /app
COPY pyproject.toml README.md LICENSE ./
COPY src/ src/
COPY --from=web /web/out/ src/onboardiq/web/
RUN pip install --no-cache-dir ".[server]"
RUN useradd -m -u 1000 app && mkdir -p /tmp/onboardiq && chown -R app /tmp/onboardiq
USER app
EXPOSE 7860
# Optional: set GROQ_API_KEY as a secret to enable the LLM reranker for everyone (mind the free-tier limits).
CMD ["sh", "-c", "uvicorn onboardiq.server:app --host 0.0.0.0 --port ${PORT}"]
