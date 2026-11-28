FROM python:3.11-slim-bookworm

ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 \
    PIP_DEFAULT_TIMEOUT=120 PIP_RETRIES=5 SENTENCE_TRANSFORMERS_HOME=/opt/models \
    DATABASE_PATH=/data/contribmatch.db AGENT_ENABLED=false \
    LANGSMITH_TRACING=false TOKENIZERS_PARALLELISM=false OMP_NUM_THREADS=1

RUN apt-get update && apt-get install -y --no-install-recommends libgomp1 \
    && rm -rf /var/lib/apt/lists/*
WORKDIR /app
RUN --mount=type=cache,target=/root/.cache/pip \
    python -m pip install torch --index-url https://download.pytorch.org/whl/cpu
COPY pyproject.toml ./
COPY contribmatch ./contribmatch
RUN --mount=type=cache,target=/root/.cache/pip \
    python -c "import setuptools; assert int(setuptools.__version__.split('.')[0]) >= 68" \
    && python -m pip install --no-build-isolation '.[embeddings,agent,nebius]' \
    && python -m pip check
# Explicit public-model download at build time; no API keys or data in image.
RUN python -c "from sentence_transformers import SentenceTransformer; SentenceTransformer('sentence-transformers/all-MiniLM-L6-v2',device='cpu',cache_folder='/opt/models')"
RUN groupadd --gid 10001 app && useradd --uid 10001 --gid app --create-home app \
    && mkdir -p /data && chown -R app:app /data /opt/models
USER app
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=30s --retries=3 \
    CMD python -c "import os,urllib.request; urllib.request.urlopen('http://127.0.0.1:'+os.getenv('PORT','8000')+'/api/v1/health',timeout=3)"
CMD ["sh", "-c", "exec python -m uvicorn contribmatch.main:app --host 0.0.0.0 --port ${PORT:-8000} --workers 1"]
