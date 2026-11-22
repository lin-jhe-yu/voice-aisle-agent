# Retrieval recall on the labelled queries (2026-11-22)

30 queries, 461 relevant labels, plain vector search over the 3,765-product catalog (no metadata filters). Small catalog, hand-judged pool: read the numbers as a comparison, not a benchmark.

**Result: keep bge-small.** It scores higher on every overall metric: recall@5 0.421 vs 0.369, capped recall@5 0.812 vs 0.770, hit@5 1.000 vs 0.933, MRR@10 0.942 vs 0.887. It is better on 10 queries, worse on 6, and tied on 14 (the same split for both recall measures). Decision 003 keeps bge-small unless MiniLM scores at least as high, so nothing changes. With 30 queries the gap is small: a direction, not a significant difference.

## How it was measured

- **Queries:** 30 in `eval/retrieval/queries.json`, three per sub-category, written as a shopper would ask (needs such as "bath toys for a toddler", plus a few named products and specs such as "1:18 scale die-cast model car").
- **Relevance:** judged by hand from a pool per query (top 10 of bge-small, MiniLM, and TF-IDF, plus products whose title matches a keyword pattern for the need): 1,126 judgments, 461 relevant (median 12 per query, from 1 to 58). A product is relevant if it meets the query's `need` sentence. Products outside the pool count as not relevant, so recall is measured against what the pool found. First pass by Claude; Diana confirmed it by spot-checking five queries and the borderline calls (see `queries.json`). After review, q22 was reworded to "world map jigsaw puzzle" (the catalog has no 1,000-piece world map) and one Barbie outfit sold without a doll was removed from q11.
- **Metrics** (defined in `run_recall.py`):
  - **recall@5**, standard: relevant in the top 5 / all relevant. 21 of the 30 queries have more than 5 relevant products, so their recall@5 cannot reach 1 (q01, with 58, can reach at most 0.086). It is the right measure of coverage, but its average is pulled down by the broad queries.
  - **capped recall@5**: relevant in the top 5 / min(relevant, 5). For queries with 5 or more relevant products it equals precision@5, so it says how much of what the shopper sees is right.
  - **hit@5**: any relevant in the top 5. **MRR@10**: 1 / rank of the first relevant product.
- **Search:** plain vector search with no metadata filters, so price and age in the query text are not enforced (that is the job of the filters, B8/B1).
- **Indexes:** `make index` (bge-small, with the BGE query prefix) and the same build with `--model sentence-transformers/all-MiniLM-L6-v2 --index-dir index/minilm`. Reproduce with the command at the top of `run_recall.py`.

## Overall

| Index | Model | recall@5 | capped recall@5 | hit@5 | MRR@10 |
|---|---|---|---|---|---|
| bge-small | `BAAI/bge-small-en-v1.5` | 0.421 | 0.812 | 1.000 | 0.942 |
| minilm | `sentence-transformers/all-MiniLM-L6-v2` | 0.369 | 0.770 | 0.933 | 0.887 |

## By sub-category

| Sub-category | Queries | bge-small recall@5 | bge-small capped | minilm recall@5 | minilm capped |
|---|---|---|---|---|---|
| Arts & Crafts | 3 | 0.19 | 0.80 | 0.23 | 0.93 |
| Baby & Toddler Toys | 3 | 0.23 | 1.00 | 0.21 | 0.93 |
| Building Toys | 3 | 0.39 | 0.82 | 0.19 | 0.67 |
| Dolls & Accessories | 3 | 0.48 | 0.80 | 0.40 | 0.67 |
| Games & Accessories | 3 | 0.31 | 0.60 | 0.18 | 0.67 |
| Learning & Education | 3 | 0.40 | 0.80 | 0.39 | 0.73 |
| Play Vehicles | 3 | 0.39 | 0.60 | 0.41 | 0.67 |
| Puzzles | 3 | 0.65 | 0.83 | 0.62 | 0.77 |
| Stuffed Animals & Plush Toys | 3 | 0.47 | 0.87 | 0.41 | 0.73 |
| Toy Figures & Playsets | 3 | 0.70 | 1.00 | 0.65 | 0.93 |

## Per query

