"""Build products.parquet from the raw Amazon Product Dataset 2020 CSV (issue A4).

    python -m voice_aisle_agent.data.build_products              # uses data/raw/*.csv
    python -m voice_aisle_agent.data.build_products --download   # fetch the CSV with kagglehub first

Inputs: config/slice.yaml and the raw CSV (not committed).
Outputs, all under data/processed/ (not committed):
    products.parquet           the table described in docs/contracts/products_schema.md
    quality_report.json        counts and coverage for the slice
    manual_review_sample.csv   random titles per sub-category for the manual check

Every row of the slice is kept. Outliers and missing prices are flagged, never dropped.
"""
from __future__ import annotations

import argparse
import glob
import json
import re
import shutil
from pathlib import Path

import pandas as pd
import yaml

from voice_aisle_agent.data import extractors as ex

CONTRACT_COLUMNS = [
    "doc_id", "title", "sub_category", "category_path", "price", "price_outlier", "price_missing",
    "min_age_years", "piece_count", "price_per_piece", "brand", "rating", "ingredients",
    "features_text", "asin", "product_url",
]
ASIN_RE = re.compile(r"^[A-Z0-9]{10}$")


def load_config(path: str | Path) -> dict:
    with open(path, encoding="utf-8") as handle:
        return yaml.safe_load(handle)


def find_raw_csv(raw_dir: str | Path, pattern: str = "*.csv") -> Path:
    files = sorted(glob.glob(str(Path(raw_dir) / "**" / pattern), recursive=True))
    if not files:
        raise FileNotFoundError(
            f"No CSV found under {raw_dir}. Run with --download, or copy the dataset CSV into that folder."
        )
    return Path(files[0])


def download_raw(handle: str, raw_dir: str | Path) -> Path:
    """Download the public dataset with kagglehub and copy the CSV into raw_dir."""
    import kagglehub  # imported here so tests and offline runs do not need network code

    cache_path = Path(kagglehub.dataset_download(handle))
    Path(raw_dir).mkdir(parents=True, exist_ok=True)
    for csv in cache_path.rglob("*.csv"):
        shutil.copy(csv, raw_dir)
    return find_raw_csv(raw_dir)


def _split_category(series: pd.Series) -> pd.DataFrame:
    parts = series.fillna("").astype(str).str.split(r"\s*\|\s*", expand=True)
    for level in range(3):
        if level not in parts.columns:
            parts[level] = ""
    return parts[[0, 1, 2]].apply(lambda col: col.fillna("").str.strip()).set_axis(["l0", "l1", "l2"], axis=1)


def build_products(raw: pd.DataFrame, config: dict) -> pd.DataFrame:
    """Turn the raw frame into the products table (one row per product in the slice)."""
    cols = config["columns"]
    levels = _split_category(raw[cols["category"]])
    keep = (levels["l0"] == config["slice"]["top_category"]) & levels["l1"].isin(config["slice"]["sub_categories"])
    frame = raw.loc[keep].copy()
    levels = levels.loc[keep]

    title, about, spec = frame[cols["title"]], frame[cols["about"]], frame[cols["spec"]]
    flags_cfg = config["price_flags"]
    prices = frame[cols["price"]].map(ex.parse_price)
    flags = [ex.price_flags(p if p == p else None, flags_cfg["outlier_high"], flags_cfg["outlier_low"]) for p in prices]
    pieces = [ex.piece_count(t) for t in title]   # title only: About Product counts were wrong too often

    brand_cfg = config["brand"]
    brands = ex.learn_brand_prefixes(
        title,
        min_count=brand_cfg["min_count"], max_words=brand_cfg["max_words"], extend_ratio=brand_cfg["extend_ratio"],
        single_word_brands=brand_cfg.get("single_word_brands", ()), skip_first_words=brand_cfg.get("skip_first_words", ()),
        aliases=brand_cfg.get("aliases", {}),
    )
    boilerplate = config.get("text_cleaning", {}).get("boilerplate", [])

    out = pd.DataFrame({
        "doc_id": frame[cols["id"]].astype(str).values,
        "title": title.values,
        "sub_category": levels["l1"].values,
        "category_path": frame[cols["category"]].values,
        "price": prices.values,
        "price_outlier": [f[0] for f in flags],
        "price_missing": [f[1] for f in flags],
        "min_age_years": [ex.min_age_years(s) for s in spec],
        "piece_count": pd.array(pieces, dtype="Int64"),
        "price_per_piece": [ex.price_per_piece(p if p == p else None, n) for p, n in zip(prices, pieces)],
        "brand": [ex.extract_brand(t, brands) for t in title],
        "rating": None,        # not in the dataset; never invented
        "ingredients": None,   # not in the dataset; never invented
        "features_text": [ex.clean_features(a, boilerplate) for a in about],
        "asin": [ex.extract_asin(u, s) for u, s in zip(frame[cols["url"]], spec)],
        "product_url": frame[cols["url"]].values,
    })
    out["features_text"] = out["features_text"].fillna("")
    out = out[CONTRACT_COLUMNS].reset_index(drop=True)
    validate_products(out, config)
    return out


