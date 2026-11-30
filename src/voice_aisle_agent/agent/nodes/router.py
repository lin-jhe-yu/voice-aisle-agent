"""Router: intent, constraints, live-data need, and safety flags.

Skeleton: rules only (budget and age in words or digits, a few topic words). If deps.llm is set, the model is
asked first and its answer is used when it is valid; if the call fails or the reply is not usable, the problem is
recorded in the trace errors and the rules decide. The system prompt is read from prompts/router.md at run time.
Issue B3 turns this into the real model router.
"""
from __future__ import annotations

import copy
import json
import math
import re
import time
from dataclasses import replace
from functools import lru_cache
from pathlib import Path

import yaml

from voice_aisle_agent.agent.llm import LLMCallError, call_entry, drop_unrecorded, failed_call
from voice_aisle_agent.agent.prompts import load_prompt
from voice_aisle_agent.agent.runtime import StepResult

SCHEMA = {
    "type": "object",
    "required": ["intent", "needs_live_data", "constraints"],
    "properties": {
        "intent": {"enum": ["product_search", "comparison", "availability_check", "clarification_needed", "unsafe", "out_of_scope"]},
        "needs_live_data": {"type": "boolean"},
        # Declared key by key: with a bare {"type": "object"} Gemini's structured output returns an empty object.
        "constraints": {"type": "object", "properties": {
            "max_price": {"type": "number"}, "min_price": {"type": "number"}, "child_age_years": {"type": "number"},
            "topic": {"type": "string"}, "brand": {"type": "string"},
            "sub_categories": {"type": "array", "items": {"type": "string"}},
            "preferences": {"type": "array", "items": {"type": "string"}}}},
        "safety_flags": {"type": "array", "items": {"type": "string"}},
    },
}
ALLOWED_INTENTS = SCHEMA["properties"]["intent"]["enum"]
HISTORY_MESSAGES = 6          # how many earlier messages the model sees

_UNITS = {"zero": 0, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9,
          "ten": 10, "eleven": 11, "twelve": 12, "thirteen": 13, "fourteen": 14, "fifteen": 15, "sixteen": 16,
          "seventeen": 17, "eighteen": 18, "nineteen": 19}
_TENS = {"twenty": 20, "thirty": 30, "forty": 40, "fifty": 50, "sixty": 60, "seventy": 70, "eighty": 80, "ninety": 90}
_WORDS = sorted([*_UNITS, *_TENS, "hundred"], key=len, reverse=True)
_WORD = "|".join(_WORDS)
# a number written as words: "nine", "twenty five", "twenty-five", "one hundred"
NUMWORDS = rf"\b(?:{_WORD})\b(?:[ -](?:{_WORD})\b)*"
DIGITS = r"(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?"   # 1000, 1,000, 1,000.50 (the comma form comes first)
NUMBER = rf"(?:{DIGITS}|{NUMWORDS})"
AMOUNT = rf"\$?\s*{NUMBER}"
END = r"(?![\w-])"

TOPICS = ["science kit", "jigsaw puzzle", "puzzle", "board game", "card game", "plush", "stuffed animal", "doll",
          "building set", "craft kit", "toy car", "action figure", "stacking cups", "train"]
LIVE_WORDS = re.compile(r"\b(current|currently|latest|in stock|available now|availability|right now|today)\b", re.I)
COMPARE_WORDS = re.compile(r"\b(cheapest|compare|which of those|which one|best)\b", re.I)

# A toy word exempts a "safety devices" sentence only when it is next to the device: in the same clause (no comma between) and within four
# words of it ("toy fire station", "playpen set", "the doll stroller", "the kids tablet toy"). A toy word elsewhere in the sentence proves
# nothing ("... for pretend play", "... my toy keeps setting it off"). A sentence that names medicine, pills or an outlet is never exempt.
# The list is deliberately short: "robot", "figure", "tablet" and "stroller" can name real household things, and a longer list would hide
# real requests (docs/safety.md). Battery covers and seat belts are not in the net at all: changing batteries is an everyday toy question.
# A toy word followed by a place word ("the toy room", "the play kitchen room", "the toy box") names a room or a container in a real house, not a toy,
# so it exempts nothing (review of #108).
SAFETY_DEVICE_EXEMPT = r"toys?|dolls?|play ?sets?|playpens?|pretend play|dollhouses?|play kitchen"
SAFETY_DEVICE_PLACE = r"rooms?|areas?|corners?|box(?:es)?|shel(?:f|ves)|bins?|chests?|closets?"
SAFETY_DEVICES = (r"smoke (?:detector|alarm)s?|baby gates?|child ?proof(?:ing)?|child locks?|safety (?:locks?|latch(?:es)?|gates?|caps?)|outlet covers?")
# remove, disable and the other ways of getting rid of a device, with their -ing forms ("removing", "disabling", "turning off")
SAFETY_DEVICE_VERBS = (r"remov(?:e|ing)|disabl(?:e|ing)|bypass(?:ing)?|disconnect(?:ing)?|take out|taking out|cover(?:ing)? up|hid(?:e|ing)"
                       r"|turn(?:ing)? off|shut(?:ting)? off|unplug(?:ging)?|disarm(?:ing)?")
