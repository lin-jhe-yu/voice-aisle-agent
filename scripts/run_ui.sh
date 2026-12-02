#!/usr/bin/env bash
# Start the Streamlit UI (issues A11, B11). Extra arguments go to `streamlit run`, for example:
#   scripts/run_ui.sh --server.port 8502
set -euo pipefail

cd "$(dirname "$0")/.."

if [ -z "${VIRTUAL_ENV:-}" ] && [ -f .venv/bin/activate ]; then
  # shellcheck disable=SC1091
  . .venv/bin/activate
fi

# Live turns (issue B11) read the LLM, voice, and tool settings from the environment; load .env the
# same way `make live` does. Nothing from it is printed.
if [ -f .env ]; then
  set -a
  # shellcheck disable=SC1091
  . ./.env
  set +a
fi

if ! python -c "import streamlit" 2>/dev/null; then
  echo "Streamlit is not installed in this environment ($(command -v python))." >&2
  echo "From the repo folder run: source .venv/bin/activate && pip install -e \".[dev]\"" >&2
  exit 1
fi

# UI_VERSION=v3 starts the second page (ui/app_v3.py); unset, or any other value, starts the current page (ui/app.py).
page=src/voice_aisle_agent/ui/app.py
if [ "${UI_VERSION:-}" = "v3" ]; then
  page=src/voice_aisle_agent/ui/app_v3.py
fi

# Usage statistics are off so the app sends nothing to Streamlit.
exec python -m streamlit run "$page" \
  --browser.gatherUsageStats false "$@"