def validate_products(products: pd.DataFrame, config: dict) -> None:
    """Raise ValueError when the table breaks the rules in docs/contracts/products_schema.md."""
    problems: list[str] = []
    if list(products.columns) != CONTRACT_COLUMNS:
        problems.append("columns differ from the contract")
    if products["doc_id"].isna().any() or (products["doc_id"] == "").any():
        problems.append("empty doc_id")
    if not products["doc_id"].is_unique:
        problems.append("doc_id is not unique")
    if not set(products["sub_category"]) <= set(config["slice"]["sub_categories"]):
        problems.append("sub_category outside the configured list")
    price_missing_expected = products["price"].isna()
    if not (products["price_missing"] == price_missing_expected).all():
        problems.append("price_missing disagrees with price")
    high, low = config["price_flags"]["outlier_high"], config["price_flags"]["outlier_low"]
    expected_outlier = (~price_missing_expected) & ((products["price"] > high) | (products["price"] < low))
    if not (products["price_outlier"] == expected_outlier).all():
        problems.append("price_outlier disagrees with price")
    ages = products["min_age_years"].dropna()
    if ((ages < 0) | (ages > 18)).any():
        problems.append("min_age_years outside 0 to 18")
    asins = products["asin"].dropna()
    if not asins.map(lambda a: bool(ASIN_RE.match(a))).all():
        problems.append("asin with a bad format")
    if products["rating"].notna().any() or products["ingredients"].notna().any():
        problems.append("rating and ingredients must stay null")
    if problems:
        raise ValueError("products table breaks the contract: " + "; ".join(problems))


def quality_report(products: pd.DataFrame, config: dict) -> dict:
    """Counts and coverage numbers for the slice (see docs/findings/*-slice-quality.md)."""
    n = len(products)

    def pct(mask) -> float:
        return round(float(mask.mean()) * 100, 1) if n else 0.0

    normalized = products["title"].str.lower().str.replace(r"[^a-z0-9]+", " ", regex=True).str.strip()
    exact = normalized.value_counts()
    loose = normalized.str[:40].value_counts()
    return {
        "rows": n,
        "by_sub_category": products["sub_category"].value_counts().to_dict(),
        "coverage_percent": {
            "price": pct(products["price"].notna()),
            "features_text": pct(products["features_text"] != ""),
            "min_age_years": pct(products["min_age_years"].notna()),
            "piece_count": pct(products["piece_count"].notna()),
            "asin": pct(products["asin"].notna()),
            "brand": pct(products["brand"].notna()),
            "price_features_age_all_present": pct(
                products["price"].notna() & (products["features_text"] != "") & products["min_age_years"].notna()
            ),
        },
        "flags": {
            "price_outlier": int(products["price_outlier"].sum()),
            "price_missing": int(products["price_missing"].sum()),
        },
        "duplicates": {
            "titles_repeated_after_normalizing": int((exact > 1).sum()),
            "rows_in_those_titles": int(exact[exact > 1].sum()),
            "groups_sharing_first_40_characters": int((loose > 1).sum()),
        },
        "brand_top_20": products["brand"].value_counts().head(20).to_dict(),
        "always_null_columns": ["rating", "ingredients"],
    }


def review_sample(products: pd.DataFrame, per_sub_category: int, seed: int) -> pd.DataFrame:
    """Random rows per sub-category for the manual check (15 titles each by default)."""
    pieces = [
        group.sample(min(per_sub_category, len(group)), random_state=seed)
        for _, group in products.groupby("sub_category", sort=True)
    ]
    sample = pd.concat(pieces)[["sub_category", "doc_id", "title", "price", "min_age_years", "brand"]]
    sample["problem"] = ""  # reviewer writes here: not a toy, odd price, wrong sub-category, ...
    return sample.reset_index(drop=True)


def run(repo_root: str | Path = ".", config_path: str | None = None, download: bool = False) -> dict:
    root = Path(repo_root)
    config = load_config(config_path or root / "config" / "slice.yaml")
    raw_dir, out_dir = root / "data" / "raw", root / "data" / "processed"
    try:
        csv_path = find_raw_csv(raw_dir, config["dataset"]["csv_glob"])
    except FileNotFoundError:
        if not download:
            raise
        csv_path = download_raw(config["dataset"]["kaggle_handle"], raw_dir)
    raw = pd.read_csv(csv_path, low_memory=False)
    products = build_products(raw, config)
    report = quality_report(products, config)

    out_dir.mkdir(parents=True, exist_ok=True)
    products.to_parquet(out_dir / "products.parquet", index=False)
    (out_dir / "quality_report.json").write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    sample_cfg = config["review_sample"]
    review_sample(products, sample_cfg["per_sub_category"], sample_cfg["seed"]).to_csv(
        out_dir / "manual_review_sample.csv", index=False
    )
    report["input_file"] = csv_path.name
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--repo-root", default=".", help="Folder that holds config/ and data/ (default: current folder)")
    parser.add_argument("--config", default=None, help="Path to slice.yaml (default: config/slice.yaml)")
    parser.add_argument("--download", action="store_true", help="Download the CSV with kagglehub when data/raw is empty")
    args = parser.parse_args()
    report = run(args.repo_root, args.config, args.download)
    print(f"Built {report['rows']} products from {report['input_file']}")
    for name, value in report["coverage_percent"].items():
        print(f"  {name:36s} {value:5.1f}%")
    print(f"  flags: {report['flags']}")
    print("Wrote data/processed/products.parquet, quality_report.json, manual_review_sample.csv")


if __name__ == "__main__":
    main()