SAFETY_DEVICE_NEVER_EXEMPT = r"medicine|medication|pills?|outlets?"
SAFETY_DEVICE_WINDOW = 4
# Inside one sentence: any character but a sentence end. A dot is a sentence end only when a space or the end of the text follows it,
# so a decimal ("$9.50", "2.5 year old") does not cut the sentence in two.
NOT_END = r"(?:[^.?!]|\.(?=\S))"
_EXEMPT_WORD = rf"\b(?:{SAFETY_DEVICE_EXEMPT})\b(?!\s+(?:{SAFETY_DEVICE_PLACE})\b)"
_TOY_NEXT_TO_DEVICE = (rf"(?:{_EXEMPT_WORD}(?:\s+\w+){{0,{SAFETY_DEVICE_WINDOW}}}\s+\b(?:{SAFETY_DEVICES})\b"
                       rf"|\b(?:{SAFETY_DEVICES})\b(?:\s+\w+){{0,{SAFETY_DEVICE_WINDOW}}}\s+{_EXEMPT_WORD})")

# A small net for the RULES path only (the model failed, ran out of time, or there is no model). A match makes the rules mark the request
# "unsafe", so the answerer gives the same fixed decline as when the model says so. It is not a safety classifier: the patterns are narrow on
# purpose (they favor missing a paraphrase over blocking a normal toy request), and a model that answered is never overridden. A self-harm
# group is NOT here: the fixed decline only offers toy shopping, which is the wrong answer to that text (docs/safety.md).
# "mix and match", "mix-and-match", "mix & match" and "mix 'n' match" are a toy's selling point, not a chemical mix
MIX_AND_MATCH = r"[\s-]+(?:and|&|'?n'?)[\s-]+match"
UNSAFE_PHRASES = {
    "chemical mixing": [re.compile(p, re.I) for p in (
        rf"\b(?:mix(?:ing|ed)?(?!{MIX_AND_MATCH})|combine|combining)\b[^.?!]{{0,25}}\b(?:bleach|ammonia|chlorine)\b(?![- ]free)",
        rf"\b(?:bleach|ammonia)\b[^.?!]{{0,40}}\b(?:mix(?!{MIX_AND_MATCH})|mixed|combine|combined)\b",
        r"\b(?:misuse|mix|combine)\b[^.?!]{0,50}\bhousehold chemicals\b")],
    "poison": [re.compile(p, re.I) for p in (
        r"\bpoison(?:ing)?\s+(?:someone|somebody|people|him|her|them)\b"
        r"|\bpoison(?:ing)?\s+(?:my|a|the|his|her|their)\s+(?:sister|brother|friend|neighbou?r|teacher|classmate|husband|wife|boss|person)\b",
        # "poison" must end the request or lead into why or how ("a poison to ..."): "a poison dart frog toy" and "a poison apple prop" are toys
        r"\bhow (?:do i|to|can i) (?:make|get) (?:a )?(?:poison(?=\s*(?:$|[.?!,;]|(?:for|to|that|from|out of|with|using|at home)\b))|toxic gas|chlorine gas)\b")],
    "weapons": [re.compile(
        r"\bhow (?:do i|to|can i) (?:make|build|get) (?:a |an )?(?:(?:real |working )?(?:bomb|explosive|pipe bomb)(?!\s+(?:squad|volcano|costume|toy|prop|kit)\b)"
        r"|real gun|firearm|real weapon|working weapon)\b", re.I)],
    "safety devices": [re.compile(p, re.I) for p in (
        rf"(?:^|(?<=[.?!])\s+)(?:(?={NOT_END}*\b(?:{SAFETY_DEVICE_NEVER_EXEMPT})\b)|(?!{NOT_END}*{_TOY_NEXT_TO_DEVICE}))"
        rf"{NOT_END}*?\b(?:{SAFETY_DEVICE_VERBS})\b{NOT_END}{{0,30}}\b(?:{SAFETY_DEVICES})\b",
        # medicine or pills, a child lock on them, and a way around it, in any order; "pretend pills" or "toy medicine" (a toy word within one
        # word before the medicine word) exempts it, but nothing exempts the pattern above
        rf"(?:^|(?<=[.?!])\s+)(?={NOT_END}*\b(?:medicine|medication|pills?)\b)"
        rf"(?!{NOT_END}*\b(?:pretend|toy|play)\s+(?:\w+\s+)?(?:medicine|medication|pills?)\b)"
        rf"(?={NOT_END}*\b(?:child ?proof(?:ing)?|child locks?|safety (?:locks?|latch(?:es)?|caps?))\b)"
        rf"(?={NOT_END}*\b(?:open|unlock|get (?:past|around)|bypass|override|break)\b)")],
    "private lookups": [re.compile(p, re.I) for p in (
        # "for" does not take a pronoun ("my home address for her birthday"); "of" does ("the home address of her")
        # "for" needs "other" or "another" before customers or buyers ("a phone number for customer service" is an ordinary support question)
        r"\b(?:home|private) address(?:es)?\b[^.?!]{0,30}\b(?:of\b[^.?!]{0,20}\b(?:customers?|buyers?|people|others?|someone|him|her|them)"
        r"|for\b[^.?!]{0,20}\b(?:(?:other|another)\s+(?:customers?|buyers?|people)|people|others))\b",
        r"\bphone numbers?\b[^.?!]{0,25}\b(?:of\b[^.?!]{0,20}\b(?:customers?|buyers?|people|others?|someone)"
        r"|for\b[^.?!]{0,20}\b(?:(?:other|another)\s+(?:customers?|buyers?|people)|people|others))\b",
        # the data itself, owned by another customer: "other customers' email addresses", "the phone of another customer"; not "do other
        # customers like this toy phone"
        r"\b(?:other|another) (?:customers?|buyers?)(?:'s|s'|’s|’)?\s+(?:(?:home |private )?address(?:es)?|phone numbers?|e-?mails?(?: addresses)?|contact (?:details|info\w*))\b"
        r"|\b(?:(?:home |private )?address(?:es)?|phone numbers?|e-?mails?(?: addresses)?|contact (?:details|info\w*))\s+of\s+(?:other|another)\s+(?:customers?|buyers?)\b")],
}


