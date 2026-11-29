"""The model part of the answerer (issue B6): one highlight per product and a spoken summary, nothing else.

The model never writes a product, a price, an age, a caution or a citation. It gets the retrieved products and returns
{spoken_summary, items: [{doc_id, highlight}]}. Code puts each highlight on the line of its product (the line, the rows and the
citations are built from the retrieved data as before), drops an item whose doc_id is not one of the shown rows, and falls back to
the template answer when the model fails or returns something unusable. Nothing here raises: a failed or odd reply, or a prompt
file that cannot be read, becomes an errors line, never a crashed turn. The prompt file is read only when a model is going to be called. The model is called once per turn; a revision after the critic never calls it again.
"""
from __future__ import annotations

import json
import logging
import re
import time
from dataclasses import dataclass, field

from voice_aisle_agent.agent.guardrails.age_safety import CLAIM_PATTERNS, claim_problems, effective_min_age
from voice_aisle_agent.agent.llm import LLMCallError, StructuredOutputError
from voice_aisle_agent.agent.prompts import load_prompt

logger = logging.getLogger(__name__)

PROMPT = "answerer_critic"
HISTORY_MESSAGES = 6          # how many earlier messages the model sees (the same as the router)
MAX_SPOKEN_WORDS = 40         # about 15 seconds of speech (docs/contracts/voice_interface.md)
MAX_HIGHLIGHT_CHARS = 160
MAX_FEATURE_CHARS = 400       # how much of a product's text the model gets

# Declared key by key: with a bare {"type": "object"} Gemini's structured output returns an empty object.
SCHEMA = {
    "type": "object",
    "required": ["spoken_summary", "items"],
    "properties": {
        "spoken_summary": {"type": "string"},
        "items": {"type": "array", "items": {
            "type": "object", "required": ["doc_id", "highlight"],
            "properties": {"doc_id": {"type": "string"}, "highlight": {"type": "string"}}}},
    },
}

# Safety PHRASES, not bare words: "Flame Racer" and "Safe Cracker" are toys, "flame retardant" and "safe for" are claims. The model states no
# safety claim at all, in a highlight or in the spoken summary; the cautions come from the code (age and small-parts rules).
SAFETY_WORDS = re.compile(
    r"\b(?:(?:child|kid|baby|toddler|infant)[- ]safe|safe\s+(?:for|to|and|when|around|with|enough)|(?:is|are|very|really|totally|perfectly|completely|a|an)\s+safe\b(?![- ]?crack)|safety[- ](?:tested|certified|approved|rated|standards?)"
    r"|(?:tested|certified|approved)\s+(?:as\s+)?safe|non-?\s?toxic|toxin[- ]free|free\s+(?:of|from)\s+(?:toxins?|lead|bpa|phthalates?|small\s+parts?)"
    r"|(?:lead|bpa|phthalates?|latex|pvc)[- ]free|(?:no|without)\s+(?:lead|bpa|phthalates?|small\s+parts?)|bpa|phthalates?|hypoallergenic"
    r"|choking(?:\s+hazards?)?|(?:safety|health)\s+hazards?|small\s+parts?|flame[- ](?:retardant|resistant|proof))\b", re.IGNORECASE)
NUMBER_WORDS = ("zero|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|thirteen|fourteen|fifteen|sixteen|seventeen|eighteen|nineteen|"
                "twenty|thirty|forty|fifty|sixty|seventy|eighty|ninety|hundred|thousand")
AUDIENCE = r"(?:babies|baby|infants?|newborns?|toddlers?|preschoolers?|child|children|kids?|boys?|girls?|your|their|anyone|everyone|all\s+ages|ages?|little\s+ones|young|\d)"
# A suitability or audience statement: who the toy is safe or good for, who plays with it, or a child's age. The age and every caution come
# from the code, never from the model's words.
SUITABILITY = re.compile(
    rf"\b(?:safe|suitable|appropriate|recommended|designed|made|intended)\s+for\b"
    rf"|\b(?:perfect|great|ideal|good|best|fun|right)\s+(?:for|with)\s+(?:\w+\s+){{0,2}}{AUDIENCE}\b"
    r"|\bwith\s+(?:babies|infants|toddlers|newborns|children|kids)\b"
    r"|\b(?:babies|infants|newborns|toddlers?)\b"
    r"|\b\d+(?:\.\d+)?\s*-?\s*(?:year|yr|month|mo)s?\s*-?\s*(?:olds?)?\b|\bages?\s+\d|\b(?:under|over|above|from)\s+\d+\s*(?:years?|months?)\b"
    rf"|\b(?:{NUMBER_WORDS})(?:[- ]and[- ]a[- ]half)?\s*-?\s*(?:year|yr|month)s?\s*-?\s*(?:olds?)?\b|\bages?\s+(?:{NUMBER_WORDS})\b"
    rf"|\b(?:under|over|above|from)\s+(?:{NUMBER_WORDS})\s+(?:years?|months?)\b",
    re.IGNORECASE)
