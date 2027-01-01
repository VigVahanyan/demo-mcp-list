"""MCP server exposing list.am search, listing details and saved searches."""

from __future__ import annotations

from typing import Annotated, Any, Literal

from mcp.server.mcpserver import MCPServer
from mcp.types import ToolAnnotations
from pydantic import Field

from .client import ListAmClient, ListAmError, ParamValue, ensure_listam_url
from .config import settings
from .models import ListingDetail, ListingSummary
from .saved import read_pages
from .storage import Storage

INSTRUCTIONS = """\
Tools for searching list.am, Armenia's largest classifieds site (real estate,
vehicles, electronics, jobs, services and more).

Tips:
- Use list_categories to find a category_id; category 0/None searches everything.
- Prices come in AMD, USD, EUR or RUB; `amount_amd_approx` allows comparing them.
- Price range: take it from the user's words and pass price_min and/or price_max with
  currency ("300-400 thousand dram" is price_min=300000, price_max=400000, currency="AMD").
  Add a category_id, so that list.am filters every page itself. If the user gave no price
  range, ask for one before a broad search.
- Location: pass region_id, one ID or a list. Yerevan's districts are in its description;
  list_locations has every town and province.
- Other filters (rooms, condition, mileage, transmission...): get_filters(category_id) lists
  them with their values; pass them in extra_params. A filter with multi=true takes a list,
  e.g. {"_a4": ["2", "3"]}. In real estate, {"cmtype": "0"} is ads by owners only.
- To watch for new ads, save_search once, then check_saved_search.
- Search results are compact by default (id/title/price/location/details/url). Pass
  full=True for the rest (images, seller badges, raw card text), or call get_listing /
  get_listings for full per-ad detail (description, seller, attributes, images).
- Call get_listing (or get_listings for a few at once) before recommending a specific ad.
- If a tool reports a browser check, don't retry on your own or look for a way around it. Ask
  the user to open the search in their browser and save the page, then call read_saved_pages.
"""

# Location IDs used by list.am's `n` URL parameter (observed on the site; may change).
YEREVAN_DISTRICTS = {
    "Ajapnyak": 2, "Arabkir": 3, "Avan": 4, "Davtashen": 5, "Erebuni": 6,
    "Kanaker-Zeytun": 7, "Kentron": 8, "Malatia-Sebastia": 9, "Nor Nork": 10,
    "Nork-Marash": 11, "Nubarashen": 12, "Shengavit": 13,
}

# list.am's `crc` values: the currencies its own price filter accepts.
SITE_CURRENCIES = {"AMD": "0", "USD": "1"}

SORTS = {"default": "0", "newest": "3", "cheapest": "1", "expensive": "2", "verified": "7", "relevance": "4"}
Sort = Literal["default", "newest", "cheapest", "expensive", "verified", "relevance"]

READ_ONLY = ToolAnnotations(read_only_hint=True, open_world_hint=True)

mcp = MCPServer(name="listam", instructions=INSTRUCTIONS)
_client: ListAmClient | None = None
_storage: Storage | None = None


def client() -> ListAmClient:
    global _client
    if _client is None:
        _client = ListAmClient(settings)
    return _client


def storage() -> Storage:
    global _storage
    if _storage is None:
        _storage = Storage(settings.data_dir)
    return _storage


def _price_params(price_min: float | None, price_max: float | None, currency: str) -> dict[str, str] | None:
    """The price range as list.am's own URL filter, or None if it doesn't support the currency."""
    if price_min is None and price_max is None:
        return {}
    if currency.upper() not in SITE_CURRENCIES:
        return None
    params = {"crc": SITE_CURRENCIES[currency.upper()]}
    if price_min is not None:
        params["price1"] = f"{price_min:.0f}"
    if price_max is not None:
        params["price2"] = f"{price_max:.0f}"
    return params


def _currency_error(currency: str) -> str | None:
    if currency.upper() in settings.rates:
        return None
    return f"Unknown currency '{currency}'. Use one of: {', '.join(settings.rates)}."


def _filter(
    listings: list[ListingSummary] | list[ListingDetail],
    price_min: float | None,
    price_max: float | None,
    currency: str,
    exclude_agencies: bool,
) -> list[Any]:
    rate = settings.rates[currency.upper()]
    lo = price_min * rate if price_min is not None else None
    hi = price_max * rate if price_max is not None else None
    out = []
    for item in listings:
        if exclude_agencies and item.is_agency:
            continue
        if lo is not None or hi is not None:
            amd = item.price.amount_amd_approx if item.price else None
            if amd is None or (lo is not None and amd < lo) or (hi is not None and amd > hi):
                continue
        out.append(item)
    return out