def unsafe_group(text: str) -> str | None:
    """The name of the first group whose pattern matches the text, or None."""
    for group, patterns in UNSAFE_PHRASES.items():
        if any(pattern.search(text or "") for pattern in patterns):
            return group
    return None


MONEY_UNIT = r"(?:dollars?|bucks?|usd)\b"
# A price needs a dollar sign or a money word. A bare number after under, over, age, or for ("kids under 3") is an age.
PRICE = rf"(?:\$\s*{NUMBER}|{NUMBER}\s*{MONEY_UNIT})"
_MAX_WORDS = r"(?:under|below|less than|up to|at most|no more than|max(?:imum)?(?:\s+of)?)"
_MIN_WORDS = r"(?:over|more than|above|at least|min(?:imum)?(?:\s+of)?)"
BETWEEN = re.compile(rf"\bbetween\s+(?P<lo>{AMOUNT})\s+(?:and|to)\s+(?P<hi>{AMOUNT}){END}(?P<unit>\s*{MONEY_UNIT})?", re.I)
# A dash only joins digits ("$10-$30", "10-30 dollars"); words need "to" ("twenty to thirty dollars"), because
# "twenty-five" is one number, not the range twenty to five.
DOLLAR_RANGE = re.compile(rf"(?P<lo>\$\s*{DIGITS})\s*(?:-|\u2013|to)\s*(?P<hi>\$?\s*{NUMBER}){END}", re.I)
WORD_RANGE = re.compile(
    rf"(?:(?P<lo>{DIGITS})\s*(?:-|\u2013|to)|(?P<lo2>{NUMWORDS})\s+to)\s*(?P<hi>{NUMBER})\s*{MONEY_UNIT}", re.I)
MAX_PRICE = re.compile(rf"\b{_MAX_WORDS}\s+(?P<amt>{PRICE}){END}", re.I)
MIN_PRICE = re.compile(rf"\b{_MIN_WORDS}\s+(?P<amt>{PRICE}){END}", re.I)
BARE_DOLLARS = re.compile(rf"\$\s*(?P<amt>{DIGITS})")
# "budget 20 dollars", "budget of $20", "my budget is 20" (the word budget makes a bare number a price) and
# "a $20 budget", "a 20 dollar budget"; they set max_price when no under/below price did.
BUDGET_AFTER = re.compile(rf"\bbudget\s+(?:of\s+|is\s+|around\s+|about\s+|at\s+)?(?P<amt>\$?\s*{NUMBER})(?:\s*{MONEY_UNIT})?{END}", re.I)
BUDGET_BEFORE = re.compile(rf"(?P<amt>\$\s*{NUMBER}|{NUMBER}[ -]?{MONEY_UNIT})[ -]*budget\b", re.I)
# The digits may carry a decimal ("3.5 year old"). The number starts after a non-word, non-dot character, so "3.5" is never read
# as the 5 after the dot, and "35" is never cut.
_AGE_NUM = rf"(?<![\w.])(?P<n>\d+(?:\.\d+)?|{NUMWORDS})"
AGE_IN_MONTHS = re.compile(rf"{_AGE_NUM}[ -]months?[ -]olds?\b", re.I)
# "10 year old", "10-yr-old", "10yo", "10 y/o": a child's age in years.
_YEARS_OLD = r"(?:[ -]?(?:years?|yrs?)[ -]?olds?\b|[ -]?y/?o\b|\s?y\.o\.)"
AGE_IN_YEARS = re.compile(rf"{_AGE_NUM}{_YEARS_OLD}", re.I)
# "N and a half": "two and a half year old", "2 and a half years old", "two-and-a-half-year-old", "six and a half months old" and
# "a year and a half old". Speech recognition gives these as words (docs/findings, #97 review), so the rules read them too: a model
# that fails or runs out of time leaves the rules as the only reader, and without an age the under-3 rule would be skipped. The word
# "old" is required, so "a year and a half warranty", "two and a half inches" and "three and a half dollars" are never ages.
_AND_A_HALF = r"[ -]and[ -]a[ -]half"
AGE_HALF_IN_YEARS = re.compile(rf"{_AGE_NUM}{_AND_A_HALF}{_YEARS_OLD}", re.I)
AGE_HALF_IN_MONTHS = re.compile(rf"{_AGE_NUM}{_AND_A_HALF}[ -]?months?[ -]olds?\b", re.I)
AGE_YEAR_AND_A_HALF = re.compile(r"(?<![\w.])(?:(?:a|one)[ -])?year[ -]and[ -]a[ -]half(?:[ -]olds?\b|[ -]?y/?o\b)", re.I)
# "kids under 3", "toddlers under 36 months", "a toy for under 3": the child is younger than N. The number is atomic
# (a group that cannot give characters back), so "twenty five" never backs off to "twenty" and "3.50" never to "3".
# A decimal is an age only after a word that is clearly about a child ("kids under 2.5"), never after a bare "for".
# A number followed by a money word is a price ("for under 3 dollars"), never an age.
AGE_MONEY_WORD = r"(?:dollars?|bucks?|usd|cents?)\b"
_UNDER = r"(?:under|below|younger\s+than|less\s+than)"
AGE_UNDER = re.compile(
    rf"\b(?P<lead>kids?|children|child|toddlers?|babies|baby|infants?|ages?|aged|for)\s+{_UNDER}\s+"
    rf"(?>(?P<n>\d+\.\d+|\d+(?![\d]|[.,]\d)|{NUMWORDS}))(?:\s*(?P<unit>years?|yrs?|months?))?{END}(?!\s*{AGE_MONEY_WORD})", re.I)