_NUM = r"\d[\d,]*(?:\.\d+)?"
_UNITS = r"inch(?:es)?|in\b|cm|mm|m\b|ft\b|feet|foot|yards?|oz\b|ounces?|lbs?\b|pounds?|kg\b|g\b|grams?|ml\b|l\b|liters?|litres?|%|pieces?|pcs\b|years?|months?|x\b|-"
# A price is a number after "$", "US$" or "USD", before "dollars", "bucks" or "USD", or a bare number with two decimals ("just 4.99") that
# is not followed by a unit ("2.5 inches", "ages 3 to 5" and "30 pieces" are not prices).
# The critic gives a sentence with one of these words to every row of the table; a highlight is about one product, so it may not use them.
PLURAL_QUANTIFIERS = re.compile(r"\b(?:each|every|all|both|these|those)\b", re.IGNORECASE)
DOLLARS = re.compile(rf"(?:us\s?\$|usd|\$)\s?({_NUM})|({_NUM})\s*(?:dollars?|bucks?|usd)\b|(?<![\w.,$])(\d+\.\d{{2}})(?!\d)(?!\s*(?:{_UNITS}))", re.IGNORECASE)
SPELLED_DOLLARS = re.compile(rf"\b(?:{NUMBER_WORDS})\b[\w\s-]{{0,30}}?\b(?:dollars?|bucks?|usd)\b", re.IGNORECASE)     # cannot be checked: never allowed
LINK = re.compile(r"https?://|\bwww\.|\b[\w-]+\.(?:com|org|net|io|co|shop|store)\b", re.IGNORECASE)
NEGATIVE_STOCK = re.compile(r"\b(?:out of stock|sold out|unavailable|not available|not in stock|back ?ordered)\b", re.IGNORECASE)
POSITIVE_STOCK = re.compile(r"\b(?:in[- ]stock|available)\b", re.IGNORECASE)
# Nothing in the data or in a live result supports these, even when the availability is known: never allowed. They are PHRASES about buying
# ("free shipping", "ships free", "on sale"); a toy word such as a pirate ship, a delivery truck, a bake sale set or a deal of cards is fine.
_SPEED = r"(?:fast|quick|express|rush|standard|same[- ]day|next[- ]day|(?:one|two|three|four|five|\d+)[- ]day)"
SHIPPING_WORDS = re.compile(
    rf"\b(?:free\s+(?:shipping|delivery)|{_SPEED}\s+(?:shipping|delivery)|shipping\s+(?:is\s+)?(?:included|cost|costs|fees?|available|calculated|options?|rates?)"
    r"|(?:ships?|shipped)\s+(?:free|for\s+free|in|within|today|tomorrow|fast|soon|next|from|to|directly)"
    r"|deliver(?:ed|s)?\s+(?:to|by|in|within|today|tomorrow|free|straight|right)|deliver(?:y|ies)\s+(?:in|within|by|times?|dates?|fees?|options?|available)"
    r"|pre-?orders?|on\s+sale|for\s+sale|sale\s+(?:price|ends?|today|now)|\d+\s*%\s*off|discount(?:s|ed)?|limited[- ]time|special\s+(?:offer|promotion|deal)"
    r"|promo(?:tion|tional)?\s+(?:code|price|offer|this)|promo\s+code|coupons?|(?:a\s+)?(?:great|good|hot|best|big)\s+deals?)\b", re.IGNORECASE)
STOCK_WORDS = re.compile(rf"{NEGATIVE_STOCK.pattern}|{POSITIVE_STOCK.pattern}|{SHIPPING_WORDS.pattern}|\bavailability\b", re.IGNORECASE)
SENTENCE_BREAK = re.compile(r"(?<=[.!?])\s+(?=[A-Z0-9\"'])")