async def _run_search(
    url: str,
    max_pages: int,
    limit: int,
    price_min: float | None = None,
    price_max: float | None = None,
    currency: str = "AMD",
    exclude_agencies: bool = False,
    full: bool = False,
) -> dict[str, Any]:
    if error := _currency_error(currency):
        return {"error": error, "url": url}
    try:
        pages = await client().search_pages(url, max_pages)
    except ListAmError as exc:
        return {"error": str(exc), "url": url}
    seen: set[str] = set()
    listings = []
    for page in pages:
        for item in page.listings:
            if item.id not in seen:
                seen.add(item.id)
                listings.append(item)
    scanned = len(listings)
    listings = _filter(listings, price_min, price_max, currency, exclude_agencies)
    return {
        "url": url,
        "heading": pages[0].heading if pages else None,
        "total_ads_on_site": pages[0].total_ads if pages else None,
        "pages_fetched": len(pages),
        "scanned": scanned,
        "returned": min(len(listings), limit),
        "next_page_url": pages[-1].next_url if pages else None,
        "listings": [item.to_dict(compact=not full) for item in listings[:limit]],
    }


# ============================================================================ tools


@mcp.tool(annotations=READ_ONLY)
async def search_listings(
    query: Annotated[str | None, Field(description="Free-text search, e.g. 'iphone 15' or 'toyota camry'.")] = None,
    category_id: Annotated[int | None, Field(description="list.am category ID from list_categories. Omit to search all categories.")] = None,
    region_id: Annotated[int | list[int] | None, Field(description=f"list.am location ID or several. All of Yerevan: 1. Its districts: {YEREVAN_DISTRICTS}. Others: list_locations.")] = None,
    price_min: Annotated[float | None, Field(description="Minimum price in `currency`.")] = None,
    price_max: Annotated[float | None, Field(description="Maximum price in `currency`.")] = None,
    currency: Annotated[str, Field(description="Currency of price_min/price_max: AMD, USD, EUR or RUB.")] = "AMD",
    sort: Annotated[Sort, Field(description="Order of results. Promoted ads can still come first.")] = "default",
    exclude_agencies: Annotated[bool, Field(description="Drop ads marked as posted by an agency, on the fetched pages only.")] = False,
    page: Annotated[int, Field(ge=1, description="Result page to start from (only with category_id).")] = 1,
    max_pages: Annotated[int, Field(ge=1, le=5, description="How many result pages to fetch (each ~1.5s).")] = 1,
    limit: Annotated[int, Field(ge=1, le=200, description="Max listings to return.")] = 50,
    extra_params: Annotated[dict[str, ParamValue] | None, Field(description="Other filters as list.am URL params. See get_filters for a category's own.")] = None,
    full: Annotated[bool, Field(description="Return every field (images, seller badges, raw card text) instead of compact rows.")] = False,
) -> dict[str, Any]:
    """Search list.am listings in any category.

    With a category_id and a price in AMD or USD, list.am filters by price itself.
    Otherwise prices are compared locally, on the fetched pages only and with
    approximate exchange rates, so fetch more pages.
    """
    price_params = _price_params(price_min, price_max, currency) if category_id else None
    if sort != "default":
        extra_params = {"srt": SORTS[sort]} | (extra_params or {})
    if price_params:
        extra_params = price_params | (extra_params or {})
        price_min = price_max = None
    url = client().search_url(query, category_id, page, region_id, extra_params)
    return await _run_search(url, max_pages, limit, price_min, price_max, currency, exclude_agencies, full)


@mcp.tool(annotations=READ_ONLY)
async def search_by_url(
    url: Annotated[str, Field(description="A list.am search/category URL, e.g. copied from the browser with filters applied.")],
    max_pages: Annotated[int, Field(ge=1, le=5)] = 1,
    limit: Annotated[int, Field(ge=1, le=200)] = 50,
    full: Annotated[bool, Field(description="Return every field instead of compact rows.")] = False,
) -> dict[str, Any]:
    """Fetch results for an existing list.am search URL, keeping all its filters."""
    try:
        url = ensure_listam_url(url)
    except ListAmError as exc:
        return {"error": str(exc)}
    return await _run_search(url, max_pages, limit, full=full)


@mcp.tool(annotations=READ_ONLY)
async def get_listing(
    item: Annotated[str, Field(description="Listing ID (e.g. '24201365') or full list.am item URL.")],
) -> dict[str, Any]:
    """Get full details of one listing: price, attributes, description, seller, images, dates."""
    try:
        return (await client().get_listing(item)).to_dict()
    except ListAmError as exc:
        return {"error": str(exc), "item": item}


