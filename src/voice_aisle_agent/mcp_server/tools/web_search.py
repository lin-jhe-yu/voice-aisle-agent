"""web.search on the Serper API (issue B2; provider chosen in docs/decisions/001-search-api.md).

Flow of one call:
1. Work out the effective domains: the request's `domains` narrowed to the allow-list (a caller can
   narrow the allow-list, never widen it).
2. Serve from the TTL cache when the same query and domains were fetched less than 180 s ago
   (`cached: true`, the original `retrieved_at` is kept, so the age of the data stays visible).
3. Otherwise check the rate limit and the query budget, call Serper once (up to 10 results cost one
   query), and count the query.
4. Normalize every hit to {title, url, snippet, price, availability, source_domain, retrieved_at} and
   drop hits whose domain is not allow-listed. `price` is a USD amount the result states (a `price`
   field or a "$12.99" in the snippet), never estimated; anything else is null. `availability` comes
   from explicit wording ("in stock", "out of stock"), otherwise "unknown".

The key is read from SEARCH_API_KEY and is never logged or returned.
"""
from __future__ import annotations

import copy
import json
import logging
import os
import re
import time
import urllib.error
import urllib.request
import uuid
from collections.abc import Callable
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from ..cache import DEFAULT_TTL_S, TTLCache
from ..ratelimit import QueryBudget, TokenBucket

logger = logging.getLogger("voice_aisle_agent.mcp_server")

SERPER_BASE_URL = "https://google.serper.dev"
UPSTREAM_RESULTS = 10  # Serper charges one query for up to 10 results; fetch 10, filter, then trim

# Large US retailers and toy makers that sell the slice's products. Override with
# WEB_SEARCH_ALLOWED_DOMAINS (comma-separated). Subdomains match (www.walmart.com -> walmart.com).
DEFAULT_ALLOWED_DOMAINS = (
    "amazon.com", "walmart.com", "target.com", "kohls.com", "macys.com", "bestbuy.com",
    "barnesandnoble.com", "costco.com", "samsclub.com", "kmart.com", "zulily.com",
    "lego.com", "hasbro.com", "mattel.com", "shop.mattel.com", "melissaanddoug.com",
    "fatbraintoys.com", "learningresources.com", "crayola.com", "ravensburger.us",
)

_PRICE = re.compile(r"(?<![\w$])\$\s?(\d{1,4}(?:,\d{3})*(?:\.\d{2})?)(?!\d)")
_BARE_PRICE = re.compile(r"^\s*\$?\s?(\d{1,4}(?:,\d{3})*(?:\.\d{1,2})?)\s*$")
# Negations are checked first, so "not in stock" or "currently not in stock at this store" never reads as
# in stock. "Add to cart" is not evidence of stock (many sites show it for back-ordered items).
_OUT_OF_STOCK = re.compile(
    r"\b(out of stock|sold out|unavailable|no longer (?:available|sold|in stock)"
    r"|not (?:\w+ ){0,2}(?:in stock|available))\b",
    re.I,
)
_IN_STOCK = re.compile(r"\b(in stock|available now|ships today)\b", re.I)
# Words that make a dollar amount something other than the item's current price: an old price ("was"),
# a threshold ("over", "under", "free shipping"), a range start ("from", "starting at"), or a saving.
_NOT_A_PRICE_BEFORE = re.compile(
    r"\b(was|were|over|under|from|save|saving|free shipping|starting at|as low as|up to|reg\.?|regular|list|msrp)\W*$"
    # shipping and order thresholds worded loosely, e.g. "Free standard shipping with $35 orders" (seen live)
    r"|\b(shipping|delivery|orders?|purchases?|spend)\b(?:\W+\w+){0,3}\W*$",
    re.I,
)
_NOT_A_PRICE_AFTER = re.compile(r"^\W*(off|or more|and up|\+|orders?\b|purchases?\b)", re.I)


class WebSearchConfigError(RuntimeError):
    """web.search cannot run with the current settings (for example no key)."""


def _float_env(name: str, default: float) -> float:
    raw = os.environ.get(name, "").strip()
    return float(raw) if raw else default


