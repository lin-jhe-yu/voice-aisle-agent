# Index build: one FAISS collection over the 3,765 products
Issue: [A6]   Owner: Diana (dianachen1013)   Date: 2026-11-20   Status: final

## Question

Can one script build a single vector collection from the configured slice, how big and how slow is it, and do sensible queries find sensible products?

## Method

- `make index` (which runs `scripts/build_index.sh --test-queries`) on `data/processed/products.parquet` built by `make data` from PR #38 (3,765 rows; products file SHA-256 `bf93686b…6fc4`, after the A5 fixes of #61). A rebuild after those fixes and the transformers pin gave the same five rankings (136.8 s).
- Model `BAAI/bge-small-en-v1.5` (decision 003) through sentence-transformers 6.2.0 (with transformers pinned to 5.22.1) on CPU: a cloud Linux machine with 2 vCPUs, no GPU. A laptop is likely faster; this time is an upper bound for a small machine, not a laptop measurement.
- Store: FAISS 1.15.1 `IndexFlatIP` (exact search) over L2-normalized vectors, so the inner product is the cosine similarity.
- Five test queries (`TEST_QUERIES` in `build_index.py`), top 5 each, no filters. Each names the sub-category a sensible result should come from. This is a sanity check; recall is measured in B9.

## Result

| Measure | Value |
|---|---|
| Vectors | 3,765 (every row, flagged ones included) |
| Dimensions | 384 |
| Embedded on title only (no features text) | 133 (3.5%) |
| Embedding time | 142 s (2 vCPUs); 162 s for the whole command |
| Index size on disk (`index/`) | 5.7 MB |
| Model download, first run only | about 130 MB into the Hugging Face cache |
| Loading the index and model | about 5 s |
| One query, with a filter | about 36 ms |

| Query | Top 5 in the expected sub-category | Top result |
|---|---|---|
| science experiment kit for a 9 year old | 5 / 5 Learning & Education | Hey! Play! Kids Science Kit (`be1258445c0468576e367ed75725ac64`) |
| wooden jigsaw puzzle for a toddler | 4 / 5 Puzzles (the fifth is a Crayola wooden puzzle filed under Learning & Education) | Melissa & Doug wooden jigsaw, 24 pieces (`92216d90be4aee83bfc0e59b6daf29b4`) |
| soft plush unicorn as a gift | 5 / 5 Stuffed Animals & Plush Toys | Wild Republic unicorn plush (`ad57d69f3819f45a4305dc8fd4f48e94`) |
| family board game for game night | 5 / 5 Games & Accessories | Hey! Play! 7-in-1 wooden board game set (`8e0894168289ee09d6709674ae3545a9`) |
| LEGO set with a fire truck | 4 / 5 Building Toys | LEGO Hidden Side stunt truck (`1ecf3e175dc3f7e51d3fa8dc8604cdd7`) |

The catalog has **no LEGO fire truck** (no title contains both "LEGO" and "fire"). The index still returns its nearest neighbours: other LEGO sets and a non-LEGO fire truck. Retrieval always returns something, so the answerer must say when nothing matches; this is a good "missing product" case for B12.

Filtered search works as `rag.search` will use it: the metadata filters run on the products table first, and only the surviving `doc_id`s are searched. "plush dinosaur for a 2 year old under 15 dollars" with price ≤ $15, minimum age ≤ 2, and flagged rows excluded (279 products left) returned five plush toys, the top two dinosaurs.

Scores sit in a narrow band: every top-5 score above is between 0.84 and 0.90. The score is `(cosine + 1) / 2`, as the contract asks for [0, 1], and bge-small cosines between a short query and a product text are mostly 0.6 to 0.8. A score is good for ranking, not as an absolute threshold for "relevant".

On macOS (checked by Matteo on a MacBook Air M4, Python 3.13) the build crashed with a segmentation fault as soon as embedding started, because faiss, torch, and scikit-learn each ship their own OpenMP runtime (`libomp`) and two of them in one process crash on the first multi-threaded call. With `OMP_NUM_THREADS=1`, which `scripts/build_index.sh` now sets by default, it builds and gives the same five rankings. The same applies to anything else that imports faiss and torch in one process: a direct `VectorIndex` search from Python segfaulted without it (found by Lawrence), and the MCP server sets it too.

## Decision or next step

1. Rebuild with `make index` whenever `products.parquet` or `EMBEDDING_MODEL` changes. `manifest.json` records the model and the products checksum; loading refuses an index built with another model, from a different products file, or whose `doc_ids.json` does not match the table's order.
2. B1 (`rag.search`, Matteo): load once with `VectorIndex.load()`, apply the filters on the products table, pass the surviving `doc_id`s as `allowed_doc_ids`, and take `score` as returned. Do not threshold on the score without measuring first.
3. B9: compare bge-small with all-MiniLM-L6-v2 on the 20 evaluation queries (decision 003), using `--model` and a second `--index-dir`.
4. B12: add a query for a product the catalog does not have (the LEGO fire truck above).
