"""B2: web.search with cache, rate limit, query budget, logging, and the domain allow-list.

The Serper call is replaced by a fake transport and time by a fake clock: no key, network, or sleep.
The fake payload has the shape of Serper's JSON (organic hits with title, link, snippet, and optional
price/attributes), invented for the test.
"""
import json

import jsonschema
import pytest

from voice_aisle_agent.mcp_server.cache import TTLCache
from voice_aisle_agent.mcp_server.contracts import tool_schema
from voice_aisle_agent.mcp_server.ratelimit import QueryBudget, RateLimitExceeded, TokenBucket
from voice_aisle_agent.mcp_server.server import Backend, execute_tool, fixture_backends
from voice_aisle_agent.mcp_server.tools import web_search as ws

RESPONSE_SCHEMA = tool_schema("web.search", "response")

PAYLOAD = {
    "searchParameters": {"q": "invented", "type": "search"},
    "organic": [
        {"title": "Brightwood Volcano Kit - Walmart.com", "link": "https://www.walmart.com/ip/123",
         "snippet": "Brightwood Volcano Science Kit. In stock. $21.97 at Walmart.", "position": 1},
        {"title": "Volcano Kit review blog", "link": "https://someblog.example.net/volcano",
         "snippet": "I paid $5 for this kit", "position": 2},
        {"title": "Brightwood Volcano Kit : Target", "link": "https://www.target.com/p/-/A-999",
         "snippet": "Out of stock at your store.", "attributes": {"Price": "$23.49"}, "position": 3},
        {"title": "Amazon.com: Brightwood Volcano Science Kit", "link": "https://www.amazon.com/dp/B000TEST",
         "snippet": "Hands-on kit for ages 8+.", "price": 22.49, "position": 4},
        {"title": "No link item", "snippet": "dropped"},
    ],
}


class FakeClock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


class FakeTransport:
    def __init__(self, payload=PAYLOAD):
        self.payload = payload
        self.calls = []

    def __call__(self, endpoint, body, api_key, timeout_s):
        self.calls.append({"endpoint": endpoint, "body": body, "key": api_key})
        return self.payload


@pytest.fixture
def clock():
    return FakeClock()


@pytest.fixture
def make_ws(tmp_path, clock):
    def factory(transport=None, per_minute=60, burst=None, max_queries=None, api_key="test-key"):
        transport = transport or FakeTransport()
        search = ws.WebSearch(
            api_key=api_key,
            cache=TTLCache(ttl_s=180, clock=clock),
            bucket=TokenBucket(per_minute=per_minute, burst=burst, clock=clock),
            budget=QueryBudget(tmp_path / "usage.json", max_queries),
            transport=transport,
            now=lambda: "2026-11-20T20:00:00Z",
        )
        return search, transport

    return factory


def test_results_are_normalized_and_schema_valid(make_ws):
    search, transport = make_ws()
    response = search({"query": "Brightwood volcano kit price"})
    jsonschema.validate(response, RESPONSE_SCHEMA)
    assert response["provider"] == "serper" and response["cached"] is False
    by_domain = {r["source_domain"]: r for r in response["results"]}
    assert by_domain["walmart.com"]["price"] == 21.97
    assert by_domain["walmart.com"]["availability"] == "in_stock"
    assert by_domain["target.com"]["price"] == 23.49
    assert by_domain["target.com"]["availability"] == "out_of_stock"
    assert by_domain["amazon.com"]["price"] == 22.49
    assert by_domain["amazon.com"]["availability"] == "unknown"
    assert all(r["retrieved_at"] == "2026-11-20T20:00:00Z" for r in response["results"])
    assert transport.calls[0]["body"] == {"q": "Brightwood volcano kit price", "num": 10, "gl": "us", "hl": "en"}


def test_only_allowlisted_domains_are_returned(make_ws):
    search, _ = make_ws()
    response = search({"query": "volcano kit"})
    domains = {r["source_domain"] for r in response["results"]}
    assert domains == {"walmart.com", "target.com", "amazon.com"}
    assert "someblog.example.net" not in domains


