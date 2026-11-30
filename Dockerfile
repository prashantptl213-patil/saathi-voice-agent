# syntax=docker/dockerfile:1
# Saathi voice agent - CPU-only image with the models baked in (no downloads at startup).
#
#   docker build -t saathi .                      # ~10-15 min first time (downloads ~2 GB of models)
#   docker run -p 8080:8080 --env-file .env -e HOST=0.0.0.0 -v saathi-data:/data saathi
#
# Stages: deps (Python packages) -> models (download + convert) -> runtime (slim, non-root).
ARG PYTHON_IMAGE=python:3.11-slim

# ---------- 1. Python dependencies ----------
FROM ${PYTHON_IMAGE} AS deps
ENV PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1
RUN python -m venv /opt/venv
ENV PATH=/opt/venv/bin:$PATH
COPY requirements.txt /tmp/requirements.txt
# CPU-only torch wheel (~200 MB instead of ~2.5 GB with CUDA). Kokoro / SAPI / dev tools are left out of the
# image: Supertonic does Hindi + English without espeak-ng.
RUN pip install torch --index-url https://download.pytorch.org/whl/cpu \
 && grep -vE '^(kokoro|misaki|pyttsx3|pytest|websockets)' /tmp/requirements.txt > /tmp/req.txt \
 && pip install -r /tmp/req.txt

# ---------- 2. Models (downloaded once at build time) ----------
FROM deps AS models
ARG PRELOAD=1
ENV HF_HOME=/models/hf MODELS_DIR=/models \
    HINGLISH_CT2_DIR=/models/whisper-hinglish-swift-ct2 SUPERTONIC_DIR=/models/supertonic3 \
    STT_ENGINE=hybrid TTS_ENGINE=supertonic FILLER_AUDIO=0 \
    DOCS_DIR=/tmp/docs INDEX_DIR=/tmp/index DB_PATH=/tmp/build.db PYTHONUTF8=1
WORKDIR /build
COPY backend backend
COPY scripts/setup/download_models.py scripts/setup/prune_hf_cache.py scripts/setup/
RUN mkdir -p /models \
 && if [ "$PRELOAD" = "1" ]; then \
      python scripts/setup/download_models.py \
      # the original Whisper weights are only needed for the one-time CTranslate2 conversion
      && rm -rf /models/hf/hub/models--Oriserve--* /models/hf/xet \
      # ...and delete cache blobs no remaining model points to (~290 MB)
      && python scripts/setup/prune_hf_cache.py /models/hf/hub ; \
    fi

# ---------- 2b. Browser voice-detector files (served from /static/vendor instead of the CDN) ----------
FROM ${PYTHON_IMAGE} AS vendor
WORKDIR /build
COPY scripts/setup/fetch_vendor.py scripts/setup/fetch_vendor.py
RUN python scripts/setup/fetch_vendor.py

# ---------- 3. Runtime ----------
FROM ${PYTHON_IMAGE} AS runtime
RUN apt-get update && apt-get install -y --no-install-recommends libgomp1 \
 && rm -rf /var/lib/apt/lists/* \
 && useradd --create-home --uid 10001 saathi \
 && mkdir -p /data && chown saathi:saathi /data
COPY --from=deps /opt/venv /opt/venv
COPY --from=models --chown=saathi:saathi /models /models
WORKDIR /app
COPY backend backend
COPY frontend frontend
COPY --from=vendor /build/frontend/vendor frontend/vendor
COPY data/docs/about-me.md sample/about-me.md
COPY deploy/entrypoint.sh /entrypoint.sh
RUN chmod +x /entrypoint.sh && sed -i 's/\r$//' /entrypoint.sh

ENV PATH=/opt/venv/bin:$PATH PYTHONUNBUFFERED=1 PYTHONUTF8=1 \
    HF_HOME=/models/hf HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 HF_HUB_DISABLE_TELEMETRY=1 \
    MODELS_DIR=/models HINGLISH_CT2_DIR=/models/whisper-hinglish-swift-ct2 SUPERTONIC_DIR=/models/supertonic3 \
    DOCS_DIR=/data/docs INDEX_DIR=/data/index DB_PATH=/data/assistant.db \
    HOST=0.0.0.0 PORT=8080
EXPOSE 8080
HEALTHCHECK --interval=30s --timeout=5s --start-period=30s --retries=3 \
  CMD python -c "import os,urllib.request;urllib.request.urlopen(f'http://127.0.0.1:{os.environ.get(\"PORT\",\"8080\")}/healthz',timeout=4)" || exit 1
# entrypoint fixes /data ownership (hosting disks are often mounted as root), then drops to the non-root user
ENTRYPOINT ["/entrypoint.sh"]
CMD ["python", "-m", "backend.main"]