def allowed_domains_from_env() -> tuple[str, ...]:
    raw = os.environ.get("WEB_SEARCH_ALLOWED_DOMAINS", "").strip()
    if not raw:
        return DEFAULT_ALLOWED_DOMAINS
    return tuple(d.strip().lower().removeprefix("www.") for d in raw.split(",") if d.strip())


def domain_of(url: str) -> str:
    host = (urlparse(url).hostname or "").lower()
    return host.removeprefix("www.")


def domain_allowed(domain: str, allowed: tuple[str, ...] | list[str]) -> bool:
    return any(domain == a or domain.endswith("." + a) for a in allowed)


def _single_price(text: str) -> float | None:
    """The price in free text, only when it is unambiguous: exactly one dollar amount, and the words
    around it do not make it an old price, a threshold, a range start, or a saving. Otherwise None:
    a missing price is safer than a wrong one, because the answer cites it to the user."""
    matches = list(_PRICE.finditer(text))
    if len(matches) != 1:
        return None
    match = matches[0]
    before = text[max(0, match.start() - 25):match.start()]
    after = text[match.end():match.end() + 12]
    if _NOT_A_PRICE_BEFORE.search(before) or _NOT_A_PRICE_AFTER.search(after):
        return None
    return float(match.group(1).replace(",", ""))


def parse_price(*texts: Any) -> float | None:
    """USD price from the given values in order: the price field first (a number, "$12.99", or a bare
    "12.99"), then free text such as the snippet, which counts only when unambiguous (_single_price)."""
    for index, text in enumerate(texts):
        if text is None or isinstance(text, bool):
            continue
        if isinstance(text, (int, float)):
            return float(text) if text >= 0 else None
        text = str(text)
        bare = _BARE_PRICE.match(text) if index == 0 else None  # a bare number only in the price field
        if bare:
            return float(bare.group(1).replace(",", ""))
        price = _single_price(text)
        if price is not None:
            return price
    return None


def parse_availability(*texts: Any) -> str:
    joined = " ".join(str(t) for t in texts if t)
    if _OUT_OF_STOCK.search(joined):
        return "out_of_stock"
    if _IN_STOCK.search(joined):
        return "in_stock"
    return "unknown"