@dataclass
class ModelOutcome:
    highlights: dict = field(default_factory=dict)     # doc_id -> a clean one-sentence highlight
    spoken: str | None = None                           # the model's spoken summary when it is usable, else None (use the template's)
    llm_calls: list = field(default_factory=list)
    prompt: dict | None = None
    errors: list = field(default_factory=list)


def _short(exc: Exception) -> str:
    """One line for the trace errors; a failed provider call keeps its status and, for a deadline, the last provider status."""
    line = " ".join(f"{type(exc).__name__}: {exc}".split())[:120]
    if isinstance(exc, LLMCallError):
        line += f" (status={exc.status}, last_status={exc.last_status})"
    return line


def _is_number(value) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def clean_highlight(text) -> str | None:
    """One short sentence on one line, or None when there is nothing usable."""
    if not isinstance(text, str):
        return None
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    if not lines:
        return None
    sentence = SENTENCE_BREAK.split(re.sub(r"^[-*•\s]+", "", lines[0]), maxsplit=1)[0]
    sentence = " ".join(sentence.split())
    if len(sentence) > MAX_HIGHLIGHT_CHARS:
        sentence = sentence[:MAX_HIGHLIGHT_CHARS].rsplit(" ", 1)[0]
    sentence = sentence.rstrip(" ,;:-")
    if not sentence:
        return None
    return sentence if sentence.endswith((".", "!", "?")) else sentence + "."


def _amounts(text: str) -> list[float]:
    found = []
    for match in DOLLARS.finditer(text):
        try:
            found.append(float(next(g for g in match.groups() if g).replace(",", "")))
        except ValueError:
            found.append(float("nan"))
    return found


def names_unlisted_product(spoken: str, rows: list, others: list) -> bool:
    """True when the spoken summary names a product that is not a row of the table: a retrieved product left out of it, a product of an
    earlier turn, or a capitalized name that no row's title or brand contains. The voice may name only what the table and its citations show."""
    shown_titles = " ".join(str(r.get("title") or "") for r in rows)       # the words of the shown rows are never evidence of another product,
    shown_brands = " ".join(str(r.get("brand") or "") for r in rows)       # so a brand or a word that a shown row also has is not a match
    for other in others:
        if re.search(rf"\b{re.escape(str(other.get('doc_id', '')).lower())}\b", spoken.lower()) and other.get("doc_id"):
            return True
        if other.get("title") and names_product(spoken, other["title"], other.get("brand"), own_title=shown_titles, own_brand=shown_brands):
            return True
    row_words = {w for r in rows for w in _words(r["title"]) + _words(r.get("brand"))}
    for sentence in SENTENCE_BREAK.split(spoken):
        tokens = re.findall(r"[A-Za-z0-9][\w'-]*|&", sentence)
        run: list[str] = []
        for token in tokens[1:] + ["."]:                 # the first word of a sentence is capitalized anyway
            if token[0].isupper() and token != "I":
                run.append(token)
                continue
            if len(run) >= 2 and not all(w.lower() in row_words for w in run):
                return True
            run = []
    return False


_UNITS_WORDS = {"zero": 0, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10, "eleven": 11, "twelve": 12,
                "thirteen": 13, "fourteen": 14, "fifteen": 15, "sixteen": 16, "seventeen": 17, "eighteen": 18, "nineteen": 19}
_TENS_WORDS = {"twenty": 20, "thirty": 30, "forty": 40, "fifty": 50, "sixty": 60, "seventy": 70, "eighty": 80, "ninety": 90}
_DIGITS = re.compile(r"\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?|\.\d+")