| Id | Query | Relevant | bge-small recall@5 | bge-small capped | minilm recall@5 | minilm capped |
|---|---|---|---|---|---|---|
| q01 | sticker activity set for a preschooler | 58 | 0.07 | 0.80 | 0.07 | 0.80 |
| q02 | modeling dough or clay for kids | 15 | 0.33 | 1.00 | 0.33 | 1.00 |
| q03 | bracelet or jewelry making kit for girls | 17 | 0.18 | 0.60 | 0.29 | 1.00 |
| q04 | rattle for a newborn baby | 38 | 0.13 | 1.00 | 0.13 | 1.00 |
| q05 | bath toys for a toddler | 25 | 0.20 | 1.00 | 0.20 | 1.00 |
| q06 | stacking rings toy for a one year old | 14 | 0.36 | 1.00 | 0.29 | 0.80 |
| q07 | magnetic building tiles | 18 | 0.28 | 1.00 | 0.28 | 1.00 |
| q08 | LEGO race car building set | 3 | 0.67 | 0.67 | 0.00 | 0.00 |
| q09 | wooden building blocks for toddlers | 17 | 0.24 | 0.80 | 0.29 | 1.00 |
| q10 | clothes for an 18 inch doll | 6 | 0.67 | 0.80 | 0.67 | 0.80 |
| q11 | Barbie doll | 31 | 0.16 | 1.00 | 0.13 | 0.80 |
| q12 | wooden dollhouse furniture | 5 | 0.60 | 0.60 | 0.40 | 0.40 |
| q13 | chess set | 13 | 0.23 | 0.60 | 0.38 | 1.00 |
| q14 | card game for family game night | 33 | 0.09 | 0.60 | 0.15 | 1.00 |
| q15 | trivia board game for adults | 5 | 0.60 | 0.60 | 0.00 | 0.00 |
| q16 | science experiment kit for a 9 year old | 34 | 0.15 | 1.00 | 0.15 | 1.00 |
| q17 | coding robot that teaches kids programming | 5 | 0.60 | 0.60 | 0.80 | 0.80 |
| q18 | telescope for kids to look at the stars | 9 | 0.44 | 0.80 | 0.22 | 0.40 |
| q19 | wooden train set compatible with BRIO | 22 | 0.18 | 0.80 | 0.23 | 1.00 |
| q20 | 1:18 scale die-cast model car | 2 | 0.50 | 0.50 | 0.50 | 0.50 |
| q21 | big plastic dump truck for the sandbox | 2 | 0.50 | 0.50 | 0.50 | 0.50 |
| q22 | world map jigsaw puzzle | 2 | 1.00 | 1.00 | 1.00 | 1.00 |
| q23 | floor puzzle for a 3 year old | 11 | 0.45 | 1.00 | 0.36 | 0.80 |
| q24 | 3D wooden puzzle | 4 | 0.50 | 0.50 | 0.50 | 0.50 |
| q25 | Pusheen cat plush | 6 | 0.83 | 1.00 | 0.67 | 0.80 |
| q26 | soft teddy bear | 35 | 0.09 | 0.60 | 0.06 | 0.40 |
| q27 | plush dinosaur for a 2 year old | 10 | 0.50 | 1.00 | 0.50 | 1.00 |
| q28 | WWE wrestling action figure | 13 | 0.38 | 1.00 | 0.38 | 1.00 |
| q29 | realistic shark or ocean animal figure | 1 | 1.00 | 1.00 | 1.00 | 1.00 |
| q30 | Fortnite action figure | 7 | 0.71 | 1.00 | 0.57 | 0.80 |

## Where bge-small misses

Read from the top 5 of the queries with a capped recall@5 of 0.6 or below:

1. **Numbers and specs are weak signals.** "1:18 scale die-cast model car" returns 1:24 cars and Pixar die-casts. Before the review, "1000 piece jigsaw puzzle of a world map" returned 1000-piece puzzles of other pictures; reworded to "world map jigsaw puzzle", both models find both world maps. The embedding matches the number and the category, not the detail that matters.
2. **A modifier beats the object.** "3D wooden puzzle" returns flat wooden puzzles; "wooden dollhouse furniture" returns 18-inch doll furniture; "chess set" returns Chessex dice (the brand name looks like "chess").
3. **Broad plush queries drift.** "soft teddy bear" puts a Nala plush and a Pusheen cat in the top 5 after three teddy bears.

MiniLM finds no relevant product at all in the top 5 for "LEGO race car building set" (Mega Bloks and Green Toys cars instead) and "trivia board game for adults" (math bingo games); bge-small gets two and three.

## What to do with it

- Keep bge-small (decision 003).
- B5 (hybrid retrieval): a keyword signal would fix the spec and brand cases above ("1:18", "chess"); TF-IDF ranks the two 1:18 cars 1st and 5th, where bge-small has one in its top 5.
- B3/B4: turn specs the catalog has as fields (price, age) into filters instead of leaving them in the query text.
- The metric is on a 3,765-product catalog with labels from a pool; with 30 queries, a difference of a few hundredths is noise.