def test_requested_domains_narrow_but_never_widen_the_allowlist(make_ws):
    search, transport = make_ws()
    response = search({"query": "volcano kit", "domains": ["walmart.com", "someblog.example.net"]})
    assert {r["source_domain"] for r in response["results"]} == {"walmart.com"}
    assert transport.calls[-1]["body"]["q"] == "volcano kit (site:walmart.com)"


def test_only_disallowed_domains_means_no_upstream_call(make_ws):
    search, transport = make_ws()
    response = search({"query": "volcano kit", "domains": ["someblog.example.net"]})
    assert response["results"] == [] and transport.calls == []


def test_repeat_call_within_ttl_is_served_from_cache(make_ws, clock):
    search, transport = make_ws()
    first = search({"query": "Volcano  Kit"})
    clock.t += 179
    second = search({"query": "volcano kit"})  # same query after whitespace and case normalization
    assert len(transport.calls) == 1
    assert second["cached"] is True and first["cached"] is False
    assert second["results"] == first["results"]  # retrieved_at kept: the data's age stays visible
    assert second["request_id"] != first["request_id"]


def test_cache_expires_after_ttl(make_ws, clock):
    search, transport = make_ws()
    search({"query": "volcano kit"})
    clock.t += 181
    assert search({"query": "volcano kit"})["cached"] is False
    assert len(transport.calls) == 2


def test_max_results_trims_without_a_new_query(make_ws):
    search, transport = make_ws()
    assert len(search({"query": "volcano kit", "max_results": 1})["results"]) == 1
    assert len(search({"query": "volcano kit", "max_results": 3})["results"]) == 3
    assert len(transport.calls) == 1


def test_rate_limit_is_enforced(make_ws, clock):
    search, transport = make_ws(per_minute=2, burst=2)
    search({"query": "a"})
    search({"query": "b"})
    with pytest.raises(RateLimitExceeded, match="retry in"):
        search({"query": "c"})
    assert len(transport.calls) == 2
    search({"query": "a"})  # cache hits are not rate limited
    clock.t += 30  # 2 per minute -> one token every 30 s
    search({"query": "c"})
    assert len(transport.calls) == 3


def test_query_budget_counts_and_stops(make_ws, tmp_path):
    search, transport = make_ws(max_queries=2)
    search({"query": "a"})
    search({"query": "b"})
    with pytest.raises(RateLimitExceeded, match="budget"):
        search({"query": "c"})
    usage = json.loads((tmp_path / "usage.json").read_text())
    assert usage["total"] == 2 and sum(usage["by_date"].values()) == 2


def test_missing_key_is_an_error_not_a_crash(make_ws):
    search, transport = make_ws(api_key="")
    with pytest.raises(ws.WebSearchConfigError, match="SEARCH_API_KEY"):
        search({"query": "volcano kit"})
    assert transport.calls == []


def test_every_call_is_logged_with_timestamp_and_source_urls(make_ws, tmp_path, monkeypatch):
    log_dir = tmp_path / "logs"
    monkeypatch.setenv("LOG_DIR", str(log_dir))
    search, _ = make_ws()
    backends = fixture_backends()
    backends["web.search"] = Backend(search.source, search)
    execute_tool(backends, "web.search", {"query": "volcano kit"})
    execute_tool(backends, "web.search", {"query": "volcano kit"})
    records = [json.loads(l) for l in (log_dir / "mcp_tool_calls.jsonl").read_text().splitlines()]
    assert [r["status"] for r in records] == ["ok", "ok"]
    assert [r["response"]["cached"] for r in records] == [False, True]
    for record in records:
        assert record["timestamp"].endswith("Z") and record["source"] == "serper"
        assert set(record["source_urls"]) == {
            "https://www.walmart.com/ip/123", "https://www.target.com/p/-/A-999", "https://www.amazon.com/dp/B000TEST"
        }


def test_key_never_appears_in_logs_or_responses(make_ws, tmp_path, monkeypatch):
    monkeypatch.setenv("LOG_DIR", str(tmp_path))
    search, _ = make_ws(api_key="sk-very-secret")
    backends = fixture_backends()
    backends["web.search"] = Backend(search.source, search)
    result = execute_tool(backends, "web.search", {"query": "volcano kit"})
    assert "sk-very-secret" not in json.dumps(result.structured_content)
    assert "sk-very-secret" not in (tmp_path / "mcp_tool_calls.jsonl").read_text()