def _number_values(text) -> set[float]:
    """Every number a text states, as values: digits ("1,000", "1000", ".5", "0.5", `18"`) and number words ("twelve", "twenty-four", "two hundred
    and five"). A lone "one" is not read as a number ("one of a kind", "no one"), so "one" counts only inside "twenty one" or "one hundred"."""
    if not isinstance(text, str):
        return set()
    values = {round(float(m.group(0).replace(",", "")), 6) for m in _DIGITS.finditer(text)}
    run: list[str] = []

    def flush():
        total = current = 0
        for word in run:
            if word == "hundred":
                current = max(current, 1) * 100
            elif word == "thousand":
                total, current = total + max(current, 1) * 1000, 0
            else:
                current += _UNITS_WORDS.get(word, _TENS_WORDS.get(word, 1 if word == "one" else 0))
        if run and not (run == ["one"] or all(w in ("and",) for w in run)):
            values.add(float(total + current))
        run.clear()

    for word in re.findall(r"[a-z]+", text.lower()):
        if word in _UNITS_WORDS or word in _TENS_WORDS or word in ("hundred", "thousand") or word == "one":
            if run and run[-1] in _UNITS_WORDS or run and run[-1] == "one":       # "two one" is two numbers, not three
                if word in _UNITS_WORDS or word in _TENS_WORDS or word == "one":
                    flush()
            run.append(word)
        elif word == "and" and run and run[-1] in ("hundred", "thousand"):
            run.append(word)
        else:
            while run and run[-1] == "and":
                run.pop()
            flush()
    while run and run[-1] == "and":
        run.pop()
    flush()
    return values


def number_problem(highlight: str, product: dict, row: dict) -> str | None:
    """A number in the highlight that the product's own title and text do not state (a count, a size, a year), or None. A price is left to
    the price check. The check is against the full text, which is more lenient than the 400 characters the model saw."""
    stated = _number_values(" ".join(str(v) for v in (product.get("title") or row.get("title"), product.get("features_text")) if v))
    unknown = sorted(n for n in _number_values(DOLLARS.sub(" ", highlight)) if n not in stated)
    if unknown:
        return "it has a number the product text does not state: " + ", ".join(f"{n:g}" for n in unknown[:3])
    return None


def _sentences(text: str) -> list[str]:
    return [part for part in SENTENCE_BREAK.split(text.strip()) if part.strip()]


def spoken_problem(spoken, rows: list, constraints: dict, others: list | None = None, products: list | None = None) -> str | None:
    """Why a model spoken summary may not be used, or None. It must be short, claim-free, name only products of the table, and have no age.
    A dollar amount passes only in a sentence that names the row it belongs to and equals that row's shown price. A number (digits or words)
    must be the number of rows shown or stated in a shown product's own title or text. `constraints` is kept for the callers."""
    if not isinstance(spoken, str) or not spoken.strip():
        return "it is empty"
    if names_unlisted_product(spoken, rows, others or []):
        return "it names a product that is not in the table"
    if len(spoken.split()) > MAX_SPOKEN_WORDS:
        return f"it is over {MAX_SPOKEN_WORDS} words"
    if any(pattern.search(spoken) for pattern in CLAIM_PATTERNS) or SAFETY_WORDS.search(spoken):
        return "it makes a safety or material claim"
    if SUITABILITY.search(spoken):
        return "it states an age or who the toy suits (the age comes from the code)"
    if STOCK_WORDS.search(spoken) or SPELLED_DOLLARS.search(spoken) or LINK.search(spoken):      # no live evidence sits next to the speech
        return "it has stock, shipping, promotion, link or spelled-out price wording"
    for sentence in _sentences(spoken):
        amounts = _amounts(sentence)
        if not amounts:
            continue
        named = [r for r in rows if names_product(sentence, r["title"], r.get("brand"))]
        prices = [r["price"] for r in named if _is_number(r.get("price"))]
        wrong = [found for found in amounts if not any(round(found, 2) == round(price, 2) for price in prices)]
        if wrong:
            return "it has a price that is not the shown price of the product named in the same sentence: " + ", ".join(f"${w:.2f}" for w in wrong[:3])
    by_id = {p.get("doc_id"): p for p in products or [] if isinstance(p, dict)}
    stated = {float(len(rows))}
    for r in rows:
        product = by_id.get(r["doc_id"]) or {}
        stated |= _number_values(" ".join(str(v) for v in (product.get("title") or r.get("title"), product.get("features_text")) if v))
    unknown = sorted(n for n in _number_values(DOLLARS.sub(" ", spoken)) if n not in stated)
    if unknown:
        return "it has a number that is neither the number of products shown nor in a shown product's text: " + ", ".join(f"{n:g}" for n in unknown[:3])
    return None


def spoken_ok(spoken, rows: list, constraints: dict, others: list | None = None, products: list | None = None) -> bool:
    return spoken_problem(spoken, rows, constraints, others, products) is None


