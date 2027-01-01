from dataclasses import replace

import httpx
import pytest

from listam_mcp import server
from listam_mcp.client import ListAmClient, ListAmError
from listam_mcp.config import Settings
from listam_mcp.storage import Storage

URL = "https://www.list.am/en/category/60"


def make_client(handler):
    """A client answered by `handler`, plus the list of hosts it actually contacted."""
    hosts = []

    def record(request):
        hosts.append(request.url.host)
        return handler(request)

    return ListAmClient(replace(Settings(), min_interval=0), httpx.MockTransport(record)), hosts


async def test_browser_check_is_not_retried():
    client, hosts = make_client(lambda r: httpx.Response(403, headers={"cf-mitigated": "challenge"}))
    with pytest.raises(ListAmError, match="browser check"):
        await client.get_html(URL)
    assert len(hosts) == 1


async def test_plain_403_is_still_retried():
    answers = iter([403, 200])
    client, hosts = make_client(lambda r: httpx.Response(next(answers), text="ok"))
    assert await client.get_html(URL) == "ok"
    assert len(hosts) == 2


async def test_redirect_cannot_leave_listam():
    client, hosts = make_client(lambda r: httpx.Response(302, headers={"location": "https://evil.com/"}))
    with pytest.raises(ListAmError, match="Only list.am URLs"):
        await client.get_html(URL)
    assert hosts == ["www.list.am"]


async def test_redirect_within_listam_is_followed():
    def handler(request):
        if request.url.host == "list.am":
            return httpx.Response(302, headers={"location": URL})
        return httpx.Response(200, text="ok")

    client, hosts = make_client(handler)
    assert await client.get_html("https://list.am/en/category/60") == "ok"
    assert hosts == ["list.am", "www.list.am"]


async def test_price_is_filtered_by_the_site(monkeypatch):
    urls = []
    client, _ = make_client(lambda r: urls.append(str(r.url)) or httpx.Response(200, text=""))
    monkeypatch.setattr(server, "_client", client)
    await server.search_listings(category_id=56, price_max=350000, extra_params={"_a4": [2, 3]}, region_id=[8, 3], sort="newest")
    await server.search_listings(category_id=56, price_min=500, currency="usd")
    await server.search_listings(category_id=56, price_max=500, currency="EUR")  # the site has no EUR
    assert urls == [
        "https://www.list.am/en/category/56?n=8,3&crc=0&price2=350000&srt=3&_a4=2,3",
        "https://www.list.am/en/category/56?crc=1&price1=500",
        "https://www.list.am/en/category/56",
    ]


async def test_saved_search_keeps_the_price_range(monkeypatch, tmp_path):
    monkeypatch.setattr(server, "_storage", Storage(tmp_path))
    saved = await server.save_search(
        "a", category_id=56, region_id=8, price_min=250000, price_max=350000, extra_params={"_a4": "2"}
    )
    assert saved["url"] == (
        "https://www.list.am/en/category/56?n=8&crc=0&price1=250000&price2=350000&srt=3&_a4=2"
    )
    assert "error" in await server.save_search("b", query="bike", price_max=500)
    assert "error" in await server.save_search("c", category_id=56, price_max=500, currency="EUR")
    assert [x["name"] for x in server.storage().list_searches()] == ["a"]


async def test_unknown_currency_is_an_error(monkeypatch):
    client, hosts = make_client(lambda r: httpx.Response(200, text=""))
    monkeypatch.setattr(server, "_client", client)
    result = await server.search_listings(query="bike", price_max=500, currency="GBP")
    assert "Unknown currency 'GBP'" in result["error"]
    assert hosts == []
