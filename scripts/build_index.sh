#!/usr/bin/env bash
# Build the vector index (issue A6) from data/processed/products.parquet into index/ (or INDEX_DIR).
# Run `make data` first. Extra arguments go to the builder, for example:
#   scripts/build_index.sh --test-queries                  # build, then run the five test queries
#   scripts/build_index.sh --no-build --query "plush dinosaur for a 2 year old"
# The first run downloads the embedding model (EMBEDDING_MODEL, default BAAI/bge-small-en-v1.5, about 130 MB)
# from Hugging Face into its cache; later runs work offline.
set -euo pipefail

cd "$(dirname "$0")/.."

if [ -z "${VIRTUAL_ENV:-}" ] && [ -f .venv/bin/activate ]; then
  # shellcheck disable=SC1091
  . .venv/bin/activate
fi

if [ -f .env ]; then
  # Only the two settings the builder reads; nothing else from .env is exported.
  EMBEDDING_MODEL="${EMBEDDING_MODEL:-$(grep -E '^EMBEDDING_MODEL=' .env | tail -1 | cut -d= -f2- || true)}"
  INDEX_DIR="${INDEX_DIR:-$(grep -E '^INDEX_DIR=' .env | tail -1 | cut -d= -f2- || true)}"
  export EMBEDDING_MODEL INDEX_DIR
fi

if [ ! -f data/processed/products.parquet ]; then
  echo "data/processed/products.parquet is missing. Run 'make data' first." >&2
  exit 1
fi

if ! python -c "import faiss, sentence_transformers" 2>/dev/null; then
  echo "faiss or sentence-transformers is not installed in this environment ($(command -v python))." >&2
  echo "From the repo folder run: source .venv/bin/activate && pip install -e \".[dev]\"" >&2
  exit 1
fi

# faiss, torch, and scikit-learn each ship their own OpenMP runtime (libomp); on macOS two of them in one
# process crash with a segmentation fault on the first multi-threaded call. One thread avoids it.
export OMP_NUM_THREADS="${OMP_NUM_THREADS:-1}"

exec python -m voice_aisle_agent.indexing.build_index "$@"