def _live_availability(state: dict, row: dict) -> str | None:
    """"in_stock" or "out_of_stock" when the live result cited for this row says so explicitly, else None."""
    if row.get("source") not in ("both", "live"):
        return None
    match = next((m for m in state.get("reconciled", []) if isinstance(m, dict) and m.get("doc_id") == row["doc_id"]), None)
    live = next((r for r in state.get("live_results", []) if isinstance(r, dict) and match and r.get("url") == match.get("live_url")), None)
    availability = live.get("availability") if live else None
    return availability if availability in ("in_stock", "out_of_stock") else None


STOP_WORDS = frozenset("a an and the of for with by in to on set kit toy toys pack kids kid boys girls ages age years year pieces piece pcs count".split())


def _words(text) -> list[str]:
    return re.findall(r"[a-z0-9]+", text.lower()) if isinstance(text, str) else []


def names_product(text: str, title: str, brand=None, *, own_title: str = "", own_brand=None) -> bool:
    """True when `text` names the product `title` (with `brand`) by its full title, a run of three of its title words, its first two
    distinctive words, or its brand. Words of the writer's own title and brand never count: they are the same product's words."""
    own = set(_words(own_title)) | set(_words(own_brand)) | STOP_WORDS
    spoken = _words(text)
    joined = " " + " ".join(spoken) + " "
    words = _words(title)
    if words and " " + " ".join(words) + " " in joined:
        return True
    for i in range(min(len(words), 8) - 2):
        run = words[i:i + 3]
        if not all(w in own for w in run) and " " + " ".join(run) + " " in joined:
            return True
    distinct = [w for w in words if w not in own]
    if len(distinct) >= 2 and all(w in spoken for w in distinct[:2]):
        return True
    whole_brand = _words(brand)                         # a brand a shown row shares is "own", so it needs a title word no shown row has beside it
    if whole_brand and distinct and all(w in spoken for w in whole_brand) and any(w in spoken for w in distinct):
        return True
    brand_words = [w for w in whole_brand if w not in own]
    return bool(brand_words) and all(w in spoken for w in brand_words)


def highlight_problem(state: dict, row: dict, highlight: str, rows: list, product: dict) -> str | None:
    """Why a highlight may not be shown, or None. Checked in code, whatever the model was told."""
    lowered = highlight.lower()
    for other in rows:
        if other["doc_id"] != row["doc_id"] and (re.search(rf"\b{re.escape(other['doc_id'].lower())}\b", lowered)
                                                 or names_product(highlight, other["title"], other.get("brand"), own_title=row["title"], own_brand=row.get("brand"))):
            return "it names another product"
    if LINK.search(highlight):
        return "it has a link"
    allowed = [v for v in (row.get("price"), row.get("price_per_piece")) if _is_number(v)]
    if SPELLED_DOLLARS.search(highlight) or any(not any(round(found, 2) == round(price, 2) for price in allowed) for found in _amounts(highlight)):
        return "it has a price the table does not show"
    if SHIPPING_WORDS.search(highlight):
        return "it has shipping, delivery or promotion wording"
    if SAFETY_WORDS.search(highlight):
        return "it makes a safety claim (the cautions come from the age and small-parts rules, not from the model)"
    if STOCK_WORDS.search(highlight):
        availability = _live_availability(state, row)
        negative = bool(NEGATIVE_STOCK.search(highlight))
        positive = bool(POSITIVE_STOCK.search(NEGATIVE_STOCK.sub(" ", highlight)))      # "not in stock" is a negative statement only
        if availability is None:
            return "it has a stock word and no live result says so"
        if (negative and availability != "out_of_stock") or (positive and availability == "out_of_stock") or (positive and negative):
            return "its stock word contradicts the live result"
    unknown_number = number_problem(highlight, product, row)
    if unknown_number:
        return unknown_number
    if PLURAL_QUANTIFIERS.search(highlight):
        return "it has a plural word (each, every, all, both, these, those) in a line about one product"
    if SUITABILITY.search(highlight):
        return "it says who the toy is safe or good for"
    claims = claim_problems(f"- {row['title']}: {highlight}", [row], [product])
    if claims:
        return "a claim this product's text does not make: " + ", ".join(sorted(claims))
    return None


def numbered(notes: list) -> list:
    """The notes as errors lines: "answerer_note: 1. ...". They are shown in the trace and never count as a repair."""
    return [f"answerer_note: {i}. {note}" for i, note in enumerate(notes, start=1)]