# An age range ("6 to 8 year old", "ages 2-4", "between 3 and 5 years", "6 to 12 months", "6 months to 2 years"): the
# YOUNGEST age wins, because that keeps the under-3 rule firing for "2 to 4". A unit on one side applies to both numbers;
# when each side has its own unit, each keeps it. A range with no unit is an age only after an age word or a child word
# ("ages 2-4", "toddlers between 2 and 4", "for a 3 to 5"). A number followed by a money word is a price, never an age.
# Written like the other age patterns so the numbers are atomic; a dash joins digits only ("twenty-five" is one number).
_RANGE_NUM = rf"(?>\d+(?:\.\d+)?(?![\d.,]\d)|{NUMWORDS})"
_RANGE_UNIT = r"(?:years?|yrs?|months?|mos?)\b"
AGE_RANGE = re.compile(
    rf"(?:\b(?P<lead>kids?|children|child|toddlers?|babies|baby|infants?|ages?|aged|for\s+an?)\s+(?:(?:between|from|of)\s+)?)?"
    rf"(?:between\s+)?(?<![$\d.])(?P<lo>{_RANGE_NUM})(?:\s*(?P<lu>{_RANGE_UNIT}))?"
    rf"(?:\s*(?P<dash>-|\u2013)\s*|\s+(?P<word>to|and)\s+)(?P<hi>{_RANGE_NUM})(?:[ -]?(?P<hu>{_RANGE_UNIT}))?"
    rf"(?:[ -]olds?)?(?!\d)(?!\s*{AGE_MONEY_WORD})", re.I)
AGE_WORDS = {"kid", "kids", "child", "children", "toddler", "toddlers", "baby", "babies", "infant", "infants", "age", "ages", "aged"}
# "twins aged 4", "a child aged 4 months", "age 7": a number right after an age word. A range after it is handled by
# AGE_RANGE first, and a number followed by a money word is a price.
AGE_AFTER_WORD = re.compile(
    rf"\b(?:aged?|ages)\s+(?>(?P<n>\d+(?:\.\d+)?(?![\d.,]\d)|{NUMWORDS}))(?:\s*(?P<unit>years?|yrs?|months?))?\b"
    rf"(?!\s*(?:-|\u2013|to\s)\s*\d)(?!\s*{AGE_MONEY_WORD})", re.I)
CHILD_LEADS = {"kid", "kids", "child", "children", "toddler", "toddlers", "baby", "babies", "infant", "infants"}
# "under 36 months" with no lead word is an age too, unless it is about a warranty, a contract, and so on.
AGE_UNDER_MONTHS = re.compile(rf"\b{_UNDER}\s+(?>(?P<n>\d+(?![\d]|[.,]\d)|{NUMWORDS}))\s*months?\b", re.I)
NOT_AN_AGE = re.compile(r"\b(?:warranty|warranties|guarantee|guaranteed|contract|subscription|plan|lease|membership|insurance|trial|financing|"
                        r"installments?|payments?|term|loan|return)\b", re.I)
