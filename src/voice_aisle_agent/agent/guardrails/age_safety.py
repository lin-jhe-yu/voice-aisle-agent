"""Rule-based age and small-parts safety guardrail (issue B7).

Pure Python: no network, no model. The rules are heuristics over the product table; see docs/safety.md.

The risk in this data is the AGE, not small-parts text. The specification age is missing for about 22% of
products and is wrong for some others (a game listed as 6 months and up). So the effective minimum age is the
HIGHER of the specification age and the age that the title or features text states.
"""
from __future__ import annotations

import math
import re
from dataclasses import dataclass, field
from typing import Any, Mapping, Sequence

from voice_aisle_agent.data.extractors import min_age_years_from_text

UNDER_3 = 3          # children younger than this get the strictest rules (years)
COLLECTOR_AGE = 13   # a product with a minimum age at or above this is a collector or adult product (years)
CONFLICT_GAP = 2     # the text age this many years above the specification age is a conflict (years)
# The piece-count rule (issue #95). Our conservative choice from the distribution of the catalog, not a safety standard.
# It needs a known child age and a parsed piece count; with either missing it does nothing.
PIECE_EXCLUDE_AT = 300   # a child under UNDER_3: a product with this many pieces or more is excluded
PIECE_CAUTION_AT = 100   # a child under PIECE_CAUTION_AGE: a kept product with this many pieces or more gets a caution
PIECE_CAUTION_AGE = 4

HIGH_PIECE_SENTENCE = "has a high piece count, so it may contain small pieces"   # never says "small parts": that is a claim

OK, WARN, EXCLUDE = "ok", "warn", "exclude"
_SEVERITY = {OK: 0, WARN: 1, EXCLUDE: 2}

SMALL_PARTS_PATTERN = re.compile(
    r"small\s+parts"
    r"|choking\s+hazard"
    r"|not\s+(?:suitable\s+)?for\s+(?:use\s+by\s+)?children\s+under\s+(?:the\s+age\s+of\s+)?(?:3|three)\b"
    r"|under\s+(?:3|three)\s+years",
    re.IGNORECASE,
)

# "no small parts", "without small parts", "free of small parts": the text says the opposite of a warning, so it
# is removed before the warning pattern runs. Only these phrases are removed: "No small parts in the box, but
# small parts in the accessory pack" still warns, and the negation never changes an age rule.
NEGATED_SMALL_PARTS_PATTERN = re.compile(
    r"\b(?:no|without|free\s+(?:of|from))\s+(?:any\s+)?small\s+parts(?:\s+or\s+choking\s+hazards?)?",
    re.IGNORECASE,
)

# Claims that must appear in the retrieved text before the answer may repeat them.
CLAIM_PATTERNS = (
    re.compile(r"\bnon[- ]?toxic\b", re.IGNORECASE),
    re.compile(r"\bbpa[- ]?free\b", re.IGNORECASE),
    re.compile(r"\bphthalate[- ]?free\b", re.IGNORECASE),
    re.compile(r"\blead[- ]?free\b", re.IGNORECASE),
    re.compile(r"\bhypo-?allergenic\b", re.IGNORECASE),
    re.compile(r"\bflame[- ]?retardant\b", re.IGNORECASE),
    re.compile(r"\bno\s+small\s+parts\b", re.IGNORECASE),
    re.compile(r"\bsafe\s+for\s+(?:babies|infants|toddlers|children|kids)\b", re.IGNORECASE),
    re.compile(r"\bsuitable\s+for\s+(?:babies|infants|newborns)\b", re.IGNORECASE),
)


@dataclass
class Assessment:
    status: str                                   # "ok", "warn", or "exclude"
    reasons: list[str] = field(default_factory=list)
    flags: list[str] = field(default_factory=list)


@dataclass
class PolicyItem:
    product: Mapping[str, Any]
    assessment: Assessment


@dataclass
class PolicyResult:
    kept: list[PolicyItem]
    excluded: list[PolicyItem]
    cautions: list[str]
    flags: list[str]


# ---------------------------------------------------------------------------------------------
# Reading a product
# ---------------------------------------------------------------------------------------------
def _number(value: Any) -> float | None:
    if value is None:
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return None if number != number else number   # NaN becomes None