def normalize_serper(payload: dict, retrieved_at: str) -> list[dict]:
    """Serper organic and shopping hits -> contract results (before the domain filter)."""
    items = list(payload.get("organic") or []) + list(payload.get("shopping") or [])
    results = []
    for item in items:
        url = item.get("link") or ""
        if not url.startswith(("http://", "https://")):
            continue
        attributes = item.get("attributes") or {}
        attr_text = " ".join(f"{k}: {v}" for k, v in attributes.items()) if isinstance(attributes, dict) else ""
        snippet = item.get("snippet") or ""
        price_field = item.get("price") or (attributes.get("Price") if isinstance(attributes, dict) else None)
        results.append({
            "title": item.get("title") or "",
            "url": url,
            "snippet": snippet,
            "price": parse_price(price_field, snippet),
            "availability": parse_availability(item.get("availability"), item.get("delivery"), attr_text, snippet),
            "source_domain": domain_of(url),
            "retrieved_at": retrieved_at,
        })
    return results


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def serper_transport(endpoint: str, body: dict, api_key: str, timeout_s: float) -> dict:
    """POST to Serper and return the JSON payload. The key goes in a header, never in a URL or log."""
    request = urllib.request.Request(
        f"{SERPER_BASE_URL}/{endpoint}",
        data=json.dumps(body).encode("utf-8"),
        headers={"X-API-KEY": api_key, "Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout_s) as response:
            return json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:  # status only: the body can echo request details
        raise RuntimeError(f"Serper returned HTTP {exc.code}") from None


class WebSearch:
    """Callable backend: `WebSearch(...)(request) -> response` (web_search.schema.json shapes)."""

    provider = "serper"
    source = "serper"

    def __init__(
        self,
        api_key: str | None = None,
        *,
        allowed_domains: tuple[str, ...] | None = None,
        endpoint: str | None = None,
        cache: TTLCache | None = None,
        bucket: TokenBucket | None = None,
        budget: QueryBudget | None = None,
        transport: Callable[[str, dict, str, float], dict] = serper_transport,
        timeout_s: float | None = None,
        now: Callable[[], str] = _utc_now,
    ):
        self._api_key = api_key if api_key is not None else os.environ.get("SEARCH_API_KEY", "").strip()
        provider = (os.environ.get("SEARCH_API_PROVIDER") or "serper").strip().lower()
        if provider != "serper":
            raise WebSearchConfigError(f"SEARCH_API_PROVIDER={provider!r} is not implemented; use serper")
        self.allowed_domains = allowed_domains or allowed_domains_from_env()
        self.endpoint = endpoint or os.environ.get("WEB_SEARCH_ENDPOINT", "").strip() or "search"
        if self.endpoint not in ("search", "shopping"):
            raise WebSearchConfigError("WEB_SEARCH_ENDPOINT must be 'search' or 'shopping'")
        self.cache = cache if cache is not None else TTLCache(ttl_s=_float_env("WEB_SEARCH_CACHE_TTL_S", DEFAULT_TTL_S))
        self.bucket = bucket if bucket is not None else TokenBucket(per_minute=_float_env("WEB_SEARCH_RATE_PER_MIN", 20))
        if budget is None:
            raw_max = os.environ.get("WEB_SEARCH_MAX_QUERIES", "").strip()
            log_dir = Path(os.environ.get("LOG_DIR") or "logs")
            budget = QueryBudget(log_dir / "web_search_usage.json", int(raw_max) if raw_max else 1500)
        self.budget = budget
        self._transport = transport
        self._timeout_s = timeout_s or _float_env("WEB_SEARCH_TIMEOUT_S", 10.0)
        self._now = now
        if not self._api_key:
            logger.warning("SEARCH_API_KEY is not set: web.search calls will return an error")

    def effective_domains(self, requested: list[str] | None) -> list[str]:
        if not requested:
            return list(self.allowed_domains)
        cleaned = [d.strip().lower().removeprefix("www.") for d in requested if d.strip()]
        return sorted({d for d in cleaned if domain_allowed(d, self.allowed_domains)})

    def _query_text(self, query: str, requested: list[str] | None, domains: list[str]) -> str:
        # Only when the caller named domains: a site: clause steers Google to them, so the one query
        # we pay for is not spent on pages the filter would drop.
        if requested and domains:
            return f"{query} ({' OR '.join('site:' + d for d in domains)})"
        return query

    def __call__(self, request: dict) -> dict:
        started = time.perf_counter()
        query = " ".join(request["query"].split())
        max_results = request.get("max_results", 5)
        requested = request.get("domains")
        domains = self.effective_domains(requested)

        def response(results: list[dict], cached: bool) -> dict:
            return {
                "request_id": f"req-web-{uuid.uuid4().hex[:12]}",
                "provider": self.provider,
                "cached": cached,
                "results": results[:max_results],
                "latency_ms": int((time.perf_counter() - started) * 1000),
            }

        if requested and not domains:
            logger.info("web.search: none of the requested domains is allow-listed; no upstream call")
            return response([], cached=False)

        key = (self.endpoint, query.lower(), tuple(domains))
        hit = self.cache.get(key)
        if hit is not None:
            return response(copy.deepcopy(hit), cached=True)  # a copy: callers never share cached dicts

        if not self._api_key:
            raise WebSearchConfigError("SEARCH_API_KEY is not set; live search is unavailable")
        self.budget.check()
        self.bucket.acquire()

        body = {"q": self._query_text(query, requested, domains), "num": UPSTREAM_RESULTS, "gl": "us", "hl": "en"}
        try:
            payload = self._transport(self.endpoint, body, self._api_key, self._timeout_s)
        finally:
            used = self.budget.record()  # a failed upstream call counts too: the budget errs on the safe side
        retrieved_at = self._now()
        normalized = normalize_serper(payload, retrieved_at)
        kept = [r for r in normalized if domain_allowed(r["source_domain"], domains)]
        logger.info(
            "web.search upstream: %d hits, %d allow-listed, queries used %d", len(normalized), len(kept), used
        )
        self.cache.set(key, copy.deepcopy(kept))
        return response(kept, cached=False)