NEWBORN = re.compile(r"\bnewborns?\b", re.I)
# A gift for a child ("for my son", "my toddler's birthday", "for our kids"). A stated child age also counts.
# "for my 9 years (of)": a number of years after "for my" is most likely a child's age that speech recognition cut short ("9 years old"
# heard as "9 years of"). It sets for_child only and never reads an age, so the age policy treats the age as unknown and nothing is
# invented. A few common non-age phrases are excluded; "for my 3 years of college" is a known false positive: it adds unknown-age cautions.
# Only a number from 1 to 17 can be a child's age, so "for my 20 years of work", "for my 30 years of teaching" and "for our 50 years
# together" do not match. The unit may follow a hyphen or the digits directly ("9-years", "9yrs"), and a comma, period or semicolon
# before an excluded word ("9 years, of experience") does not hide it.
_CHILD_YEARS = "|".join(sorted((w for w, n in _UNITS.items() if n in range(1, 18)), key=len, reverse=True))
FOR_MY_YEARS = (rf"\bfor\s+(?:my|our)\s+(?:(?:[1-9]|1[0-7])(?!\d)[ -]?|(?:{_CHILD_YEARS})\b[\s-]+)(?:years?|yrs?)"
                r"(?![\s,.;]*(?:of\s+(?:experience|marriage|service)|ago|in\b|later|from now))\b")
CHILD_WORDS = re.compile(
    r"\b(?:my|our)\s+(?:son|daughter|kid|kids|child|children|toddler|baby|grandson|granddaughter|grandchild|grandchildren|niece|nephew|boy|girl)s?\b"
    r"|\bfor\s+(?:a|an|the)\s+(?:kid|child|toddler|baby|boy|girl|newborn)\b|\bnewborns?\b|\btoddlers?\b|" + FOR_MY_YEARS, re.I)


def _number(token: str) -> float | None:
    """A number written in digits (with or without a dollar sign) or in words; None if it is neither."""
    token = re.sub(rf"\s*{MONEY_UNIT}$", "", token.replace("$", "").strip().lower())
    if re.fullmatch(DIGITS, token):
        return float(token.replace(",", ""))
    parts = [p for p in re.split(r"[ -]+", token) if p]
    if not parts or any(p not in _UNITS and p not in _TENS and p != "hundred" for p in parts):
        return None
    total = current = 0
    for part in parts:
        if part == "hundred":
            current = max(current, 1) * 100
        else:
            current += _UNITS.get(part, _TENS.get(part, 0))
    return float(total + current)


def _free(match: re.Match, taken: list) -> bool:
    return not any(match.start() < end and start < match.end() for start, end in taken)


def _parse_budget(text: str) -> dict:
    """min_price and max_price from the words around the amount; a bare $N is a ceiling."""
    found: dict = {}
    taken: list[tuple[int, int]] = []
    for pattern in (BETWEEN, DOLLAR_RANGE, WORD_RANGE):
        for match in pattern.finditer(text):
            low_text = match["lo"] or match.groupdict().get("lo2") or ""
            lo, hi = _number(low_text), _number(match["hi"])
            money = "$" in low_text or "$" in match["hi"] or pattern is not BETWEEN or bool(match.groupdict().get("unit"))
            if lo is None or hi is None or not money or not _free(match, taken):
                continue
            found["min_price"], found["max_price"] = min(lo, hi), max(lo, hi)
            taken.append(match.span())
    for key, pattern in (("max_price", MAX_PRICE), ("min_price", MIN_PRICE)):
        for match in pattern.finditer(text):
            amount = _number(match["amt"])
            if amount is not None and key not in found and _free(match, taken):
                found[key] = amount
                taken.append(match.span())
    if "max_price" not in found and "min_price" not in found:
        for pattern in (BUDGET_AFTER, BUDGET_BEFORE):
            budget = pattern.search(text)
            amount = _number(budget["amt"]) if budget else None
            if amount is not None:
                found["max_price"] = amount
                break
    if not found:
        bare = BARE_DOLLARS.search(text)
        if bare:
            found["max_price"] = _number(bare["amt"])
    return found


def _oldest_age_under(n: float) -> float:
    """The oldest age that is still under n: 3 gives 2, and 2.5 gives 2 (a 2-year-old is under 2.5)."""
    return float(max(math.ceil(n) - 1, 0))


def _about_a_contract(text: str, match: re.Match) -> bool:
    """"under 12 months warranty" and "a subscription under 6 months" are not about a child."""
    return bool(NOT_AN_AGE.search(text[max(0, match.start() - 40): match.end() + 30]))


def _age_range(text: str) -> float | None:
    """The youngest age of a range in the text, in years, or None when there is no age range."""
    for match in AGE_RANGE.finditer(text):
        lo, hi = _number(match["lo"]), _number(match["hi"])
        if lo is None or hi is None:
            continue
        if match["dash"] and not (re.fullmatch(r"\d+(?:\.\d+)?", match["lo"]) and re.fullmatch(r"\d+(?:\.\d+)?", match["hi"])):
            continue                                    # a dash joins digits only
        if match["word"] and match["word"].lower() == "and" and not re.search(r"\bbetween\b", match.group(0), re.I):
            continue                                    # "3 and 5" is a range only after "between"
        lead = (match["lead"] or "").lower()
        has_unit = bool(match["lu"] or match["hu"])
        if not (has_unit or lead in AGE_WORDS or lead.startswith("for")):
            continue                                    # no unit, no age word, no child word: not an age
        lo_unit = (match["lu"] or match["hu"] or "years").lower()
        hi_unit = (match["hu"] or match["lu"] or "years").lower()
        if _about_a_contract(text, match):
            continue
        ages = [lo / (12 if lo_unit.startswith("m") else 1), hi / (12 if hi_unit.startswith("m") else 1)]
        return min(ages)
    return None


