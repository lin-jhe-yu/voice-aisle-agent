# Price per piece: who has it
Issue: [B8]   Owner: Diana (dianachen1013)   Date: 2026-11-22   Status: final

## Question

How many products have a price per piece, which sub-categories they are in, and is the figure usable in the comparison table?

## Method

`filters.price_per_piece_coverage()` on `data/processed/products.parquet` (3,765 products, built by `make data`). `price_per_piece` is `round(price / piece_count, 2)`, set only when the title gives a piece count and the product has a price (A5).

## Result

**494 of 3,765 products (13.1%) have a price per piece.** Issue #23 says "about 16%"; that was the figure before piece counts were read from the title only (A5).

| Sub-category | With price per piece | Products | Share |
|---|---|---|---|
| Puzzles | 248 | 364 | 68% |
| Building Toys | 104 | 207 | 50% |
| Play Vehicles | 22 | 210 | 10% |
| Learning & Education | 34 | 377 | 9% |
| Baby & Toddler Toys | 21 | 257 | 8% |
| Dolls & Accessories | 18 | 313 | 6% |
| Arts & Crafts | 24 | 539 | 4% |
| Games & Accessories | 11 | 645 | 2% |
| Toy Figures & Playsets | 8 | 358 | 2% |
| Stuffed Animals & Plush Toys | 4 | 495 | 1% |

Two products show **$0.00 per piece** after rounding to cents: Perler Beads Forest Animals Fuse Bead Kit, $8.99 for 2,000 beads (`af52cdd7cde02264eeb511188b53ec09`), and Perler Beads Creative Kid Bead Kit, $17.20 for 5,000 (`9e75025011222d326b1003974c8bf8ed`). Before rounding, 12 products cost less than one cent per piece. The median is $0.13.

## Decision or next step

1. Price per piece is a comparison for puzzles and building sets, where most products have it; elsewhere the column is mostly empty and the answerer should not rely on it.
2. The rounding that makes the two Perler kits $0.00 is proposed for `round(..., 4)` in #60; the code changes once that is agreed.
