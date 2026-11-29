# Guardrails: age and safety rules

Version: 0.3

Documentation of the rules in `src/voice_aisle_agent/agent/guardrails/age_safety.py`. No code loads this file and no model reads it; the Python code decides.
The thresholds below are our conservative choice from the catalog, not a safety standard. The longer write-up is `docs/safety.md`.

## Constants

`UNDER_3` = 3 (years), `PIECE_CAUTION_AGE` = 4 (years), `PIECE_EXCLUDE_AT` = 300 (pieces), `PIECE_CAUTION_AT` = 100 (pieces),
`COLLECTOR_AGE` = 13 (years), `CONFLICT_GAP` = 2 (years).

## Age rules

The **effective minimum age** is the higher of the specification age and the age stated in the title or features text; the one that exists if only one does; unknown if neither does.

When the child's age is known:

1. A product whose effective minimum age is above the child's age is excluded: it is not in the answer.
2. A product with no effective age is excluded for a child under `UNDER_3`. For a child of 3 or older it is kept with a caution and the flag `age_not_stated` ("check the box before buying").
3. A small-parts warning in the text ("small parts", "choking hazard") excludes the product for a child under `UNDER_3` (flag `small_parts_warning`). "No small parts", "without small parts" and "free of small parts" are not warnings (#66).
4. Pieces need a known child age and a parsed piece count. For a child under `UNDER_3`, `PIECE_EXCLUDE_AT` or more pieces excludes the product (reason "high piece count", no flag). For a child under `PIECE_CAUTION_AGE`, `PIECE_CAUTION_AT` or more pieces on a kept product gives a caution and the flag `high_piece_count`; it never excludes at that tier and never claims small parts.

When the child's age is unknown but the request is for a child: an effective age of `COLLECTOR_AGE` or more is excluded (collector or adult product); an unknown age gets a caution and `age_not_stated`; a small-parts warning gets a caution and `small_parts_warning`. When the request is not for a child, nothing is excluded and the flag is `child_age_unknown`.

`small_parts_warning` is therefore set only for a child under `UNDER_3` or an unknown age on a request for a child; a child of 3 or older gets no small-parts flag.

The specification age and the age in the text can disagree: the text age at least `CONFLICT_GAP` years above the specification age, or a baby age (under 1) against 3 or more in the text. The status does not change; the flag is `age_conflict` and the answer says the two ages disagree.

## Claims

No model may state a safety, age or material claim ("non-toxic", "BPA-free", "lead free", "hypoallergenic", "flame retardant", "no small parts", "safe for toddlers", "suitable for babies"; the list is `CLAIM_PATTERNS`).
The template answerer writes none. Any answerer that uses a model must drop any such claim the model writes, even when the product text makes it. The age and every caution come from the code.
Whatever wrote a draft, a claim in it must be in the text of every product it is about (the per-product check, #72); the critic rejects one that is not.

## Answer, declines and critic

- The spoken summary carries no safety claim or caution (those are on screen), and claim words in a product title are removed before it is spoken.
- When products are left out for safety, the answer says so in one generic sentence; the trace records the exact reason for each product.
- Unsafe requests (prompt injection, dangerous use of a product or chemicals) and out-of-scope requests are declined with fixed sentences and no model, by one of two paths. A guard BLOCK (the input guard) sets `safety.blocked` true, with the steps `guard_in`, `refusal`, `guard_out`. A model decision of intent `unsafe` or `out_of_scope` is declined by the answerer with a fixed sentence: `safety.blocked` stays false, the flag is `unsafe_request` or `out_of_scope`, and no tool is called.
- The critic is mechanical, not a model: it checks that every row and citation was retrieved this turn, then runs `age_safety.violations` (a row the policy excluded, a claim a named product does not make, a warned row without its flags). A rejected draft goes back to the answerer once, and the repair is code only.
