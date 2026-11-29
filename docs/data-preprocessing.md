# Data preprocessing and indexing

Issue: [D2] #45   Owner: Diana (dianachen1013)   Date: 2026-11-28   Status: final

How the Amazon Product Dataset 2020 becomes the product table and the vector index that `rag.search` searches. Every number below was recomputed on 2026-11-28 from `data/processed/products.parquet` (SHA-256 `bf93686b…6fc4`, the file the committed index manifest names). The longer evidence is in the notes linked from each section.

```
raw CSV (10,002 rows)
  -> slice: Toys & Games, 10 sub-categories (config/slice.yaml)          3,765 rows, every row kept
  -> clean and extract (data/extractors.py, data/build_products.py)      data/processed/products.parquet
  -> embed title + features with bge-small (indexing/build_index.py)     index/products.faiss, doc_ids.json, manifest.json
  -> at query time: metadata filters (data/filters.py), then vector search over the allowed doc_ids (rag.search)
```

## 1. Source data

- File: `marketing_sample_for_amazon_com-ecommerce__20200101_20200131__10k_data.csv` from the Kaggle dataset `promptcloud/amazon-product-dataset-2020`, crawled in January 2020. The instructor confirmed this dataset is required.
- **10,002 rows, 28 columns**; `Uniq Id` is unique. The Kaggle page says 30K records; we could not explain the difference.
- 13 columns are completely empty, among them `Asin`, `Brand Name`, `List Price` and `Ingredients`. **There is no rating and no review column.**
- The raw file is not committed. `make data` downloads it with kagglehub into `data/raw/`.

Details: `docs/EDA_SUMMARY.md` (reproduced by `notebooks/00_eda_amazon_2020.ipynb`).

## 2. The slice

Toys & Games, ten sub-categories, **3,765 rows**. The list lives in `config/slice.yaml` (never in code); changing it means `make data` and `make index`.

| Sub-category | Rows | Group |
|---|---|---|
| Games & Accessories | 645 | core |
| Arts & Crafts | 539 | core |
| Learning & Education | 377 | core |
| Puzzles | 364 | core |
| Baby & Toddler Toys | 257 | core |
| Building Toys | 207 | core |
| Stuffed Animals & Plush Toys | 495 | added |
| Toy Figures & Playsets | 358 | added |
| Dolls & Accessories | 313 | added |
| Play Vehicles | 210 | added |

Why this slice: a coherent "pick a toy by age and budget" theme, enough product text for retrieval, and the best age coverage in the file. The assignment's example category (household cleaning) has about 100 loose keyword matches in this dataset. The sub-categories we checked and left out, and why, are in `docs/EDA_SUMMARY.md` section 7.

**Every row is kept.** Items that are not toys (lab equipment, posters, collector figures) are not removed by keyword rules: a "maybe not a toy" rule flagged 85 rows and many of them were real toys. They are handled by the price flags, the age guardrail and evaluation cases instead.

## 3. Target schema and how each field is filled

The assignment's target schema, mapped to the columns of `products.parquet` (contract: `docs/contracts/products_schema.md` and `product.schema.json`). Coverage is the share of the 3,765 rows with a value.

| Target field | Column | How it is filled | Coverage |
|---|---|---|---|
| id | `doc_id` | The dataset's `Uniq Id`, never a row number. Every private citation uses it | 100% |
| title | `title` | `Product Name` | 100% |
| brand | `brand` | Extracted from the title (the `Brand Name` column is empty); null means unknown | 54.2% (2,041 rows, 149 brands) |
| category | `sub_category`, `category_path` | Level 1 of `Category`, and the full path | 100% |
| price | `price` | `Selling Price`, parsed to USD | 99.5% (3,745 rows) |
| rating | `rating` | Always null: not in the data. A rating may only come from `web.search` with a source link | 0% |
| features | `features_text` | `About Product`, with Amazon's fixed sentence removed; an empty string when nothing is left | 96.5% non-empty |
| ingredients | `ingredients` | Always null: not in the data | 0% |
| (added) | `min_age_years` | Minimum recommended age from `Product Specification`, months converted to years | 78.3% (2,949 rows) |
| (added) | `piece_count` | Piece count from the title only | 13.2% (497 rows) |
| (added) | `price_per_piece` | `round(price / piece_count, 2)` | 13.1% (494 rows) |
| (added) | `price_outlier`, `price_missing` | Flags, see section 4 | 100% |
| (added) | `asin`, `product_url` | ASIN from `/dp/<ASIN>` in the product URL (the `Asin` column is empty) | 100% |

`brand`, `rating` and `ingredients` are never filled with guesses (CLAUDE.md, hard rule 4).

## 4. Cleaning and extraction

Code: `src/voice_aisle_agent/data/extractors.py`, called by `build_products.py`. Evidence and samples: `docs/findings/2026-11-17-extraction-quality.md`.

