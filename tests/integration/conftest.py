from pathlib import Path

import pandas as pd
import pytest

from voice_aisle_agent.data import build_products as bp


@pytest.fixture(scope="session")
def products():
    """Build the real slice once when available; integration tests never download it."""
    root = Path(__file__).resolve().parents[2]
    try:
        csv_path = bp.find_raw_csv(root / "data" / "raw")
    except FileNotFoundError:
        pytest.skip("no CSV in data/raw (run make data)")
    config = bp.load_config(root / "config" / "slice.yaml")
    return bp.build_products(pd.read_csv(csv_path, low_memory=False), config), config
