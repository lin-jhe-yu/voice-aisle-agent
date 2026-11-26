"""Check the retriever's brand and title matching on the real catalog (issue B5).

Two checks, both on data/processed/products.parquet, the second also on the vector index:

1. Title matching (reconciliation). The catalog has no live results, so live titles are built from catalog titles in the shapes
   Google results take ("Amazon.com: ... : Toys & Games", "... : Target", "... - Walmart.com", a maker's page). A product's own
   title, cut to 4 to 10 words, must match it, also with one extra word a retailer might add. The same cut of another product of
   the same brand must not (the hardest case: the brand words are shared). Titles equal in their first 40 characters are skipped
   as negatives, since they are near-duplicates in the catalog.
2. The brand hint. Twelve topic and brand requests, each with the brand spelled right and misheard, are searched (top 10) with
   the topic only and with the brand in the query. The top 3 are counted for the brand and for a topic keyword, without and with
   `rank_by_brand`.

Usage:
    OMP_NUM_THREADS=1 python eval/retrieval/run_matching.py [--index index] [--products data/processed/products.parquet]
"""
from __future__ import annotations

import argparse
import random
import re

import pandas as pd

from voice_aisle_agent.agent.nodes.retriever import TITLE_MATCH_MIN, brand_in, rank_by_brand, title_score, titles_match

FORMATS = [("amazon.com", "Amazon.com: {} : Toys & Games"), ("target.com", "{} : Target"),
           ("walmart.com", "{} - Walmart.com"), ("melissaanddoug.com", "{}")]
EXTRA_WORDS = ["Edition", "Gift", "Multicolor", "New", "Classic", "Bundle", "Assorted"]

# (topic, brand, misheard brand, topic keyword in a relevant title)
BRAND_REQUESTS = [
    ("stacking cups", "Melissa and Doug", "Melissa and Dug", r"stack"),
    ("building set", "Lego", "Leggo", r"build|brick|lego|construct"),
    ("jigsaw puzzle", "Ravensburger", "Ravens burger", r"puzzle"),
    ("plush teddy bear", "GUND", "Gun", r"plush|bear|stuffed|teddy"),
    ("crayons", "Crayola", "Cray ola", r"crayon"),
    ("toy car", "Hot Wheels", "Hot Weels", r"car|vehicle|truck"),
    ("doll", "Barbie", "Barbee", r"doll"),
    ("puzzle", "Buffalo Games", "Buffalo Game", r"puzzle"),
    ("vinyl figure", "Funko", "Funco", r"figure|pop"),
    ("science kit", "Learning Resources", "Learning Resource", r"science|stem|experiment"),
    ("wooden train set", "Melissa and Doug", "Melissa an Dug", r"train"),
    ("stuffed animal", "Aurora", "Arora", r"plush|stuffed|animal"),
]


def _brand(value):
    return value if isinstance(value, str) else None


def _cut(title: str, words: int) -> str:
    """The start of a title, up to the first bracket, comma, or ' - ', at most `words` words."""
    return " ".join(re.split(r"\s[\(\[,]|\s-\s|,", title)[0].split()[:words])


def title_pairs(df: pd.DataFrame, *, samples: int = 600, seed: int = 0) -> dict:
    rng = random.Random(seed)
    branded = df[df["brand"].notna()]
    exact, extra, negative = [], [], []
    for _, p in df.sample(samples, random_state=1).iterrows():
        words = rng.choice([4, 6, 8, 10])
        domain, fmt = rng.choice(FORMATS)
        brand, cut = _brand(p["brand"]), _cut(p["title"], words)
        if len(cut.split()) > len((brand or "").split()) + 1:                 # a cut that is only the brand names no product
            exact.append(title_score(p["title"], fmt.format(cut), private_brand=brand, live_domain=domain))
            extra.append(title_score(p["title"], fmt.format(f"{cut} {rng.choice(EXTRA_WORDS)}"), private_brand=brand,
                                     live_domain=domain))
        if brand:
            others = branded[(branded["brand"] == brand) & (branded["doc_id"] != p["doc_id"])
                             & (branded["title"].str[:40] != p["title"][:40])]
            for _, o in others.sample(frac=1, random_state=2).head(5).iterrows():
                live = fmt.format(_cut(o["title"], words))
                negative.append(titles_match(p["title"], live, private_brand=brand, live_domain=domain))
    return {"exact": exact, "extra": extra, "negative": negative}


def brand_ranking(df: pd.DataFrame, index) -> dict:
    by_id = df.set_index("doc_id")
    totals = {}
    for topic, brand, misheard, keyword in BRAND_REQUESTS:
        for spelling, said in (("right", brand), ("misheard", misheard)):
            def entries(query):
                return [{"doc_id": h.doc_id, "product": {"doc_id": h.doc_id, "title": by_id.loc[h.doc_id, "title"],
                                                         "brand": _brand(by_id.loc[h.doc_id, "brand"])}}
                        for h in index.search(query, top_k=10)]
            with_brand, topic_only = entries(f"{topic} {said}"), entries(topic)
            for method, ranked in (("topic only + rank_by_brand", rank_by_brand(topic_only, said)[0]),
                                   ("brand in query", with_brand),
                                   ("brand in query + rank_by_brand", rank_by_brand(with_brand, said)[0])):
                top = [e["product"] for e in ranked[:3]]
                count = totals.setdefault((method, spelling), [0, 0])
                count[0] += sum(brand_in(brand, p["brand"], p["title"]) for p in top)
                count[1] += sum(bool(re.search(keyword, p["title"], re.I)) for p in top)
    return totals


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--products", default="data/processed/products.parquet")
    parser.add_argument("--index", default="index")
    args = parser.parse_args()
    df = pd.read_parquet(args.products)

    pairs = title_pairs(df)
    for label, scores in (("same product, cut title", pairs["exact"]), ("same product, one extra word", pairs["extra"])):
        for threshold in (TITLE_MATCH_MIN, 0.67, 0.8):
            share = sum(s >= threshold for s in scores) / len(scores)
            print(f"{label:30} score >= {threshold:<4}: {share:6.1%} of {len(scores)}")
    negative = pairs["negative"]
    print(f"{'other product, same brand':30} matched     : {sum(negative) / len(negative):6.1%} of {len(negative)}")

    from voice_aisle_agent.indexing.build_index import VectorIndex     # loads the embedding model; only needed here
    total = len(BRAND_REQUESTS) * 3
    for (method, spelling), (brand_hits, topic_hits) in sorted(brand_ranking(df, VectorIndex.load(args.index)).items()):
        print(f"{method:32} {spelling:9} brand {brand_hits:2}/{total}  topic {topic_hits:2}/{total}")


if __name__ == "__main__":
    main()
