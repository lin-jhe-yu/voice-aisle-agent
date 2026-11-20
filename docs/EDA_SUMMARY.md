# EDA Summary: Amazon Product Dataset 2020 (PromptCloud sample)

Evidence behind the data decisions in `docs/PLAN.md`. All numbers were computed with pandas on the shared CSV. "Noise" and "outlier" measures are heuristics and were not fully reviewed by hand.

## 1. The file

- `marketing_sample_for_amazon_com-ecommerce__20200101_20200131__10k_data.csv`, crawled January 2020.
- **10,002 rows, 28 columns.** `Uniq Id` is unique for every row; there are no duplicate rows.
- The Kaggle page says the sample has 30K records, but the file has 10,002. We could not explain the difference.
- The instructor confirmed that this 2020 dataset is the required corpus.

- A second run of `notebooks/00_eda_amazon_2020.ipynb` (Colab, 2026-11-17) reproduced every number in this summary (all 20 checks passed). It downloaded the dataset through kagglehub as version 1.
- To reproduce the numbers, run that notebook; its last cell checks them against this file. The notebook is committed with its outputs so a reader can see where each number comes from. It is a reference notebook, not an issue deliverable.

## 2. Columns

**Completely empty (13 columns, 100% missing):** Asin, Brand Name, Quantity, List Price, Product Details, Dimensions, Color, Ingredients, Direction To Use, Size Quantity Variant, Sku, Stock, Product Description. `Upc Ean Code` is 99.7% missing.

**Usable columns (share missing):** Product Name (0%), Category (8.3%), Selling Price (1.1%), About Product (2.7%), Product Specification (16.3%), Technical Details (7.9%), Shipping Weight (11.4%), Model Number (17.7%), Product Url (0%), Image (0%).

**There is no rating and no review column.** The assignment's target schema asks for `rating`, `brand`, and `ingredients`; this dataset cannot fill them. We keep them as null / "unknown" and never fabricate them.

## 3. Categories

`Category` is a hierarchy joined with `|`, for example `Toys & Games | Puzzles | Jigsaw Puzzles`.

| Top level | Rows |
|---|---|
| Toys & Games | 6,662 |
| (no category) | 830 |
| Home & Kitchen | 708 |
| Clothing, Shoes & Jewelry | 630 |
| Sports & Outdoors | 540 |
| Baby Products | 214 |
| Arts, Crafts & Sewing | 124 |
| Office Products | 77 |