def _title(product: Mapping[str, Any]) -> str:
    return str(product.get("title") or "this product")


def _ages(product: Mapping[str, Any]) -> tuple[float | None, float | None]:
    """(specification age, age stated in the title or features text), either may be None."""
    spec = _number(product.get("min_age_years"))
    text = min_age_years_from_text(product.get("title"), product.get("features_text"))
    return spec, text


def effective_min_age(product: Mapping[str, Any]) -> float | None:
    """The higher of the specification age and the text age; the one that exists if only one does; else None."""
    ages = [a for a in _ages(product) if a is not None]
    return max(ages) if ages else None


def piece_count(product: Mapping[str, Any]) -> float | None:
    """The product's piece count as a finite number, or None. A bool, a string, NaN or infinity is unknown, never a count."""
    value = product.get("piece_count")
    if isinstance(value, (bool, str)):
        return None
    number = _number(value)
    return number if number is not None and math.isfinite(number) else None


def has_small_parts_warning(product: Mapping[str, Any]) -> bool:
    text = f"{product.get('title') or ''} {product.get('features_text') or ''}"
    return bool(SMALL_PARTS_PATTERN.search(NEGATED_SMALL_PARTS_PATTERN.sub(" ", text)))


def age_conflict(product: Mapping[str, Any]) -> bool:
    """The two ages disagree in a way that matters: text at least 2 years above, or a baby age against 3+ in text."""
    spec, text = _ages(product)
    if spec is None or text is None:
        return False
    return text >= spec + CONFLICT_GAP or (spec < 1 and text >= 3)


def _years(value: float) -> str:
    return f"{value:g}"


# ---------------------------------------------------------------------------------------------
# One product
# ---------------------------------------------------------------------------------------------
def assess(product: Mapping[str, Any], child_age_years: float | None, for_child: bool = False) -> Assessment:
    reasons: list[str] = []
    flags: list[str] = []
    status = OK

    def raise_to(level: str) -> None:
        nonlocal status
        if _SEVERITY[level] > _SEVERITY[status]:
            status = level

    def flag(name: str) -> None:
        if name not in flags:
            flags.append(name)

    effective = effective_min_age(product)
    small_parts = has_small_parts_warning(product)

    if child_age_years is not None:
        if effective is not None:
            if effective > child_age_years:
                raise_to(EXCLUDE)
                reasons.append(f"minimum age {_years(effective)} is above the child's age {_years(child_age_years)}")
        elif child_age_years < UNDER_3:
            raise_to(EXCLUDE)
            reasons.append("age not stated and the child is under 3")
        else:
            raise_to(WARN)
            flag("age_not_stated")
            reasons.append("minimum age not stated")
        if small_parts and child_age_years < UNDER_3:
            raise_to(EXCLUDE)
            flag("small_parts_warning")
            reasons.append("small-parts warning and the child is under 3")
        pieces = piece_count(product)
        if pieces is not None:
            if child_age_years < UNDER_3 and pieces >= PIECE_EXCLUDE_AT:
                raise_to(EXCLUDE)
                reasons.append("high piece count")
            elif child_age_years < PIECE_CAUTION_AGE and pieces >= PIECE_CAUTION_AT and status != EXCLUDE:
                raise_to(WARN)
                flag("high_piece_count")
                reasons.append("high piece count")
    elif for_child:
        if effective is not None and effective >= COLLECTOR_AGE:
            raise_to(EXCLUDE)
            reasons.append(f"collector or adult product, minimum age {COLLECTOR_AGE}+")
        elif effective is None:
            raise_to(WARN)
            flag("age_not_stated")
            reasons.append("minimum age not stated")
        if small_parts:
            raise_to(WARN)
            flag("small_parts_warning")
            reasons.append("small-parts warning in the product text")
    else:
        flag("child_age_unknown")
        reasons.append("no audience information")

    if age_conflict(product):
        flag("age_conflict")
        reasons.append("the specification age and the age in the text disagree")
    return Assessment(status=status, reasons=reasons, flags=flags)


# ---------------------------------------------------------------------------------------------
# A list of products
# ---------------------------------------------------------------------------------------------
def _join(parts: list[str]) -> str:
    return parts[0] if len(parts) == 1 else ", ".join(parts[:-1]) + " and " + parts[-1]


