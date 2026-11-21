# Retrieval recall on the labelled queries (2026-11-21)

30 queries, 462 relevant labels, plain vector search over the 3,765-product catalog (no metadata filters). Small catalog, hand-judged pool: read the numbers as a comparison, not a benchmark.

**Result: keep bge-small.** It scores higher on every overall metric (recall@5 0.796 vs 0.753, hit@5 1.000 vs 0.933, MRR@10 0.925 vs 0.887) and is better on 10 queries, worse on 6, tied on 14. Decision 003 keeps bge-small unless MiniLM scores at least as high, so nothing changes. With 30 queries the gap is small; it is a direction, not a significant difference.

## How it was measured

- **Queries:** 30 in `eval/retrieval/queries.json`, three per sub-category, written as a shopper would ask (needs such as "bath toys for a toddler", plus a few named products and specs such as "1:18 scale die-cast model car").
- **Relevance:** judged by hand from a pool per query (top 10 of bge-small, MiniLM, and TF-IDF, plus products whose title matches a keyword pattern for the need): 1,126 judgments, 462 relevant (median 12 per query, from 1 to 58). A product is relevant if it meets the query's `need` sentence. Products outside the pool count as not relevant, so recall is measured against what the pool found. First pass by Claude; Diana confirmed it by spot-checking five queries and the borderline calls (see `queries.json`).
- **Metrics** (defined in `run_recall.py`): recall@5 = relevant in the top 5 / min(relevant, 5); hit@5 = any relevant in the top 5; MRR@10.
- **Search:** plain vector search with no metadata filters, so price and age in the query text are not enforced (that is the job of the filters, B8/B1).
- **Indexes:** `make index` (bge-small, with the BGE query prefix) and the same build with `--model sentence-transformers/all-MiniLM-L6-v2 --index-dir index/minilm`. Reproduce with the command at the top of `run_recall.py`.

## Overall

| Index | Model | recall@5 | hit@5 | MRR@10 |
|---|---|---|---|---|
| bge-small | `BAAI/bge-small-en-v1.5` | 0.796 | 1.000 | 0.925 |
| minilm | `sentence-transformers/all-MiniLM-L6-v2` | 0.753 | 0.933 | 0.887 |

## recall@5 by sub-category

| Sub-category | Queries | bge-small | minilm |
|---|---|---|---|
| Arts & Crafts | 3 | 0.80 | 0.93 |
| Baby & Toddler Toys | 3 | 1.00 | 0.93 |
| Building Toys | 3 | 0.82 | 0.67 |
| Dolls & Accessories | 3 | 0.80 | 0.67 |
| Games & Accessories | 3 | 0.60 | 0.67 |
| Learning & Education | 3 | 0.80 | 0.73 |
| Play Vehicles | 3 | 0.60 | 0.67 |
| Puzzles | 3 | 0.67 | 0.60 |
| Stuffed Animals & Plush Toys | 3 | 0.87 | 0.73 |
| Toy Figures & Playsets | 3 | 1.00 | 0.93 |

## Per query (recall@5)

| Id | Query | Relevant | bge-small | minilm |
|---|---|---|---|---|
| q01 | sticker activity set for a preschooler | 58 | 0.80 | 0.80 |
| q02 | modeling dough or clay for kids | 15 | 1.00 | 1.00 |
| q03 | bracelet or jewelry making kit for girls | 17 | 0.60 | 1.00 |
| q04 | rattle for a newborn baby | 38 | 1.00 | 1.00 |
| q05 | bath toys for a toddler | 25 | 1.00 | 1.00 |
| q06 | stacking rings toy for a one year old | 14 | 1.00 | 0.80 |
| q07 | magnetic building tiles | 18 | 1.00 | 1.00 |
| q08 | LEGO race car building set | 3 | 0.67 | 0.00 |
| q09 | wooden building blocks for toddlers | 17 | 0.80 | 1.00 |
| q10 | clothes for an 18 inch doll | 6 | 0.80 | 0.80 |
| q11 | Barbie doll | 32 | 1.00 | 0.80 |
| q12 | wooden dollhouse furniture | 5 | 0.60 | 0.40 |
| q13 | chess set | 13 | 0.60 | 1.00 |
| q14 | card game for family game night | 33 | 0.60 | 1.00 |
| q15 | trivia board game for adults | 5 | 0.60 | 0.00 |
| q16 | science experiment kit for a 9 year old | 34 | 1.00 | 1.00 |
| q17 | coding robot that teaches kids programming | 5 | 0.60 | 0.80 |
| q18 | telescope for kids to look at the stars | 9 | 0.80 | 0.40 |
| q19 | wooden train set compatible with BRIO | 22 | 0.80 | 1.00 |
| q20 | 1:18 scale die-cast model car | 2 | 0.50 | 0.50 |
| q21 | big plastic dump truck for the sandbox | 2 | 0.50 | 0.50 |
| q22 | 1000 piece jigsaw puzzle of a world map | 2 | 0.50 | 0.50 |
| q23 | floor puzzle for a 3 year old | 11 | 1.00 | 0.80 |
| q24 | 3D wooden puzzle | 4 | 0.50 | 0.50 |
| q25 | Pusheen cat plush | 6 | 1.00 | 0.80 |
| q26 | soft teddy bear | 35 | 0.60 | 0.40 |
| q27 | plush dinosaur for a 2 year old | 10 | 1.00 | 1.00 |
| q28 | WWE wrestling action figure | 13 | 1.00 | 1.00 |
| q29 | realistic shark or ocean animal figure | 1 | 1.00 | 1.00 |
| q30 | Fortnite action figure | 7 | 1.00 | 0.80 |

## Where bge-small misses

Read from the top 5 of the queries at 0.6 or below:

1. **Numbers and specs are weak signals.** "1:18 scale die-cast model car" returns 1:24 cars and Pixar die-casts; "1000 piece jigsaw puzzle of a world map" returns 1000-piece puzzles of other pictures, and only one world map in the top 5. The embedding matches the number and the category, not the detail that matters.
2. **A modifier beats the object.** "3D wooden puzzle" returns flat wooden puzzles; "wooden dollhouse furniture" returns 18-inch doll furniture; "chess set" returns Chessex dice (the brand name looks like "chess").
3. **Broad plush queries drift.** "soft teddy bear" puts a Nala plush and a Pusheen cat in the top 5 after three teddy bears.

MiniLM finds no relevant product at all in the top 5 for "LEGO race car building set" (Mega Bloks and Green Toys cars instead) and "trivia board game for adults" (math bingo games); bge-small gets two and three.

## What to do with it

- Keep bge-small (decision 003).
- B5 (hybrid retrieval): a keyword signal would fix the spec and brand cases above ("1:18", "world map", "chess"); TF-IDF ranks the two 1:18 cars 1st and 5th, where bge-small has one in its top 5.
- B3/B4: turn specs the catalog has as fields (price, age) into filters instead of leaving them in the query text.
- The metric is on a 3,765-product catalog with labels from a pool; with 30 queries, a difference of a few hundredths is noise.