- **Price.** The text must start with a dollar sign. Spaces inside an amount are ignored (`$ 9 . 99`). When the amount appears twice the first is kept, and for a range the lower one. "Total price:", "from N sellers", "Currently unavailable." and shipping text give no price (20 rows).
- **Flags instead of deletion.** `price_outlier` is true above $200 or below $1 (36 rows: 35 above, 1 below) and `price_missing` is true for the 20 rows without a price. Flagged rows stay in the table and in the index, but `rag.search` leaves them out unless the request sets `include_flagged`. 3,709 rows are visible by default.
- **Minimum age.** `Product Specification` has its whitespace stripped (`Manufacturerrecommendedage:36months-10years`), so the parser reads it whitespace-insensitively, takes the lower end of a range and converts months to years (36 months gives 3). A 20-row sample read correctly. The text of the title and About Product gives a second age (`min_age_years_from_text`, not stored); the age guardrail uses the higher of the two (`docs/safety.md`). 317 products have a specification age under one year, and some of those are wrong at the source (section 9).
- **Brand.** A single first word is a brand only if it is in a curated list of 77 words in `config/slice.yaml`. Otherwise a two-word phrase that starts at least 5 titles is a brand, unless its first word is a number or a generic word (Wooden, Magnetic, Plush). A phrase ending in "&" or "and" is completed ("Melissa & Doug"), and 12 longer names are listed. In the checks no extracted brand was a wrong maker, but some are a licence (Disney, Marvel), so the comparison table labels the column "brand or licence". The rules prefer unknown to wrong.
- **Piece count.** From the title only. Counts from About Product were wrong in 6 of 25 samples (cross-sold products, component counts, marketing text).
- **Features.** Amazon's sentence "Make sure this fits by entering your model number." is removed. 133 rows (3.5%) have no features text and are embedded on the title alone.
- **Missing values.** pandas reads missing parquet values as NaN or `<NA>`. Anything that returns products (such as `rag.search`) goes through `data/products_io.py`, which turns them into `None`.

`build_products.validate_products` checks every rule of the contract before the file is written. The build also writes `quality_report.json` (counts and coverage) and `manual_review_sample.csv` (15 random titles per sub-category).

## 5. Unit normalization: price per piece

The assignment suggests normalizing units, for example price per ounce. Toys are sold by the piece, not by weight, so the comparison table shows **price per piece** instead.

- It exists only when both the price and a piece count exist: 494 products (13.1%). Coverage is high where it matters and low elsewhere: Puzzles 68% (248 of 364), Building Toys 50% (104 of 207), Play Vehicles 10%, every other sub-category 9% or less. The answer never promises it for other categories (`docs/findings/2026-11-22-price-per-piece-coverage.md`).
- The stored value is rounded to cents. 51 of the 494 show one cent or less (2 round to $0.00 and 49 to $0.01), mostly 500- to 2,000-piece puzzles, so the stored value cannot tell them apart. A display that computes `price / piece_count` from the two stored fields with more digits keeps them comparable without rebuilding the table; the open choice is on #60.
- When a live price replaces the catalog price, the answerer recomputes the price per piece from the live price.

## 6. Quality checks

| Check | What it found |
|---|---|
| Manual check of 150 titles (15 per sub-category, seed 7), read by Diana | 113 fine (75%), 11 not a toy (7%), 10 borderline, 5 in the wrong sub-category, 6 with a wrong minimum age and 5 to check (`docs/findings/2026-11-17-slice-quality.md`) |
| Extraction samples (70 fresh rows, seed 11) and the whole brand list | Price and ASIN tables reproduce; all 20 ages parsed as written; all 20 sampled brands right (after the Mega split); all 20 title piece counts plausible, with one wrong count found later (section 9) |
| Unit tests | Extractors, the build, the filters and the index run in `tests/unit/` without keys; the integration tests rebuild the slice when the CSV is present |

None of these compared a value with the live product page.

## 7. Indexing

Code: `src/voice_aisle_agent/indexing/build_index.py`, run by `make index` (`scripts/build_index.sh --test-queries`). Evidence: `docs/findings/2026-11-20-index-build.md`, `docs/decisions/003-embedding-model.md`.

- **What is embedded:** the title, a blank line, then `features_text` (the title alone when there is no features text). The data has no reviews, so the assignment's "review snippets" have nothing to add, and `reviews.parquet` is not built.
- **One collection, every row:** 3,765 vectors (flagged rows included, so a request with `include_flagged` can still find them), in `index/products.faiss`, with `doc_ids.json` in the table's order.
- **Model:** `BAAI/bge-small-en-v1.5` (384 dimensions, MIT licence), through sentence-transformers on CPU. Queries get the BGE prefix ("Represent this sentence for searching relevant passages: "); documents do not. Without the prefix, recall@5 drops from 0.421 to 0.381.
- **Store and score:** FAISS `IndexFlatIP` (exact search) over L2-normalized vectors, so the inner product is the cosine. `rag.search` reports `(cosine + 1) / 2` in [0, 1]; top hits sit between about 0.84 and 0.92, so the score is for ranking, not a relevance threshold.
- **Integrity:** `manifest.json` records the model, the dimension, the row count, the query prefix and the SHA-256 of `products.parquet`. `VectorIndex.load()` refuses an index built with another model, from a different products file, or whose `doc_ids.json` does not match the table's order.
- **Cost:** about 140 s to embed on 2 cloud vCPUs (72 s on an M4 laptop), 5.7 MB on disk, about 5 s to load, tens of milliseconds per query.
- **macOS:** faiss and torch each ship an OpenMP runtime, and two in one process crash. `scripts/build_index.sh` and the MCP server set `OMP_NUM_THREADS=1`.