@mcp.tool(annotations=READ_ONLY)
async def get_listings(
    items: Annotated[list[str], Field(min_length=1, max_length=20, description="Listing IDs or URLs, e.g. from a search result.")],
) -> dict[str, Any]:
    """Get full details of several listings in one call (fetched one at a time, throttled).

    Use this to check a handful of candidates from a search instead of calling
    get_listing repeatedly.
    """
    out = []
    for item in items:
        try:
            out.append((await client().get_listing(item)).to_dict())
        except ListAmError as exc:
            out.append({"item": item, "error": str(exc)})
    return {"listings": out}


@mcp.tool(annotations=READ_ONLY)
async def list_categories(
    category_id: Annotated[int | None, Field(description="Parent category ID. Omit for the top-level categories.")] = None,
) -> dict[str, Any]:
    """List list.am categories (ID and name). Pass a category_id to see its subcategories."""
    try:
        cats = await client().categories(category_id)
    except ListAmError as exc:
        return {"error": str(exc)}
    return {"parent": category_id, "categories": [c.__dict__ for c in cats]}


@mcp.tool(annotations=READ_ONLY)
async def list_locations() -> dict[str, Any]:
    """List every location list.am can filter by, for region_id: Yerevan and the provinces
    (where name equals area) and their districts and towns."""
    try:
        locations = await client().locations()
    except ListAmError as exc:
        return {"error": str(exc)}
    return {"locations": [x.__dict__ for x in locations]}


@mcp.tool(annotations=READ_ONLY)
async def get_filters(
    category_id: Annotated[int, Field(description="Category ID from list_categories. Works best on a leaf category (e.g. 'Passenger Cars', not 'Vehicles').")],
) -> dict[str, Any]:
    """List a category's own filters (condition, rooms, mileage, transmission...) and their values.

    Each filter's `param` is a key to set in search_listings' extra_params (or in a
    URL for search_by_url/save_search). A "select" filter takes one of `options`'
    values. A "range" filter instead has a `param`/`to_param` pair for the from/to
    bounds (e.g. floor-from, floor-to) and no options. A `multi: true` filter also takes
    a list of values.
    """
    try:
        filters = await client().filters(category_id)
    except ListAmError as exc:
        return {"error": str(exc)}
    if not filters:
        return {
            "category_id": category_id,
            "filters": [],
            "hint": "No filters found. Try a leaf subcategory from list_categories, not a top-level one.",
        }
    return {"category_id": category_id, "filters": [f.to_dict() for f in filters]}


@mcp.tool(annotations=ToolAnnotations(read_only_hint=True, open_world_hint=False))
async def read_saved_pages(
    price_min: Annotated[float | None, Field(description="Minimum price in `currency`.")] = None,
    price_max: Annotated[float | None, Field(description="Maximum price in `currency`.")] = None,
    currency: Annotated[str, Field(description="Currency of price_min/price_max: AMD, USD, EUR or RUB.")] = "AMD",
    exclude_agencies: Annotated[bool, Field(description="Drop ads marked as posted by an agency.")] = False,
    newest_only: Annotated[bool, Field(description="Only ads that are on the last saved page and on no earlier one.")] = False,
    limit: Annotated[int, Field(ge=1, le=200, description="Max listings to return.")] = 50,
    full: Annotated[bool, Field(description="Return every field instead of compact rows.")] = False,
) -> dict[str, Any]:
    """Read list.am pages the user saved from their browser. Makes no requests to list.am.

    Search and category pages give `listings`, single ad pages give `ads` with full
    details. An ad saved more than once is returned once, as last saved; `first_saved`
    is when it first appeared.
    """
    if error := _currency_error(currency):
        return {"error": error}
    pages = read_pages(settings.pages_dir)
    if not pages:
        return {
            "error": f"No saved pages in {settings.pages_dir}.",
            "hint": "Open a list.am page in a browser and save it there (Ctrl+S or Cmd+S, 'Webpage, Complete').",
        }
    first_saved: dict[str, str] = {}
    listings: dict[str, ListingSummary] = {}
    ads: dict[str, ListingDetail] = {}
    for page in pages:  # oldest first, so a later copy of an ad replaces an earlier one
        for listing_id in page.ids:
            first_saved.setdefault(listing_id, page.saved_at)
        listings.update({item.id: item for item in page.listings})
        if page.ad:
            ads[page.ad.id] = page.ad
    earlier = set().union(*(page.ids for page in pages[:-1]))

    def select(items: list[Any]) -> list[Any]:
        found = _filter(items, price_min, price_max, currency, exclude_agencies)
        return [i for i in found if not newest_only or i.id not in earlier][:limit]

    return {
        "folder": str(settings.pages_dir),
        "pages": [
            {"file": p.file, "saved_at": p.saved_at, "heading": p.heading, "ads_found": len(p.ids)}
            | ({"problem": p.problem} if p.problem else {})
            for p in pages
        ],
        "listings": [
            item.to_dict(compact=not full) | {"first_saved": first_saved[item.id]}
            for item in select(list(listings.values()))
        ],
        "ads": [ad.to_dict() | {"first_saved": first_saved[ad.id]} for ad in select(list(ads.values()))],
    }