Household Cleaning (the assignment's example) has about 103 keyword matches, most of them unrelated. Home & Kitchen is mostly children's bedding, furniture, and decor, with few kitchen products.

## 4. The slice we use

Toys & Games, **ten sub-categories, 3,765 rows**, listed in a config file.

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

Coverage by group (percent of rows):

| Field | Core six (2,389) | Added four (1,376) | All ten (3,765) |
|---|---|---|---|
| id, title, category | 100 | 100 | 100 |
| price parsed | 99 | 100 | 99.6 |
| About Product (features) | 95 | 99 | 96 |
| Minimum age parsed | 73 | 88 | 78 |
| Price + features + category all present | 95 | 99 | 96 |
| ... and age | 72 | 88 | 78 |
| Price outlier (above $200 or below $1) | 1.2 | 0.6 | 1.0 |
| ASIN extractable from `Product Url` | 100 | 100 | 100 |
| Piece count (title + About Product) | - | - | 16 |
| Brand, rating, ingredients | 0 | 0 | 0 |

Candidate counts for typical demo queries (enough candidates for a top-3 comparison and for "missing product" tests):

| Query | Candidates |
|---|---|
| Games & Accessories, price <= $25 | 499 |
| Board Games, price <= $25, min age <= 8 | 95 |
| Science Kits, price <= $30 | 88 |
| Science Kits, price <= $30, min age <= 10 | 46 |
| Jigsaw puzzles with a piece count, price <= $20 | 139 |
| Jigsaw puzzles of exactly 1000 pieces | 72 |
| Baby & Toddler Toys, min age <= 3 | 129 |
| Building Toys, min age <= 6, price <= $30 | 85 |
| Arts & Crafts, age 5-10, price <= $20 | 109 |
| Plush, price <= $20, min age <= 3 | 251 |
| Dolls, price <= $25, min age <= 5 | 178 |
| Play Vehicles, price <= $20 | 118 |
| Action figures, price <= $20, min age <= 8 | 115 |
| Any product with min age <= 2 (core six: 260) | 594 |

## 5. Data quirks to handle

1. **Age text has no whitespace.** `Product Specification` often looks like `...|Manufacturerrecommendedage:36months-10years`. Formats seen: `4yearsandup`, `4-8years`, `36months-10years`, `2-8months`. Parse it whitespace-insensitively, convert months to years. See `docs/reference/age_parser_reference.py` (checked on this CSV: 78.3% coverage on the slice).
2. **The `Asin` column is empty**, but every row's `Product Url` contains `/dp/<ASIN>`.
3. **About Product starts with a fixed sentence** ("Make sure this fits by entering your model number.") that should be removed before embedding.
4. **Prices** contain symbols and a few outliers (maximum $5,332). 35 slice rows cost more than $200, one costs less than $1, and 16 have no price.
5. **Piece counts are rare in titles.** Price per piece applies to a minority of products, mostly puzzles.
6. **About 22% of the slice has no minimum age.** The safety rules must handle unknown age explicitly.
7. **Safety text is scarce:** only 18 "small parts" and 16 "choking" mentions in all of Toys & Games, so safety checks must be rule-based on age, not on the data's warnings.

## 6. Items that are not children's toys

The slice contains some odd items. Examples seen in samples: lab equipment (an ultrasonic generator at $5,332, an electron tube set at $872), classroom microscope slides, wall posters filed under figures and crafts, a slot-car model, HO-scale train sets, and collector items with minimum age 13-15 (for example a Joker figure rated 15+).

We decided **not** to exclude them with rules. A keyword rule for "maybe not a toy" flagged 85 rows (2.3%) and included many real toys (a Mickey Mouse puzzle cube sold as a "Party Favor", Hot Wheels pencils). Instead we:

- flag price outliers and missing prices and exclude them from retrieval by default;
- sample 15 titles per sub-category by hand (issue A4);
- rely on the age guardrail (issue B7);
- use the odd items as adversarial evaluation cases (issue B12).

## 7. Decisions

| Decision | Reason |
|---|---|
| Use the 2020 dataset | Required by the assignment and the instructor; it has the product text that RAG needs |
| Toys & Games, ten sub-categories, 3,765 rows | Coherent "pick a toy by age and budget" theme; the added four have the best age coverage and almost no noise; toddler-gift candidates more than double |
| Sub-categories in a config file | Add or drop one by editing one line and rebuilding |
| One index | The data is small; rollback means changing the config and rebuilding |
| Flags, not deletion, for outliers | Reversible; the odd items are useful test cases |
| `Uniq Id` as the citation id | Row numbers change after filtering |
| Rating stays null | Not in the data; if needed it comes only from `web.search` with a source link |

Not used: the 2023 asaniczka dataset (1.43M rows). It has ratings (about 91% non-zero), price, review counts, and a flat list of 248 categories, but no product text, no brand, and no ingredients, so embeddings would rely on titles only. Its crawl is from September 2023, almost three years after this one, so joining ratings by ASIN could mix different moments. It stays in the Backlog as an optional rating join and scalability test.

Sub-categories checked and not added: Hobbies (age coverage 44%, many RC parts), Party Supplies (70% party items), Dress Up & Pretend Play (costumes sized by clothing), Novelty & Gag Toys, Kids' Electronics (only 105 rows), Collectible Toys (collector-oriented), Sports & Outdoor Play (weaker age coverage, higher prices), and the other top-level categories (age coverage around 10-17%).

## Update 2026-11-19: price parsing and piece counts

The EDA counted a price as the first number anywhere in the text, so "from 4 sellers" counted as $4. The build now requires the price to start with a dollar sign (see docs/findings/2026-11-17-extraction-quality.md). In the 3,765-product slice that changes 4 rows: 20 prices are missing (not 16) and price coverage is 99.5% (not 99.6%). The build also counts pieces from the title only (13.2%, not 16.2%), because counts from About Product were wrong too often. notebooks/00_eda_amazon_2020.ipynb still uses the first-number rule, so its numbers are the EDA's; the build's numbers are in notebooks/01_ingest_toys.ipynb.