## 8. At query time: filters, then vector search

`rag.search` (B1) applies the shared filters of `src/voice_aisle_agent/data/filters.py` (B8) to the products table first, then ranks only the surviving `doc_id`s with the index. Because the filter runs before the ranking, it never empties a `top_k` that had matches lower down.

| Filter | Default | Rule |
|---|---|---|
| `max_price`, `min_price` | none | A price filter drops products with no price |
| `child_age_years` | none | Keeps products whose `min_age_years` is at most this age |
| `exclude_unknown_age` | false | Drops products with no age; the retriever sets it for a child under 3 |
| `sub_categories` | all | Restricts to these of the ten names |
| `include_flagged` | false | Includes `price_outlier` and `price_missing` products |

The age guardrail (`agent/guardrails/age_safety.py`, B7) then works on the returned products (the higher of the two ages, small-parts text, high piece counts); see `docs/safety.md`.

## 9. Retrieval quality

Measured in B9 (`eval/results/retrieval-recall-2026-11-22.md`): 30 queries written as a shopper would ask, three per sub-category, judged by hand from a pooled set (1,126 judgments, 461 relevant), plain vector search with no filters.

| Model | recall@5 | capped recall@5 | hit@5 | MRR@10 |
|---|---|---|---|---|
| bge-small (used) | 0.421 | 0.812 | 1.000 | 0.942 |
| all-MiniLM-L6-v2 | 0.369 | 0.770 | 0.933 | 0.887 |

bge-small is better on 10 queries, worse on 6 and tied on 14: a direction, not a significant difference. Standard recall@5 is low because 21 of the 30 queries have more than 5 relevant products; capped recall@5 (relevant in the top 5 out of at most 5) says how much of what the shopper sees is right. The failures are mostly specifications and numbers ("1:18 scale"), modifiers the embedding ignores, and plush drifting into other animals. Reproduce with `eval/retrieval/run_recall.py`.

The private-to-live matching of the retriever (B5) is measured separately in `docs/findings/2026-11-25-brand-and-title-matching.md` (`eval/retrieval/run_matching.py`).

## 10. Known limits

- **No rating, no reviews, no ingredients.** The table cannot answer "best rated", and the answer says so.
- **Brand is unknown for 46% of products.** Some extracted brands are licences, and some makers are missed (39 in the 150-title check).
- **Some source ages are wrong.** The specification gives the listing's range, and its lower end can be far too low: 29 products with 300 or more pieces are listed under 4 years (mostly 1,000-piece jigsaws at 1 year or less). The piece-count rule of the guardrail (#96) covers the parsed counts. K'NEX Turbo Jet says "Ages 7+" in the title and 7 months in the specification; the guardrail's higher-age rule handles it.
- **Piece counts come from the title only.** 186 products state a count elsewhere that is not read, and one title gives a wrong count: a puzzle storage mat "for up to 1,500 pieces" gets `piece_count` 1500 (`docs/findings/2026-11-17-extraction-quality.md`).
- **Price per piece is rounded to cents** (section 5).
- **Near-duplicate products:** 9 titles appear more than once (18 products), and some product lines differ only in a word.
- **Prices are from January 2020.** A current price can only come from `web.search`, with its link.

## 11. Reproduce

From a fresh clone (the full setup, including keys and the demo, is in `docs/SETUP.md`):

```bash
python3.11 -m venv .venv       # python3.12 also works
. .venv/bin/activate           # again in every new terminal; the Makefile uses the active Python
make setup                     # installs the package and the pinned dependencies into .venv
make data                      # downloads the CSV with kagglehub, writes data/processed/products.parquet and quality_report.json
make index                     # builds index/ (bge-small) and runs the five test queries
OMP_NUM_THREADS=1 python eval/retrieval/run_recall.py    # B9 metrics for the bge-small row only
```

The MiniLM row of section 9 needs a second index and both labels:

```bash
OMP_NUM_THREADS=1 python -m voice_aisle_agent.indexing.build_index \
    --model sentence-transformers/all-MiniLM-L6-v2 --index-dir index/minilm
OMP_NUM_THREADS=1 python eval/retrieval/run_recall.py --index bge-small=index --index minilm=index/minilm
```

`notebooks/01_ingest_toys.ipynb` shows the build's numbers step by step. Raw and processed data and the index are never committed (CLAUDE.md, hard rule 2).
