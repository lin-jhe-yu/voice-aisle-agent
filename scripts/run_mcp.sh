#!/usr/bin/env bash
# Start the MCP tool server (issues A7, B1, B2) on its own, for diagnostics or another MCP client.
# `make demo` does not need it: the UI starts its own copy. The server speaks MCP on stdio: JSON-RPC on
# stdout and its log on stderr, so this script prints nothing to stdout.
# Settings come from the environment and .env (loaded like scripts/run_ui.sh does, so a line in .env wins
# over the shell): MCP_BACKEND (fixtures or real), DATA_DIR, INDEX_DIR, SEARCH_API_KEY, WEB_SEARCH_*,
# MCP_LOG_LEVEL. See src/voice_aisle_agent/mcp_server/README.md.
set -euo pipefail

cd "$(dirname "$0")/.."

if [ -z "${VIRTUAL_ENV:-}" ] && [ -f .venv/bin/activate ]; then
  # shellcheck disable=SC1091
  . .venv/bin/activate
fi

# Nothing from .env is printed.
if [ -f .env ]; then
  set -a
  # shellcheck disable=SC1091
  . ./.env
  set +a
fi

if ! python -c "import mcp" 2>/dev/null; then
  echo "The mcp package is not installed in this environment ($(command -v python))." >&2
  echo "From the repo folder run: source .venv/bin/activate && pip install -e \".[dev]\"" >&2
  exit 1
fi

# faiss and torch each ship an OpenMP runtime; on macOS two in one process crash. The server sets the same default.
export OMP_NUM_THREADS="${OMP_NUM_THREADS:-1}"

exec python -m voice_aisle_agent.mcp_server
