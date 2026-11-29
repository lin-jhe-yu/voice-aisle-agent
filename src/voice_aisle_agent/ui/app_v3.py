"""The second page of the Voice Aisle UI (look "v3"), started with UI_VERSION=v3 through scripts/run_ui.sh.

The current page is ui/app.py and stays the default; this file changes nothing in it. For now it only starts the current page, so
it looks the same. Later commits replace the pieces that differ (one comparison table, one spoken bar, a collapsed step timeline).

Like app.py, the top-level imports are standard library only: Streamlit and the agent code are imported inside functions, so the
helpers can be tested without Streamlit.
"""
from __future__ import annotations


def main() -> None:
    from voice_aisle_agent.ui import app

    app.main()


if __name__ == "__main__":
    main()