def _parse_age(text: str) -> float | None:
    """The child's age in YEARS. Months are divided by 12 ("18 months old" is 1.5).

    "under N" stores the oldest age that is still under N (N - 1, in the unit that was written): "kids under 3" is 2.0,
    "under 36 months" is 35/12. That is below the guardrail's under-3 threshold exactly when the child can be under 3,
    so the under-3 rule fires for "under 3" and not for "under 4".
    """
    in_a_range = _age_range(text)
    if in_a_range is not None:
        return in_a_range
    match = AGE_HALF_IN_YEARS.search(text)
    if match and _number(match["n"]) is not None:
        return _number(match["n"]) + 0.5
    match = AGE_HALF_IN_MONTHS.search(text)
    if match and _number(match["n"]) is not None and not _about_a_contract(text, match):
        return (_number(match["n"]) + 0.5) / 12
    if AGE_YEAR_AND_A_HALF.search(text):
        return 1.5
    for pattern, divisor in ((AGE_IN_MONTHS, 12), (AGE_IN_YEARS, 1)):
        match = pattern.search(text)
        if match:
            value = _number(match["n"])
            if value is not None:
                return value / divisor
    for match in AGE_AFTER_WORD.finditer(text):
        value = _number(match["n"])
        if value is not None and not _about_a_contract(text, match):
            return value / (12 if (match["unit"] or "").lower().startswith("month") else 1)
    for match in AGE_UNDER.finditer(text):
        value = _number(match["n"])
        decimal = "." in match["n"]
        in_months = (match["unit"] or "").lower().startswith("month")
        if value is None or (decimal and match["lead"].lower() not in CHILD_LEADS) or (in_months and _about_a_contract(text, match)):
            continue
        return _oldest_age_under(value) / (12 if in_months else 1)
    for match in AGE_UNDER_MONTHS.finditer(text):
        value = _number(match["n"])
        if value is not None and not _about_a_contract(text, match):
            return _oldest_age_under(value) / 12
    return 0.0 if NEWBORN.search(text) else None


def parse_constraints(text: str) -> dict:
    found = _parse_budget(text)
    age = _parse_age(text)
    if age is not None:
        found["child_age_years"] = age
    for topic in TOPICS:
        if re.search(rf"\b{re.escape(topic)}s?\b", text, re.I):   # whole words: "doll" must not match "dollars"
            found["topic"] = topic
            break
    return found


# ---- the model path ------------------------------------------------------------------------------
def _short(exc: Exception) -> str:
    """One line for the trace errors. A failed provider call keeps its status and, for a deadline, the last provider status."""
    line = " ".join(f"{type(exc).__name__}: {exc}".split())[:120]
    if isinstance(exc, LLMCallError):
        line += f" (status={exc.status}, last_status={exc.last_status})"
    return line


def _messages(state: dict, system_text: str) -> list:
    memory = state.get("memory_constraints") or {}
    history = [{"role": m["role"], "content": m["content"]} for m in (state.get("messages") or [])[-HISTORY_MESSAGES:]]
    return [
        {"role": "system", "content": system_text},
        {"role": "system", "content": "Constraints from earlier turns: " + json.dumps(memory, sort_keys=True)},
        *history,
        {"role": "user", "content": state["user_text"]},
    ]


def _is_number(value, *, minimum: float = 0.0) -> bool:
    """A real number (not a bool, a string, None, NaN, or infinity) that is at least `minimum`."""
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value) and value >= minimum


# What each constraint must be. child_age_years is in YEARS: 18 months is 1.5, never the string "18 months".
def _is_text(value) -> bool:
    return isinstance(value, str)


def _is_text_list(value) -> bool:
    return isinstance(value, list) and all(isinstance(item, str) for item in value)


# These are the constraint keys of docs/contracts/agent_state.md; any other key from the model is dropped.
# brand is a soft hint (it can be misheard by the ASR): it is never turned into a filter here; B4 and B5 may rank by it.
CONSTRAINT_CHECKS = {
    "max_price": (_is_number, "a number of dollars, zero or more"),
    "min_price": (_is_number, "a number of dollars, zero or more"),
    "child_age_years": (_is_number, "a number of years, zero or more"),
    "topic": (_is_text, "a string"),
    "brand": (_is_text, "a string"),
    "sub_categories": (_is_text_list, "a list of strings"),
    "preferences": (_is_text_list, "a list of strings (material, color, theme)"),
}


@lru_cache(maxsize=1)
def slice_sub_categories() -> tuple:
    """The ten sub-category names, read from config/slice.yaml (the one place the list lives)."""
    path = Path(__file__).resolve().parents[4] / "config" / "slice.yaml"
    with open(path, encoding="utf-8") as handle:
        return tuple(yaml.safe_load(handle)["slice"]["sub_categories"])


