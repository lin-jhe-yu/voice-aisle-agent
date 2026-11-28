# Brand and title matching in the retriever
Issue: [B5]   Owner: Diana (dianachen1013)   Date: 2026-11-25   Status: final

## Question

1. How should the retriever use the brand the user said, now that `rag.search` always returns `top_k` results (no score threshold) and speech recognition mishears brand names?
2. When is a live `web.search` result the same product as a private one? The skeleton required every word of the Amazon title in the live title, which a short live title never has.

## Method

- **Code:** `brand_in`, `rank_by_brand`, `title_score`, `titles_match`, and `reconcile` in `src/voice_aisle_agent/agent/nodes/retriever.py`. Unit tests in `tests/unit/test_retriever_matching.py` (36 tests; nine mutations of the matching rules each made tests fail).
- **Real data:** `OMP_NUM_THREADS=1 python eval/retrieval/run_matching.py`, on `data/processed/products.parquet` (3,765 products) and the bge-small index (decision 003).
- **Brand hint:** twelve requests (a topic and a brand from the catalog's most common brands, for example "stacking cups" and Melissa & Doug), each with the brand spelled right and misheard ("Melissa and Dug", "Leggo", "Hot Weels"). The misspellings are ours, in the style Ellie reported for `base.en` on #20, not recorded ASR output. For each request the top 3 of 10 results are counted: how many are the brand (exact or approximate, in the brand or the title) and how many have a topic keyword in the title.
- **Title matching:** the catalog has no live results, and no live title has been recorded yet, so live titles are built from catalog titles in the shapes Google results take: `Amazon.com: <title> : Toys & Games`, `<title> : Target`, `<title> - Walmart.com`, and a maker's page with no store name. 600 sampled products: their own title cut to 4 to 10 words (up to the first bracket, comma, or ` - `), also with one extra word a retailer might add ("Edition", "Gift"), must match; the same cut of up to five other products of the same brand must not. Pairs whose titles agree in their first 40 characters are left out of the negatives (catalog near-duplicates, see the 2026-11-17 slice-quality finding), and cuts that are only the brand are left out of the positives.

## Result

**Brand hint (top 3 of 10, 36 slots per row)**

| Search | Brand spelled | Brand in top 3 | Topic keyword in top 3 |
|---|---|---|---|
| Topic only, then brand products first | right | 10 | 34 |
| Topic only, then brand products first | misheard | 7 | 33 |
| Brand in the query (PR-2) | right | 33 | 31 |
| Brand in the query (PR-2) | misheard | 20 | 31 |
| **Brand in the query, then brand products first (this PR)** | right | **35** | 31 |
| **Brand in the query, then brand products first (this PR)** | misheard | **25** | 31 |

- Keeping the brand in the query is what brings the brand's products into the ten results; with the topic alone they are mostly not there to rank. This reverses the suggestion I made on #92 (search with the topic only): the measurement says keep the brand in the query.
- Moving the brand's products to the front adds 2 (right) and 5 (misheard) brand slots without losing topic slots.
- The off-topic slots are mostly a strong brand pulling in its other products: "stacking cups Melissa and Doug" still shows a Melissa & Doug bead set. A finer topic re-rank would need the topic-only score of each result, which `rag.search` does not return.
- The retry without the brand (PR-2) never ran: every one of the 24 queries returned 10 results. It only runs when the filters exclude everything, and then dropping the brand does not help.
- Approximate matching uses `difflib` ratio 0.85 on the normalized names. Brands of four letters or fewer must match exactly, so "Gun" does not find GUND (and "Ty" does not find "toy").

**Title matching**

| Live title | Matched at 0.6 | at 0.67 | at 0.8 |
|---|---|---|---|
| Same product, cut title (561) | 98.8% | 98.8% | 98.8% |
| Same product, one extra word (561) | 98.6% | 83.6% | 69.0% |
| Other product, same brand (1,583) | 4.2% (with the stricter bar when the brand is missing) | | |

- The score is the share of the live title's product words (no brand, store, category, or domain words) that the private title has. One extra word in a four-word live title gives 0.75, so a bar above 0.75 loses many true matches; 0.6 keeps them.
- Brand words are removed before counting. Otherwise two products of the same brand share two or three words for free ("Melissa & Doug Shape Sorting Cube" against the Counting Shape Stacker would score 0.6).
- Store and category words never count. A first version let "Amazon.com: Melissa & Doug : Toys & Games" match the stacker through the word "toy"; a unit test now covers it.
- Numbers must agree when both titles have them (500 against 1000 pieces scores 0), and a live title whose only product word is a model number of three or more digits matches ("LEGO 10696").
- The remaining false matches are mostly product lines with near-identical names (for example BePuzzled 3D crystal puzzles, "Areaware Minim Playing Cards" against "Areaware Plywood Playing Cards"). In the retriever the live query is the top product's own title, so most live results are about that product.

## Not verified

- No real `web.search` titles: no live Serper call has been made from this branch. The title shapes follow the allowed domains in the #64 README and common Google result titles.
- The misheard brands are our spellings, not recorded ASR output. C1 (real microphone) should repeat the brand table with real recordings.

## Real web.search titles (added 2026-11-28)

The first real titles came from the Gate 2 run (#99, `docs/findings/2026-11-26-text-e2e-gate.md`, six hits) and Matteo's smoke run on #20 (three queries). They are too few to re-measure the 0.6 bar, but they showed two cases the built titles did not cover:

- An Amazon video page with an empty snippet matched the private volcano kit at 0.8 (Gate 2 row 9a), so the live link pointed at a video page. Raising the bar would not have stopped it and would drop real store matches between 0.6 and 0.8.
- A Walmart brand page (`/c/brand/...`) carried a price that belongs to another product of the brand; title matching already rejected it.
- Store product pages matched as expected: the PlayGo walker at 1.0 (Amazon `/dp/`) and the Old Time Christmas Angels game at 0.667 (Walmart `/ip/`), both with an explicit `out_of_stock` that the answer did not show.

So `reconcile` now skips live results that cannot be one product's page (empty snippet, video, brand, category, collection, search, or home page) and carries `availability` and `live_domain` in each reconciled entry. The bar stays at 0.6.

## Decision or next step

- Keep the brand in the query and move the brand's products to the front (`rank_by_brand`), before the age policy's survivors are cut to three. The matched doc_ids are in the retriever step output under `brand_hint`.
- Reconcile with `title_score` at 0.6, or 0.8 when the known brand is missing from the live title; each live result is matched to at most one product, and `reconciled[].match_score` records the score.
- When more real `web.search` results are recorded (C1, rehearsals), check the title table against them and adjust `TITLE_MATCH_MIN` if needed.