@mcp.tool()
async def save_search(
    name: Annotated[str, Field(description="Short unique name, e.g. 'arabkir-2room'.")],
    url: Annotated[str | None, Field(description="list.am search URL, e.g. `url` from a search_listings result. Alternatively pass the search itself below.")] = None,
    query: str | None = None,
    category_id: int | None = None,
    region_id: int | list[int] | None = None,
    price_min: Annotated[float | None, Field(description="Minimum price in `currency`. Needs a category_id.")] = None,
    price_max: Annotated[float | None, Field(description="Maximum price in `currency`. Needs a category_id.")] = None,
    currency: Annotated[str, Field(description="Currency of price_min/price_max: AMD or USD.")] = "AMD",
    extra_params: Annotated[dict[str, ParamValue] | None, Field(description="Other filters, as in search_listings.")] = None,
) -> dict[str, Any]:
    """Save a search so check_saved_search can report only new listings later.

    Unless a url is given, the newest ads come first, so a check finds them on its first pages.
    """
    price_params = _price_params(price_min, price_max, currency)
    if not url and (price_params is None or (price_params and not category_id)):
        return {"error": "A saved price range needs a category_id and a price in AMD or USD."}
    try:
        params = (price_params or {}) | {"srt": SORTS["newest"]} | (extra_params or {})
        url = ensure_listam_url(url) if url else client().search_url(query, category_id, 1, region_id, params)
    except ListAmError as exc:
        return {"error": str(exc)}
    storage().save_search(name, url)
    return {"saved": name, "url": url, "hint": "Run check_saved_search once now to set the baseline."}


@mcp.tool(annotations=ToolAnnotations(open_world_hint=True))
async def check_saved_search(
    name: str,
    max_pages: Annotated[int, Field(ge=1, le=5)] = 2,
) -> dict[str, Any]:
    """Return listings that appeared since the last check of a saved search.

    The first check records a baseline and returns everything currently listed.
    """
    row = storage().get_search(name)
    if row is None:
        return {"error": f"No saved search named '{name}'.", "saved": storage().list_searches()}
    first_run = row["last_checked"] is None
    result = await _run_search(row["url"], max_pages, limit=200)
    if "error" in result:
        return result
    ids = [item["id"] for item in result["listings"]]
    new_ids = storage().mark_seen(name, ids)
    new = [item for item in result["listings"] if item["id"] in new_ids]
    return {
        "name": name,
        "url": row["url"],
        "first_run": first_run,
        "scanned": len(ids),
        "new_count": len(new),
        "new_listings": new,
    }


@mcp.tool(annotations=ToolAnnotations(read_only_hint=True))
async def list_saved_searches() -> list[dict]:
    """List saved searches with their last check time."""
    return storage().list_searches()


@mcp.tool(annotations=ToolAnnotations(destructive_hint=True))
async def delete_saved_search(name: str) -> dict[str, Any]:
    """Delete a saved search and its seen-listing history."""
    return {"deleted": storage().delete_search(name), "name": name}


# ============================================================================ entry point


def main() -> None:
    import argparse
    import asyncio
    import json

    parser = argparse.ArgumentParser(prog="listam-mcp", description="list.am MCP server")
    parser.add_argument("--transport", choices=["stdio", "streamable-http"], default="stdio")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8000)
    sub = parser.add_subparsers(dest="cmd")
    s = sub.add_parser("search", help="Debug: run a search and print JSON")
    s.add_argument("query", nargs="?")
    s.add_argument("--category", type=int)
    s.add_argument("--url")
    g = sub.add_parser("get", help="Debug: fetch one listing")
    g.add_argument("item")
    c = sub.add_parser("categories", help="Debug: list categories")
    c.add_argument("category_id", nargs="?", type=int)
    sub.add_parser("pages", help="Debug: read the saved pages and print JSON")
    args = parser.parse_args()

    if args.cmd:
        async def run() -> Any:
            if args.cmd == "search":
                if args.url:
                    return await search_by_url(args.url, limit=10)
                return await search_listings(query=args.query, category_id=args.category, limit=10)
            if args.cmd == "get":
                return await get_listing(args.item)
            if args.cmd == "pages":
                return await read_saved_pages()
            return await list_categories(args.category_id)

        async def run_and_close() -> Any:
            try:
                return await run()
            finally:
                await client().aclose()

        print(json.dumps(asyncio.run(run_and_close()), ensure_ascii=False, indent=2))
        return

    if args.transport == "stdio":
        mcp.run()
    else:
        mcp.run(transport="streamable-http", host=args.host, port=args.port)


if __name__ == "__main__":
    main()