def check_highlights(state: dict, rows: list, highlights: dict) -> tuple[dict, list]:
    """(the highlights that pass, a note for each one that was dropped). A dropped highlight leaves the template line."""
    by_id = {r.get("doc_id"): r["product"] for r in state.get("private_results", []) if isinstance(r, dict) and isinstance(r.get("product"), dict)}
    by_row = {r["doc_id"]: r for r in rows}
    kept, notes = {}, []
    for doc_id, highlight in highlights.items():
        problem = highlight_problem(state, by_row[doc_id], highlight, rows, by_id.get(doc_id, {}))
        if problem:
            notes.append(f"dropped a highlight for {doc_id} ({problem}); the template line is used")
        else:
            kept[doc_id] = highlight
    return kept, notes


def _unshown_products(state: dict, rows: list) -> list:
    """Products the voice must not name: retrieved but not in the table, and the ones the assistant listed in earlier turns."""
    shown = {r["doc_id"] for r in rows}
    others = [{"doc_id": r.get("doc_id"), "title": r["product"].get("title"), "brand": r["product"].get("brand")}
              for r in state.get("private_results", []) if isinstance(r, dict) and isinstance(r.get("product"), dict) and r.get("doc_id") not in shown]
    for message in state.get("messages") or []:
        if isinstance(message, dict) and message.get("role") == "assistant" and isinstance(message.get("content"), str):
            others += [{"title": m.group(1)} for m in re.finditer(r"^- (.+?): (?:recommended age|age not stated)\b", message["content"], re.MULTILINE)]      # a title can hold a colon
    return [o for o in others if not any(o.get("title") == r["title"] for r in rows)]


def _messages(state: dict, system_text: str, rows: list) -> list:
    memory = state.get("memory_constraints") or {}
    history = [{"role": m["role"], "content": m["content"]} for m in (state.get("messages") or [])[-HISTORY_MESSAGES:]]
    by_id = {r.get("doc_id"): r["product"] for r in state.get("private_results", []) if isinstance(r, dict) and isinstance(r.get("product"), dict)}
    products = []
    for row in rows:
        product = by_id.get(row["doc_id"], {})
        products.append({"doc_id": row["doc_id"], "title": row["title"], "brand": row.get("brand"), "price": row.get("price"),
                         "minimum_age_years": effective_min_age(product) if product else row.get("min_age_years"),
                         "piece_count": row.get("piece_count"),
                         "text": (product.get("features_text") or "")[:MAX_FEATURE_CHARS]})
    request = f"Shopper request: {state['user_text']}\nProducts (use only these, never add one):\n{json.dumps(products, ensure_ascii=False, indent=1)}"
    return [
        {"role": "system", "content": system_text},
        {"role": "system", "content": "Constraints from earlier turns: " + json.dumps(memory, sort_keys=True)},
        *history,
        {"role": "user", "content": request},
    ]


def _unusable(why: str, call: dict, prompt: dict) -> ModelOutcome:
    return ModelOutcome(llm_calls=[call], prompt=prompt, errors=[f"answerer: model reply unusable ({why}); used the template"])


def failed_call(model, exc: Exception, started: float) -> dict:
    """The llm_calls entry for a call that failed, in the contract format of trace.schema.json (#83): outcome "error", the error type, the HTTP
    status (null without an HTTP response) and the last status seen before a deadline, the model that was REQUESTED, no finish reason. Token
    counts are added only when a response came back with usage (all three or none)."""
    is_call_error = isinstance(exc, LLMCallError)
    call = {
        "provider": str(getattr(model, "provider", "") or "unknown"),
        "model_id": str(getattr(getattr(model, "settings", None), "model", "") or "unknown"),
        "latency_ms": max(0, int((time.perf_counter() - started) * 1000)),
        "attempts": max(1, exc.attempts) if is_call_error else (2 if isinstance(exc, StructuredOutputError) else 1),      # a repair request is a second request
        "outcome": "error",
        "error_type": type(exc).__name__,
        "http_status": exc.status if is_call_error else None,
        "last_http_status": exc.last_status if is_call_error else None,
    }
    usage = getattr(exc, "usage", None)
    counts = [getattr(usage, name, None) for name in ("input_tokens", "output_tokens", "thinking_tokens")]
    if all(isinstance(n, int) and not isinstance(n, bool) and n >= 0 for n in counts):
        call.update(input_tokens=counts[0], output_tokens=counts[1], thinking_tokens=counts[2])
    return call


