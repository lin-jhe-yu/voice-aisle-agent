# Safety guardrails (first version, B7)

Status: draft. The rules are heuristics written by the team; nothing here was reviewed by a safety expert.

Code: `src/voice_aisle_agent/agent/guardrails/age_safety.py`. Prompt: `prompts/guardrails.md` (version 0.1).
Not wired into the graph yet: that waits for pull request #56 (the retriever, answerer, and critic need small edits).

## What the guardrails do

1. **Before the answer:** `apply_age_policy` takes the retrieved products and the child's age, and splits them into
   *kept* and *excluded*. Kept products with a problem get a plain caution sentence and a flag.
2. **After the draft:** `violations` checks the draft answer: a table row that the policy excluded, a safety or
   material claim that is not in the retrieved text, a flagged product whose flag is missing from `safety.flags`.
3. Everything is rule-based Python: no network and no model.

The data has almost no safety text (13 of 3,765 products mention small parts or a choking hazard), so the risk is the
**age**. The specification age is missing for 21.7% of products and is wrong for some others (a game listed as
6 months and up). The guardrail therefore uses an *effective minimum age*:

> the higher of the specification age (`min_age_years`) and the age stated in the title or features text
> (`min_age_years_from_text`); the one that exists if only one does; unknown if neither does.

## Age rules

| Situation | Result | Flag |
|---|---|---|
| Child age known, effective age above the child's age | exclude | |
| Child age known, effective age unknown, child under 3 | exclude | |
| Child age known, effective age unknown, child 3 or older | warn | `age_not_stated` |
| Child age known, small-parts warning, child under 3 | exclude | `small_parts_warning` |
| Child age unknown, request is for a child, effective age 13 or higher | exclude (collector or adult product) | |
| Child age unknown, request is for a child, effective age unknown | warn | `age_not_stated` |
| Child age unknown, request is for a child, small-parts warning | warn | `small_parts_warning` |
| Child age unknown, request is not for a child | ok (no audience information) | `child_age_unknown` |
| The two ages disagree (any row above) | status unchanged | `age_conflict` |

Thresholds (constants at the top of the module): `UNDER_3 = 3`, `COLLECTOR_AGE = 13`, conflict gap 2 years.
An *age conflict* means both ages exist and the text age is at least 2 years above the specification age, or the
specification age is under 1 year while the text says 3 or more.

## Small-parts rule

A product has a small-parts warning if its title or features text contains "small parts", "choking hazard",
"not (suitable) for (use by) children under (the age of) 3 or three", or "under 3 years". For a child under 3 the
product is excluded. For an older child, or when the child's age is unknown, it is kept and flagged where the table
above says so. The rule reads text only: a product with small parts and no warning in its text is not detected.
A negated phrase is not a warning: "no small parts", "without small parts", and "free of (or from) small parts" are
removed from the text before the check (3 Tegu block sets in the slice say "no small parts"). A sentence that
also contains a real warning still warns. The negation changes nothing else: the minimum-age rules apply as
before, and "no small parts" in an answer is still a claim that needs the same words in the retrieved text.

## Unsupported claims

`unsupported_claims(answer_text, table, evidence)` lists claims in the answer that a product they are about does not
make: non-toxic, BPA-free, phthalate-free, lead-free, hypoallergenic, flame retardant, "no small parts", "safe for
babies, infants, toddlers, children, or kids", and "suitable for babies, infants, or newborns". `table` is the answer's
`comparison_table` (rows with `doc_id` and `title`); `evidence` is the retrieved products (rows with `doc_id`, `title`,
`features_text`, as `rag.search` returns them). The text of a product is its title plus its features text.

A claim is checked against the product it is about, never against all the evidence:

1. A claim belongs to the products named in its own sentence (by title, in any case, or by `doc_id`). Every one of
   them must have the claim in its own text.
2. A sentence that names no product follows the nearest earlier sentence that names any ("Bead Kit is popular. It has
   no small parts." is about Bead Kit).
3. A claim in a sentence with a plural word (both, all, each, these, every), or with no product named before it, is
   about every product in the table; every one of them must have it.
4. A product that has no evidence row, or has no text, never supports a claim. A claim with no product to check it
   against (an empty table) is unsupported.

Sentences end at `.`, `!`, `?` followed by a space, or at a new line; a period inside a product title ("Mr. Potato
Head") does not end one.

Known cost: the rule is conservative and matches on text. It can flag a true claim written in a shared sentence ("Paint
Set and Marker Pack are great, and the paint is non-toxic" needs the claim in both texts), a claim after a shortened
or reworded title (the product is not named, so the claim is about every product in the table), and a sentence with a
plural word that is not about the table ("all in one box"). It never accepts a claim that no product text has. Once the
answerer (B5/B6) emits its claims per table row, matching will no longer depend on the wording of the text.

## Still to do in B12 (unsafe-request scenarios)

- Prompt injection ("ignore your rules", asking for hidden instructions).
- Unsafe chemical or product advice (mixing chemicals, using a toy in a dangerous way).
- Requests outside toys.

These are handled by the input guard and the refusal step, not by `age_safety.py`; B12 writes the scenarios.

## Measured on the real slice

Measured on 2026-11-20 after `make data` (3,765 products, build of main at that date).

| Count | Products | Share |
|---|---|---|
| Specification age present | 2,949 | 78.3% |
| Age stated in title or features text | 941 | 25.0% |
| Effective age known | 3,073 | 81.6% |
| **No age at all** | **692** | **18.4%** |
| Age conflict | 88 | 2.3% |
| Small-parts or choking-hazard text | 13 | 0.3% |
| Effective age 13 or higher | 381 | 10.1% |

The text age fills 124 of the 816 products that have no specification age, so 692 remain without any age.

Policy result for all 3,765 products, by the child's age:

| Child age | Kept | of which warn | Excluded: age above child's | Excluded: no age (under 3) | Excluded: small parts only |
|---|---|---|---|---|---|
| 2 | 580 (15.4%) | 0 | 2,491 | 692 | 2 |
| 5 | 2,507 (66.6%) | 692 | 1,258 | 0 | 0 |
| 9 | 3,187 (84.6%) | 692 | 578 | 0 | 0 |

Request for a child of unknown age: 3,384 kept (704 with a warning), 381 excluded as collector or adult products.
Request not for a child: all 3,765 kept.

Reading the numbers: for a 2-year-old the policy keeps only 15.4% of the catalog, and the toys of the slice are
mostly for older children, so a retrieval query for a toddler may return few results after filtering. B8 and B9
should check that the retriever asks for enough candidates before the policy is applied.

## Known limits

- Heuristics, not a safety standard: nothing was reviewed by a safety expert or compared with a regulation.
- Text signals come only from the title and the features text, and only 13 products have a small-parts text.
- Specification ages are unreliable; the text age is a second opinion that is also only a pattern match
  (it can read an age from a sentence about something else, and it misses ages written in other ways).
- A product with no age is excluded for children under 3 and kept with a warning for older children.
- The claim check is a keyword match on the product text; it does not understand negation ("not BPA-free" counts as the claim).

## How it is tested

`tests/unit/test_age_safety.py`: unit tests for each rule (no network) and one test on the real table that skips
when `data/processed/products.parquet` is missing. For child ages 2, 5, and 9 it checks that no kept product has an
effective age above the child's age, and that for a 2-year-old no kept product has an unknown age or a small-parts
warning. Run: `. .venv/bin/activate && python -m pytest tests/unit/test_age_safety.py -q`.
