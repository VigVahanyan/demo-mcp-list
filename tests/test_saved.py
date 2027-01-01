import os
import shutil
from dataclasses import replace
from pathlib import Path

import pytest

from listam_mcp import server

FIXTURES = Path(__file__).parent / "fixtures"


@pytest.fixture
def pages(tmp_path, monkeypatch):
    """An empty pages folder, and a function that saves a page into it at a given time."""
    monkeypatch.setattr(server, "settings", replace(server.settings, pages_dir=tmp_path))
    # Any attempt to use the network would fail on this.
    monkeypatch.setattr(server, "client", lambda: pytest.fail("read_saved_pages made a request"))

    def save(name, html, at):
        path = tmp_path / name
        path.write_text(html, encoding="utf-8")
        os.utime(path, (at, at))

    return save


def card(ad_id, price="$400", extra=""):
    amount = f'<span class="x__amount">{price}</span>'
    return f'<a href="https://www.list.am/en/item/{ad_id}"><div class="l">Ad {ad_id}</div>{amount}{extra}</a>'


async def test_reads_search_and_ad_pages(pages, tmp_path):
    for name in ("search.html", "item.html"):
        shutil.copy(FIXTURES / name, tmp_path / name)
    result = await server.read_saved_pages()
    assert [x["id"] for x in result["listings"]] == ["995104779", "24201365", "24000613", "24500001"]
    assert [x["id"] for x in result["ads"]] == ["24201365"]
    assert result["ads"][0]["price"]["amount"] == 3700


async def test_page_saved_by_chrome(pages):
    source = "<!-- saved from url=(0040)https://www.list.am/en/{} -->"
    pages("list.html", source.format("category/60") + card(1, extra='<img src="./list_files/1.jpg">'), 100)
    pages("ad.html", source.format("item/7") + "<h1>Flat</h1><div>$500</div>", 200)
    result = await server.read_saved_pages(full=True)
    assert [(x["id"], x["image"]) for x in result["listings"]] == [("1", None)]
    assert [(x["id"], x["url"]) for x in result["ads"]] == [("7", "https://www.list.am/en/item/7")]


async def test_ad_page_without_a_saved_address(pages):
    pages("ad.html", "<h1>Flat</h1><div>$500</div><p>Ad id <b>7</b></p>" + card(8), 100)
    result = await server.read_saved_pages()
    assert [x["id"] for x in result["ads"]] == ["7"] and result["listings"] == []


async def test_same_ad_saved_twice(pages):
    pages("monday.html", card(1, "$500") + card(2), 100)
    pages("tuesday.html", card(1, "$450") + card(3), 90_000)
    result = await server.read_saved_pages()
    rows = {x["id"]: x for x in result["listings"]}
    assert rows["1"]["price"]["amount"] == 450
    assert rows["1"]["first_saved"] == rows["2"]["first_saved"] < rows["3"]["first_saved"]

    newest = await server.read_saved_pages(newest_only=True)
    assert [x["id"] for x in newest["listings"]] == ["3"]


async def test_filters(pages):
    pages("list.html", card(1, "$300") + card(2, "$900") + card(3, "$300", "<i>Agency</i>"), 100)
    result = await server.read_saved_pages(price_max=500, currency="USD", exclude_agencies=True)
    assert [x["id"] for x in result["listings"]] == ["1"]
    assert "Unknown currency" in (await server.read_saved_pages(currency="GBP"))["error"]


async def test_explains_what_went_wrong(pages):
    assert "No saved pages" in (await server.read_saved_pages())["error"]
    pages("check.html", "<title>Just a moment...</title>", 100)
    assert "browser check" in (await server.read_saved_pages())["pages"][0]["problem"]