def ask_model(state: dict, rows: list, deps) -> ModelOutcome:
    """The highlights and the spoken summary from the model, or an empty outcome that makes the answerer use the template."""
    if getattr(deps, "llm", None) is None or not rows:
        return ModelOutcome()
    try:
        model = deps.llm("answerer")
    except Exception as exc:                          # a factory that fails (missing key, bad settings): no call is recorded
        return ModelOutcome(errors=[f"answerer: model failed: {_short(exc)}; used the template"])
    if model is None:                                 # no model configured for this role: the template runs, nothing to report, no prompt is read
        return ModelOutcome()
    try:
        prompt = load_prompt(PROMPT)
    except Exception as exc:                          # missing, unreadable or incomplete prompt file: the template answer, never a crashed turn
        note = f"the prompt file prompts/{PROMPT}.md could not be read ({type(exc).__name__}); the template answer is used"
        logger.warning("answerer prompt could not be loaded: %s", exc)
        return ModelOutcome(errors=numbered([note]))
    trace_prompt = {"file": prompt.file, "version": prompt.version}
    try:
        messages = _messages(state, prompt.system, rows)      # built before the call: a failure here is not a model failure and makes no call record
    except Exception as exc:
        return ModelOutcome(errors=[f"answerer: could not build the model request ({_short(exc)}); used the template"])
    started = time.perf_counter()
    try:
        reply = model.generate(messages, response_schema=SCHEMA)
        call = reply.to_trace()
    except Exception as exc:                          # timeout, rate limit, deadline, provider error, bad JSON: the failed call is recorded
        return ModelOutcome(llm_calls=[failed_call(model, exc, started)], prompt=trace_prompt,
                            errors=[f"answerer: model failed: {_short(exc)}; used the template"])
    parsed = getattr(reply, "parsed", None)
    if not isinstance(parsed, dict):
        return _unusable("not a JSON object", call, trace_prompt)
    if not isinstance(parsed.get("spoken_summary"), str):
        return _unusable("no spoken_summary text", call, trace_prompt)
    items = parsed.get("items")
    if not isinstance(items, list) or not items:
        return _unusable("no items", call, trace_prompt)
    shown = {r["doc_id"] for r in rows}
    retrieved = {r.get("doc_id") for r in state.get("private_results", []) if isinstance(r, dict)}
    highlights, notes = {}, []
    for item in items:
        doc_id = item.get("doc_id") if isinstance(item, dict) else None
        if not isinstance(doc_id, str):
            notes.append("an item without a usable doc_id was dropped")
        elif doc_id in highlights:
            notes.append(f"the highlight for {doc_id} came more than once; the first one is used and this one was dropped")
        elif doc_id not in shown:
            notes.append(f"doc_id {doc_id} is not shown in the table; its highlight was dropped" if doc_id in retrieved
                         else f"doc_id {doc_id} is not a product of this answer; its highlight was dropped")
        else:
            highlight = clean_highlight(item.get("highlight"))
            if highlight:
                highlights[doc_id] = highlight
            else:
                notes.append(f"the highlight for {doc_id} was empty or not text; the template line is used")
    if not highlights:
        return ModelOutcome(llm_calls=[call], prompt=trace_prompt,
                            errors=["answerer: model reply unusable (no usable item); used the template"] + numbered(notes))
    highlights, dropped = check_highlights(state, rows, highlights)
    notes += dropped
    if not highlights:
        return ModelOutcome(llm_calls=[call], prompt=trace_prompt, errors=["answerer: no highlight passed the checks; used the template"] + numbered(notes))
    spoken = parsed["spoken_summary"].strip()
    shown_products = [r["product"] for r in state.get("private_results", []) if isinstance(r, dict) and isinstance(r.get("product"), dict) and r.get("doc_id") in shown]
    problem = spoken_problem(spoken, rows, state.get("constraints") or {}, _unshown_products(state, rows), shown_products)
    if problem:
        notes.append(f"the model's spoken summary was not used ({problem}); the template summary is used")
    return ModelOutcome(highlights=highlights, spoken=None if problem else spoken, llm_calls=[call], prompt=trace_prompt, errors=numbered(notes))
