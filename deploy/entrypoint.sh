#!/bin/sh
# Container entrypoint: make sure the data folder is writable, seed the sample doc, then run as non-root.
set -e
DATA_DIR="$(dirname "${DB_PATH:-/data/assistant.db}")"
if [ "$(id -u)" = "0" ]; then
  mkdir -p "$DATA_DIR" "${DOCS_DIR:-/data/docs}" "${INDEX_DIR:-/data/index}"
  chown -R saathi:saathi "$DATA_DIR" "${DOCS_DIR:-/data/docs}" "${INDEX_DIR:-/data/index}" 2>/dev/null || true
  if [ -z "$(ls -A "${DOCS_DIR:-/data/docs}" 2>/dev/null)" ]; then
    cp /app/sample/about-me.md "${DOCS_DIR:-/data/docs}/" && chown saathi:saathi "${DOCS_DIR:-/data/docs}/about-me.md"
  fi
  # STORAGE_BACKEND=gcs: download the saved DB/docs/index from the bucket before the app opens them
  setpriv --reuid=saathi --regid=saathi --init-groups python -m backend.core.persist restore
  exec setpriv --reuid=saathi --regid=saathi --init-groups "$@"
fi
python -m backend.core.persist restore
exec "$@"
