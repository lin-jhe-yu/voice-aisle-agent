# Slice quality: the 10 Toys & Games sub-categories
Issue: [A4]   Owner: Teammate1   Date: 2026-11-17   Status: draft (updated 2026-11-19 after review: price parsing, brand rules, piece counts)

## Question

What does the built products table look like (size, coverage, flags, duplicates), and what is wrong with the products in it?

## Method

- `python -m voice_aisle_agent.data.build_products` on the raw CSV (`marketing_sample_for_amazon_com-ecommerce__20200101_20200131__10k_data.csv`, 10,002 rows). The numbers are in `notebooks/01_ingest_toys.ipynb`, whose last cell checks them against `docs/EDA_SUMMARY.md`.
- Manual check: 15 random titles per sub-category (`data/processed/manual_review_sample.csv`, seed 7, 150 titles).
- **The reading below is a first pass written by Claude. A teammate has to read the same 150 titles, correct this list, and change the status to final.** Nobody has confirmed it yet.

## Result

### Size and coverage (3,765 products)

| Sub-category | Rows |
|---|---|
| Games & Accessories | 645 |
| Arts & Crafts | 539 |
| Stuffed Animals & Plush Toys | 495 |
| Learning & Education | 377 |
| Puzzles | 364 |
| Toy Figures & Playsets | 358 |
| Dolls & Accessories | 313 |
| Baby & Toddler Toys | 257 |
| Play Vehicles | 210 |
| Building Toys | 207 |

| Field | Percent of rows |
|---|---|
| price parsed | 99.5 |
| features text (About Product, cleaned) | 96.5 |
| minimum age | 78.3 |
| price, features, and age all present | 78.0 |
| brand (best effort) | 54.2 |
| piece count (from the title only) | 13.2 |
| ASIN | 100.0 |

Flags: 36 `price_outlier` (35 above $200, 1 below $1) and **20** `price_missing`. All rows are kept.

The 20 missing prices are not numbers: 9 say "Total price:", 4 are empty, 3 say "from N sellers", 2 say "Currently unavailable.", and 2 are shipping text. The first version of the build took the first number anywhere in the text, so "from 4 sellers" became $4 (and one puzzle got a price per piece of $0.01); a review caught it, and the price must now start with a dollar sign.

### Duplicates

9 titles repeat after normalizing (18 rows); 52 groups share their first 40 characters. Low enough to ignore for now; nothing is deduplicated.

### First-pass manual reading of the 150 titles

About 10 titles (7%) are clearly not toys, and about 8 more (5%) are borderline.

| Kind | Examples seen |
|---|---|
| Clearly not a toy | a T-shirt (Games), a Bluetooth speaker (Baby & Toddler), a classical guitar package at $136 and a DVD (Learning), a backpack (Stuffed Animals), a magnet (Toy Figures), themed pencils (Play Vehicles), a mobile wallet and chalkboard clips (Arts & Crafts), a foam hopscotch mat (Puzzles) |
| Borderline | desk globes at $100 and $110 and a $165 classroom fraction tower (Learning), model train track and a slot car (Play Vehicles), a blank poster puzzle for crafting (Puzzles), a bulk classroom art set (Arts & Crafts) |
| Wrong sub-category | an action figure filed under Dolls |
| Odd price | a $99 wooden block set, a $435 LEGO Technic set (a real toy, flagged as an outlier) |
| Suspicious age | many plush toys show a minimum age of 0.0 to 0.2 years; a game at 0.0; a 62-piece building set at 0.5; a slot car at 0.7 |

## Decision or next step

1. A teammate completes the manual check on the same 150 titles (fill the `problem` column), corrects the list above, and sets the status to final.
2. No rule-based exclusion for non-toys (decision recorded in `docs/PLAN.md`). Use the odd items as adversarial cases in B12 (for example a guitar or a T-shirt returned for a "toy" request).
3. Plush and other items with a minimum age near 0 need explicit handling in the age guardrail (B7). See the extraction note for the second age source.
4. Re-run the build and this check whenever `config/slice.yaml` changes.