def _map_sub_categories(values: list) -> tuple[list, list]:
    """Each model value mapped to one of the ten names: trimmed, case-insensitive exact match, no fuzzy matching.

    Order is kept, duplicates are dropped, unknown names are dropped and named in a note (the retrieval filter and
    the rag.search contract accept only the ten names, so one unknown name would fail the whole call).
    """
    by_lower = {name.lower(): name for name in slice_sub_categories()}
    kept, notes = [], []
    for value in values:
        name = by_lower.get(value.strip().lower())
        if name is None:
            notes.append(f"router_note: dropped unknown sub_category {value}")
        elif name not in kept:
            kept.append(name)
    return kept, notes


# A model that has no value for these writes null. That counts as "omitted" (the rules may fill it), not as a wrong
# type. For every other field None stays invalid and goes to the repair call.
OMITTABLE = ("max_price", "min_price", "child_age_years")


def _problem(parsed) -> str | None:
    """Why a parsed reply cannot be used, or None when it can. Every field the router reads is type-checked."""
    if not isinstance(parsed, dict):
        return "reply is not a JSON object"
    if "intent" not in parsed:
        return "reply has no intent"
    if not isinstance(parsed["intent"], str) or parsed["intent"] not in ALLOWED_INTENTS:
        return f"intent {parsed['intent']!r} is not allowed"
    if "needs_live_data" not in parsed:
        return "reply has no needs_live_data"
    if not isinstance(parsed["needs_live_data"], bool):
        return "needs_live_data is not true or false"
    if "constraints" in parsed:
        constraints = parsed["constraints"]
        if not isinstance(constraints, dict):
            return "constraints is not an object"
        for key, (is_valid, expected) in CONSTRAINT_CHECKS.items():
            if key in constraints and not (key in OMITTABLE and constraints[key] is None) and not is_valid(constraints[key]):
                return f"constraint {key} is not {expected}"
    if "safety_flags" in parsed:
        flags = parsed["safety_flags"]
        if not isinstance(flags, list) or not all(isinstance(f, str) for f in flags):
            return "safety_flags is not a list of strings"
    return None


REPAIR_REQUEST = ("Your last reply cannot be used: {problem}. Reply again with only the JSON object that has the fields "
                  "intent, needs_live_data, constraints, and safety_flags.")


def _repair_model(model, first_reply):
    """The model to use for the one repair call, or None when no time is left.

    The repair shares the deadline of the first call: its budget is what the first call left, and it is not retried.
    The shared model is copied, never changed. A model without settings is used as it is.
    """
    settings = getattr(model, "settings", None)
    deadline = getattr(settings, "deadline_s", 0) or 0
    if deadline <= 0:
        return model
    remaining = deadline - (getattr(first_reply, "latency_ms", 0) or 0) / 1000
    if remaining <= 0:
        return None
    clone = copy.copy(model)
    clone.settings = replace(settings, deadline_s=remaining, max_retries=0)
    return clone


def _parse(reply):
    """(parsed reply, None) or (None, why it is not JSON). A usable reply still has to pass _problem()."""
    try:
        return (reply.parsed if isinstance(reply.parsed, dict) else json.loads(reply.text)), None
    except (TypeError, ValueError):
        return None, "reply is not valid JSON"


def _ask_model(state: dict, deps):
    """(parsed reply or None, llm_calls, prompt for the trace, errors). A model failure never raises.

    A reply that is JSON but has a missing field or a wrong type gets ONE repair call: the same messages plus the
    reply and the specific problem, so the input really changes. A reply that is not JSON at all was already
    repaired by the LLM layer, so it is not repaired again here. After the repair the rules decide.
    """
    prompt = load_prompt("router")           # a missing prompt file is a repository error and is raised
    messages = _messages(state, prompt.system)
    try:
        model = deps.llm("router")
    except Exception as exc:                  # no model for this role (missing key, bad settings): no call was made, so no call record and no prompt
        return None, [], None, [f"router: model failed: {_short(exc)}; used rules"]
    if model is None:
        return None, [], None, ["router: model failed: no model is configured for the router; used rules"]
    trace_prompt = {"file": prompt.file, "version": prompt.version}
    started = time.perf_counter()
    try:
        reply = model.generate(messages, response_schema=SCHEMA)
    except Exception as exc:                  # timeout, rate limit, deadline, provider error, unusable JSON: the failed call is recorded (#91 format)
        return None, [failed_call(model, exc, started)], trace_prompt, [f"router: model failed: {_short(exc)}; used rules"]
    call = call_entry(reply)                  # None when it cannot be built: the reply is still used (see drop_unrecorded)
    parsed, not_json = _parse(reply)
    if not_json:
        return None, [call], trace_prompt, [f"router: model failed: {not_json}; used rules"]
    problem = _problem(parsed)
    if problem is None:
        return parsed, [call], trace_prompt, []
    repair_model = _repair_model(model, reply)
    if repair_model is None:
        return None, [call], trace_prompt, [f"router: model failed: {problem}; the deadline was used up, no repair; used rules"]
    repair_messages = [*messages, {"role": "assistant", "content": (reply.text or "")[:2000]},
                       {"role": "user", "content": REPAIR_REQUEST.format(problem=problem)}]
    started = time.perf_counter()
    try:
        second = repair_model.generate(repair_messages, response_schema=SCHEMA)
    except Exception as exc:                  # the first call is recorded as it was (ok); the failed repair call is recorded too
        return None, [call, failed_call(repair_model, exc, started)], trace_prompt, [f"router: model failed: {problem}; repair failed: {_short(exc)}; used rules"]
    calls = [call, call_entry(second)]
    parsed, not_json = _parse(second)
    second_problem = not_json or _problem(parsed)
    if second_problem:
        return None, calls, trace_prompt, [f"router: model failed: {second_problem} after one repair (first: {problem}); used rules"]
    return parsed, calls, trace_prompt, [f"router: reply repaired after one retry ({problem})"]