def _caution(item: PolicyItem) -> str:
    """One sentence per product: the title once, and every reason the product has.

    A flag that has no sentence is ignored when a known reason is present; with none, the sentence is neutral and never
    claims small parts.
    """
    title, flags = _title(item.product), item.assessment.flags
    not_stated, small_parts, many_pieces = "age_not_stated" in flags, "small_parts_warning" in flags, "high_piece_count" in flags
    if not_stated and small_parts and not many_pieces:
        return f"Age not stated for {title}: check the box before buying; it also carries a small-parts warning."
    if not_stated and not small_parts and not many_pieces:
        return f"Age not stated for {title}: check the box before buying."
    if small_parts and not not_stated and not many_pieces:
        return f"{title} carries a small-parts warning."
    if many_pieces and not not_stated and not small_parts:
        return f"{title} {HIGH_PIECE_SENTENCE}; check the box before buying."
    if not (not_stated or small_parts or many_pieces):
        return f"{title} has a safety note."
    reasons = ([] if not not_stated else ["no stated age"]) + ([] if not small_parts else ["a small-parts warning"]) \
        + ([] if not many_pieces else ["a high piece count (it may contain small pieces)"])
    return f"{title} has {_join(reasons)}; check the box before buying."


def apply_age_policy(products: Sequence[Mapping[str, Any]], child_age_years: float | None,
                     for_child: bool = False) -> PolicyResult:
    """Split products into kept and excluded (input order kept) and write one caution per kept 'warn' product."""
    kept: list[PolicyItem] = []
    excluded: list[PolicyItem] = []
    for product in products:
        item = PolicyItem(product, assess(product, child_age_years, for_child))
        (excluded if item.assessment.status == EXCLUDE else kept).append(item)
    cautions = [_caution(item) for item in kept if item.assessment.status == WARN]
    flags = sorted({f for item in kept for f in item.assessment.flags})
    return PolicyResult(kept=kept, excluded=excluded, cautions=cautions, flags=flags)


# ---------------------------------------------------------------------------------------------
# The answer
# ---------------------------------------------------------------------------------------------
# A claim belongs to the products named in its own sentence. A sentence that names none follows the nearest earlier
# sentence that names any ("It has no small parts."). A plural word, or no product named before the claim, means every
# product in the answer table. Every product the claim belongs to must have it in its own retrieved text.
PLURAL_WORDS = re.compile(r"\b(?:both|all|each|these|every)\b", re.IGNORECASE)
SENTENCE_END = re.compile(r"[.!?]+(?=\s)|\n+")


def _text(value: Any) -> str:
    return value if isinstance(value, str) else ""


def _rows(rows: Any) -> list[Mapping[str, Any]]:
    return [r for r in rows or [] if isinstance(r, Mapping)]


def _title_pattern(title: str) -> re.Pattern[str]:
    return re.compile(r"\s+".join(re.escape(word) for word in title.split()), re.IGNORECASE)


def _doc_id_pattern(doc_id: str) -> re.Pattern[str]:
    return re.compile(rf"(?<![\w-]){re.escape(doc_id)}(?![\w-])")      # case-sensitive, a whole token


def _products_by_key(table: Sequence[Mapping[str, Any]], evidence: Sequence[Mapping[str, Any]]) -> dict[Any, dict]:
    """Every product the answer can name, by doc_id: its title(s) and its retrieved text. A table row without a
    doc_id gets a key of its own and no evidence row, so a claim about it is unsupported."""
    products: dict[Any, dict] = {}
    for position, row in enumerate(table):
        key = _text(row.get("doc_id")) or ("row", position)
        entry = products.setdefault(key, {"doc_id": key if isinstance(key, str) else None, "titles": set(), "text": None, "in_table": True})
        entry["titles"].add(_text(row.get("title")).strip())
    for row in evidence:
        key = _text(row.get("doc_id"))
        if not key:
            continue
        entry = products.setdefault(key, {"doc_id": key, "titles": set(), "text": None, "in_table": False})
        entry["titles"].add(_text(row.get("title")).strip())
        entry["text"] = f"{_text(row.get('title'))} {_text(row.get('features_text'))}"
    for entry in products.values():
        entry["titles"].discard("")
        entry["patterns"] = [_title_pattern(t) for t in entry["titles"]] + ([_doc_id_pattern(entry["doc_id"])] if entry["doc_id"] else [])
    return products