def test_upstream_error_becomes_an_error_result(make_ws, tmp_path, monkeypatch):
    monkeypatch.setenv("LOG_DIR", str(tmp_path))

    def failing(endpoint, body, api_key, timeout_s):
        raise RuntimeError("Serper returned HTTP 403")

    search, _ = make_ws(transport=failing)
    backends = fixture_backends()
    backends["web.search"] = Backend(search.source, search)
    result = execute_tool(backends, "web.search", {"query": "volcano kit"})
    assert result.is_error and "HTTP 403" in result.content[0].text


@pytest.mark.parametrize("values, expected", [
    (("$12.99",), 12.99), (("12.99",), 12.99), ((None, "now $1,299.00 at"), 1299.0),
    ((None, "ages 8+, 500 pieces"), None), (("€12.99",), None), ((None, "12.99"), None), ((15,), 15.0),
])
def test_parse_price(values, expected):
    assert ws.parse_price(*values) == expected


def test_domain_matching():
    assert ws.domain_allowed("shop.lego.com", ("lego.com",))
    assert not ws.domain_allowed("notlego.com", ("lego.com",))
    assert ws.domain_of("https://WWW.Walmart.com/ip/1") == "walmart.com"


@pytest.mark.parametrize("snippet, expected", [
    ("Free shipping on orders over $35. LEGO Classic $29.99", None),  # two amounts: ambiguous
    # Real Target snippet from the 2026-11-27 live check: the only amount is a shipping threshold.
    ("Shop LEGO Classic Medium Creative Brick Box at Target. Choose from Same Day Delivery, Drive Up or "
     "Order Pickup. Free standard shipping with $35 orders.", None),
    ("Free delivery on $25 orders", None),
    ("Orders of $50 ship free", None),
    ("Spend $40 and get a gift", None),
    ("Delivery 2 days. LEGO Classic $29.99", 29.99),  # an order word far from the amount does not block it
    ("$29.99 or $34.99", None),  # two amounts and no blocking word: only the count rule catches these
    ("Now $29.99 and $39.99", None),
    ("Was $49.99, now $29.99", None),
    ("Free shipping over $35", None),
    ("Prices from $19.99", None),
    ("Save $5 today", None),
    ("Get $5 off this kit", None),
    ("Starting at $12.00", None),
    ("LEGO Classic Creative Box. $29.99 at Walmart.", 29.99),
    ("Only $1,299.00 today", 1299.0),
])
def test_snippet_price_only_when_unambiguous(snippet, expected):
    assert ws.parse_price(None, snippet) == expected


def test_price_field_still_wins_over_an_ambiguous_snippet():
    assert ws.parse_price("$24.99", "Was $49.99, now $29.99") == 24.99


@pytest.mark.parametrize("text, expected", [
    ("Not in stock", "out_of_stock"),
    ("Currently not in stock at this store", "out_of_stock"),
    ("No longer available", "out_of_stock"),
    ("Out of stock online", "out_of_stock"),
    ("Not available for delivery", "out_of_stock"),
    ("Add to cart", "unknown"),
    ("In stock and ready to ship", "in_stock"),
    ("Ships today", "in_stock"),
    ("Great kit for ages 8+", "unknown"),
])
def test_availability_checks_negations_first(text, expected):
    assert ws.parse_availability(text) == expected


def test_cached_results_are_copies_not_shared(make_ws):
    search, _ = make_ws()
    first = search({"query": "volcano kit"})
    first["results"][0]["price"] = 0.01  # a caller mutating its response
    second = search({"query": "volcano kit"})
    assert second["cached"] is True and second["results"][0]["price"] != 0.01
    second["results"][0]["title"] = "changed"
    assert search({"query": "volcano kit"})["results"][0]["title"] != "changed"


def test_failed_upstream_call_counts_in_the_budget(make_ws, tmp_path):
    def failing(endpoint, body, api_key, timeout_s):
        raise RuntimeError("Serper returned HTTP 500")

    search, _ = make_ws(transport=failing, max_queries=5)
    with pytest.raises(RuntimeError, match="HTTP 500"):
        search({"query": "volcano kit"})
    assert json.loads((tmp_path / "usage.json").read_text())["total"] == 1
