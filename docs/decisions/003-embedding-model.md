# 003 - Embedding model
Issue: [A14]   Owner: Lawrence   Date: 2026-11-20   Status: proposed (accepted when this pull request merges; Diana, who builds A6, confirms)

## Context

A6 builds the vector index over the 3,765 products. The model runs locally on laptop CPUs, so it must be small. The text we embed is the title plus the features text, which can be longer than 256 word pieces.

## Options considered

| Option | Notes from third-party benchmarks |
|---|---|
| **BAAI/bge-small-en-v1.5** | 384 dimensions, 512-token limit, permissive license; same vector size as MiniLM but higher retrieval quality |
| sentence-transformers/all-MiniLM-L6-v2 | fastest and smallest; lowest retrieval quality in several comparisons; cuts input after 256 word pieces |
| Qwen3-Embedding-0.6B and similar | higher retrieval scores, 1,024 dimensions and heavier to run on a laptop |
| Hosted embedding APIs | not considered: per-call cost, rate limits, and product text leaving the machine |

## Decision

1. **Use `BAAI/bge-small-en-v1.5`** through sentence-transformers, on CPU, with normalized vectors. `.env.example` records the choice in a comment at its end, and A6 uses this model whenever `EMBEDDING_MODEL` is empty.
2. Embed title plus features text. Products with no features text are embedded on the title alone.
3. Add the BGE instruction prefix "Represent this sentence for searching relevant passages: " to **queries only**, not to documents (as the BGE model cards suggest, according to a summary of the base model's card).
4. **Check it on our data in B9:** with the 20-query evaluation set, compare recall at 5 for bge-small and all-MiniLM-L6-v2 using the same index code. Keep bge-small unless MiniLM scores at least as high. Decide before 2026-11-26.
5. Report B9 recall per sub-category. About 16% of products in Learning & Education have no About Product text (3.5% over the whole slice), so they are found by title only.

## Evidence

Third-party comparisons read on 2026-11-20; none of them used our data:

- https://tokenmix.ai/blog/all-minilm-l6-v2-free-local-embedding-guide-2026 (MiniLM limits, bge-small as the same-size upgrade)
- https://www.maximem.ai/blog/best-embedding-models-2026 (English retrieval scores)
- https://adityarajsingh.com/best-local-embedding-model/ (bge-small against larger models)
- https://supermemory.ai/blog/best-open-source-embedding-models-benchmarked-and-ranked/ (query prefix)

## Not verified

- No model was run on our products: the environment where this note was drafted cannot reach Hugging Face. Diana runs the first build and B9 gives the real comparison.
- Build time on a laptop CPU (a guess: minutes for 3,765 products), and the license text of the model.
- How much the query prefix helps on product titles.

## Consequences

Changing the model means changing `EMBEDDING_MODEL` and rebuilding the index with `make index`; vectors from different models cannot be mixed.