def _sentences(text: str, products: dict) -> list[str]:
    """Sentences of the answer. A period inside a product title ("Mr. Potato Head") does not end one."""
    inside = [m.span() for entry in products.values() for pattern in entry["patterns"] for m in pattern.finditer(text)]
    sentences, start = [], 0
    for end in SENTENCE_END.finditer(text):
        if any(a < end.start() < b for a, b in inside):
            continue
        sentences.append(text[start:end.end()])
        start = end.end()
    sentences.append(text[start:])
    return [s for s in sentences if s.strip()]


def _owners(sentences: list[str], index: int, products: dict) -> list:
    """The keys of the products that the claim in sentences[index] is about."""
    in_table = [key for key, entry in products.items() if entry["in_table"]]
    if PLURAL_WORDS.search(sentences[index]):
        return in_table
    for earlier in range(index, -1, -1):
        named = [key for key, entry in products.items() if any(p.search(sentences[earlier]) for p in entry["patterns"])]
        if named:
            return named
    return in_table


def claim_problems(answer_text: str, table: Sequence[Mapping[str, Any]] | None,
                   evidence: Sequence[Mapping[str, Any]] | None) -> dict[str, list[str]]:
    """Claims in the answer that a product they are about does not make: {claim: [doc_id or title of each such product]}.

    `table` is the answer's comparison_table (rows with doc_id and title); `evidence` is the retrieved products
    (rows with doc_id, title, features_text, as rag.search returns them). There is no fallback to "any evidence
    text": a product without an evidence row, or with no text, never supports a claim, and a claim with no product
    to check it against is unsupported.
    """
    products = _products_by_key(_rows(table), _rows(evidence))
    sentences = _sentences(_text(answer_text), products)
    found: dict[str, list[str]] = {}
    for pattern in CLAIM_PATTERNS:
        for index, sentence in enumerate(sentences):
            for match in pattern.finditer(sentence):
                claim = " ".join(match.group(0).lower().split())
                owners = _owners(sentences, index, products)
                failing = [key for key in owners if not (products[key]["text"] and pattern.search(products[key]["text"]))]
                if failing or not owners:
                    labels = found.setdefault(claim, [])
                    for key in failing:
                        label = products[key]["doc_id"] or next(iter(sorted(products[key]["titles"])), "") or "unknown product"
                        if label not in labels:
                            labels.append(label)
    return found


def unsupported_claims(answer_text: str, table: Sequence[Mapping[str, Any]] | None,
                       evidence: Sequence[Mapping[str, Any]] | None) -> list[str]:
    """Safety, age, or material claims in the answer that a product they are about does not make (lowercase, no repeats).

    See claim_problems for the arguments and for how a claim is tied to its products.
    """
    return list(claim_problems(answer_text, table, evidence))


def violations(answer: Mapping[str, Any], assessments_by_doc_id: Mapping[str, Assessment],
               evidence: Sequence[Mapping[str, Any]]) -> list[str]:
    """Problems that the critic or the output guard must fix before the answer is shown.

    `evidence` is the list of retrieved products (doc_id, title, features_text); each claim in the text is checked
    against the product it is about, not against all of them.
    """
    problems: list[str] = []
    answer_flags = set((answer.get("safety") or {}).get("flags") or [])
    for row in answer.get("comparison_table") or []:
        doc_id = row.get("doc_id")
        assessment = assessments_by_doc_id.get(doc_id)
        if assessment is None:
            continue
        if assessment.status == EXCLUDE:
            problems.append(f"table row {doc_id} is excluded by the age policy: {'; '.join(assessment.reasons)}")
        elif assessment.status == WARN:
            missing = [f for f in assessment.flags if f not in answer_flags]
            if missing:
                problems.append(f"table row {doc_id} needs the safety flags {', '.join(missing)}")
    for claim, labels in claim_problems(answer.get("text") or "", answer.get("comparison_table"), evidence).items():
        where = f" (not in the retrieved text of {', '.join(labels)})" if labels else ""
        problems.append(f"unsupported claim: {claim}{where}")
    return problems