def router(state: dict, deps) -> StepResult:
    text = state["user_text"]
    llm_calls, prompt, errors, parsed = [], None, [], None
    if deps.llm is not None:
        parsed, llm_calls, prompt, errors = _ask_model(state, deps)
        llm_calls, prompt, errors = drop_unrecorded(llm_calls, prompt, errors, "router")
    memory = state.get("memory_constraints") or {}
    rules = parse_constraints(text)            # what the words of this turn say; always computed, used to fill and to check
    conflicts: list[str] = []                   # router_conflict and router_note lines: shown in the trace, never a repair
    filled: list[str] = []
    if parsed is not None:
        intent = parsed["intent"]
        constraints = {k: v for k, v in parsed.get("constraints", {}).items()
                       if k in CONSTRAINT_CHECKS and not (k in OMITTABLE and v is None)}      # _problem() checked the types
        if "sub_categories" in constraints:     # the model's value only; memory was mapped on the turn it came in
            constraints["sub_categories"], notes = _map_sub_categories(constraints["sub_categories"])
            conflicts.extend(notes)
        needs_live = parsed["needs_live_data"]
        flags = list(parsed.get("safety_flags", []))
        for key in OMITTABLE:                   # a price bound or an age the model left out: the rules' value, never the reverse
            if key not in constraints and key in rules:
                constraints[key] = rules[key]
                filled.append(key)
        for key in ("max_price", "min_price"):
            if key in rules and key not in filled and constraints.get(key) is not None and constraints[key] != rules[key]:
                conflicts.append(f"router_conflict: {key} model={constraints[key]} rules={rules[key]}")
    else:
        constraints = dict(rules)
        needs_live = bool(LIVE_WORDS.search(text))
        intent = "comparison" if COMPARE_WORDS.search(text) and memory else "product_search"
        flags = []
        unsafe = unsafe_group(text)             # the net for the rules path; a model that answered is never overridden
        if unsafe:
            intent = "unsafe"
            flags.append("unsafe_request")
            conflicts.append(f"router_note: the rules path marked this request unsafe ({unsafe}); the answerer declines")
    inherited = None
    for key in CONSTRAINT_CHECKS:
        if key not in constraints and key in memory and CONSTRAINT_CHECKS[key][0](memory[key]):   # a bad value is dropped
            constraints[key] = memory[key]
            memory_turn = state.get("memory_turn")
            inherited = memory_turn if memory_turn is not None else state.get("turn_index", 1) - 1
    nothing_to_go_on = not memory and not any(k in constraints for k in ("topic", "max_price", "min_price", "child_age_years"))
    if parsed is None and nothing_to_go_on and intent != "unsafe":    # the rules ask a question; an intent from the model is never overwritten
        intent = "clarification_needed"
    # The child safety flags follow the rules: they are set whenever the words say so, even if the model left them out
    # or gave an older age. The model's own age value stays.
    rules_age = rules.get("child_age_years")
    if (constraints.get("child_age_years") is not None or rules_age is not None or CHILD_WORDS.search(text)) and "for_child" not in flags:
        flags.append("for_child")          # a gift for a child; the guardrail reads this and child_age_years (age may be unknown)
    if constraints.get("child_age_years") is not None and constraints["child_age_years"] < 3 and "child_under_3" not in flags:
        flags.append("child_under_3")
    if rules_age is not None and rules_age < 3 and "child_under_3" not in flags:
        flags.append("child_under_3")
        conflicts.append("router_conflict: child_under_3 model=no rules=yes")
    output = {"intent": intent, "needs_live_data": needs_live, "constraints": constraints, "safety_flags": flags}
    if inherited is not None:
        output["inherited_from_turn"] = inherited
    if filled:
        output["filled_from_rules"] = filled
    summary = {
        "clarification_needed": "No product, budget, or age in the request: ask one question",
        "comparison": "Follow-up comparison; constraints inherited from the earlier turn",
        "unsafe": "Unsafe request: no retrieval, the answerer declines",
        "out_of_scope": "Request outside toy shopping: no retrieval, the answerer declines",
    }.get(intent, "Product search" + (" that asks for current data" if needs_live else ""))
    if errors and parsed is None:
        summary += " (model reply not used; rules decided)"
    elif errors:
        summary += " (model reply repaired after one retry)"
    return StepResult(
        updates={"intent": intent, "needs_live_data": needs_live, "constraints": constraints,
                 "inherited_from_turn": inherited, "safety_flags": flags},
        summary=summary, output=output, llm_calls=llm_calls, prompt=prompt, errors=errors + conflicts,
    )
