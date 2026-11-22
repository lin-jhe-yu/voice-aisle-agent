"""Rule-based age and small-parts safety guardrail (issue B7).

Pure Python: no network, no model. The rules are heuristics over the product table; see docs/safety.md.

The risk in this data is the AGE, not small-parts text. The specification age is missing for about 22% of
products and is wrong for some others (a game listed as 6 months and up). So the effective minimum age is the
HIGHER of the specification age and the age that the title or features text states.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Mapping, Sequence

from voice_aisle_agent.data.extractors import min_age_years_from_text

UNDER_3 = 3          # children younger than this get the strictest rules (years)
COLLECTOR_AGE = 13   # a product with a minimum age at or above this is a collector or adult product (years)
CONFLICT_GAP = 2     # the text age this many years above the specification age is a conflict (years)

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
def _caution(item: PolicyItem) -> str:
    title, flags = _title(item.product), item.assessment.flags
    not_stated, small_parts = "age_not_stated" in flags, "small_parts_warning" in flags
    if not_stated and small_parts:
        return f"Age not stated for {title}: check the box before buying; it also carries a small-parts warning."
    if not_stated:
        return f"Age not stated for {title}: check the box before buying."
    return f"{title} carries a small-parts warning."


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
def unsupported_claims(answer_text: str, evidence_texts: Sequence[str]) -> list[str]:
    """Safety, age, or material claims in the answer that none of the evidence texts makes (lowercase, no repeats)."""
    evidence = " ".join(t for t in evidence_texts if t)
    found: list[str] = []
    for pattern in CLAIM_PATTERNS:
        if pattern.search(evidence):
            continue
        for match in pattern.finditer(answer_text or ""):
            claim = " ".join(match.group(0).lower().split())
            if claim not in found:
                found.append(claim)
    return found


def violations(answer: Mapping[str, Any], assessments_by_doc_id: Mapping[str, Assessment],
               evidence_texts: Sequence[str]) -> list[str]:
    """Problems that the critic or the output guard must fix before the answer is shown."""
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
    for claim in unsupported_claims(answer.get("text") or "", evidence_texts):
        problems.append(f"unsupported claim: {claim}")
    return problems
