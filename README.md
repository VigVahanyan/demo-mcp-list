# listam-mcp

An [MCP](https://modelcontextprotocol.io) server for **[list.am](https://www.list.am)**, Armenia's largest classifieds site. It lets Claude (or any MCP client) search listings in every category, read full ad details and track saved searches for new ads.

> Unofficial project, not affiliated with list.am. list.am has no public API, so this server reads the public website. Use it for personal, low-volume purposes and respect list.am's [Terms of Service](https://www.list.am/help/14).

## What you can ask

- "Find 2-room apartments for rent in Arabkir under $700 a month, owners only, and compare the best five."
- "Search for a used iPhone 15 under 350,000 AMD and tell me which ads look like the best deal."
- "Save this search as `kentron-rent` and tell me tomorrow what's new."
- "Open ad 24201365 and summarize the pros and cons."

## Tools

| Tool | Description |
|---|---|
| `search_listings` | Search any category by text, category, one or several locations, price range (AMD/USD/EUR/RUB) and the category's own filters, in any order list.am offers (newest, cheapest...). Can leave out agencies. Returns compact rows by default; pass `full=True` for every field. |
| `search_by_url` | Run a search URL copied from the browser, keeping every filter list.am supports. |
| `list_locations` | Every location list.am can filter by: Yerevan, its districts, the provinces and their towns. |
| `get_filters` | A category's own filters (condition, rooms, mileage, transmission...) and their values, for `search_listings`' `extra_params`. |
| `get_listing` | Full details of an ad: price, attributes, description, seller, images, posted/renewed dates. |
| `get_listings` | Full details of several ads in one call (fetched one at a time, throttled) — for checking a handful of candidates at once. |
| `list_categories` | Discover category IDs (top level, or the subcategories of a category). |
| `save_search` / `check_saved_search` | Save a search and later get only the listings that are new since the last check. |
| `read_saved_pages` | Read list.am pages you saved from your browser. Makes no requests to list.am, so it works when the site asks for a browser check. |
| `list_saved_searches` / `delete_saved_search` | Manage saved searches (stored in SQLite). |

**Tip:** `get_filters(category_id)` returns each category's own filters (rooms, floor, mileage, renovation...) and the `param`/value to pass in `extra_params`. A filter with `multi: true` takes a list: `{"_a4": ["2", "3"]}` is 2 or 3 rooms.

## Installation

Requires Python 3.10+. The easiest way is [uv](https://docs.astral.sh/uv/), which runs the server straight from GitHub:

```bash
uvx --from git+https://github.com/<your-username>/listam-mcp listam-mcp --help
```

Or install it locally:

```bash
git clone https://github.com/<your-username>/listam-mcp
cd listam-mcp
pip install -e .
```

### Claude Desktop

Add this to `claude_desktop_config.json` (Settings → Developer → Edit Config) and restart Claude:

```json
{
  "mcpServers": {
    "listam": {
      "command": "uvx",
      "args": ["--from", "git+https://github.com/<your-username>/listam-mcp", "listam-mcp"]
    }
  }
}
```

### Claude Code

```bash
claude mcp add listam -- uvx --from git+https://github.com/<your-username>/listam-mcp listam-mcp
```

### Remote (HTTP) mode

```bash
listam-mcp --transport streamable-http --host 127.0.0.1 --port 8000
# MCP endpoint: http://127.0.0.1:8000/mcp
```

## Example

Ask Claude: "Find 2-room apartments for rent in Kentron, 250,000 to 350,000 AMD." It calls `search_listings` with:

```json
{"category_id": 56, "region_id": 8, "price_min": 250000, "price_max": 350000, "currency": "AMD", "sort": "newest", "extra_params": {"_a4": "2"}}
```

With a category and a price in AMD or USD, list.am applies the range itself, to every page of results. `save_search` takes the same price range, so `check_saved_search` reports only new ads within the budget.

### When list.am asks for a browser check

list.am can answer with a browser check (HTTP 403) instead of the page. The check is for a person, so the server doesn't try to pass it. It gives Claude the address of the search, and you open it yourself:

1. Open the address in your browser. The filters and the price range are already in it.
2. Press Ctrl+S (Cmd+S on a Mac), choose "Webpage, Complete" and save the page to `~/list.am`.
3. Ask Claude to read the saved page. `read_saved_pages` makes no requests to list.am.

Save the same search again later and ask what's new: `newest_only` leaves only the ads that weren't on the earlier pages.

You can try this on the sample pages in this repository:

```bash
git clone https://github.com/VigVahanyan/demo-mcp-list
cd demo-mcp-list
python3 -m venv .venv
.venv/bin/pip install -e .
LISTAM_PAGES_DIR=tests/fixtures .venv/bin/listam-mcp pages
```

It prints every ad it found, for example:

```json
{
  "id": "995104779",
  "url": "https://www.list.am/en/item/995104779",
  "title": "2 room apartment on Nar-Dos Street in the center, 45 sq.m., 10/12 floor",
  "price": {"amount": 1400.0, "currency": "USD", "period": "month", "raw": "$ 1,400", "amount_amd_approx": 508900},
  "location": "Kentron",
  "details": "2 rm., 45 sq.m., 10/12 floor"
}
```

## Configuration

All settings are optional environment variables:

| Variable | Default | Meaning |
|---|---|---|
| `LISTAM_LANG` | `en` | Site language: `en`, `hy` or `ru`. Some fields (dates, description) are parsed best in `en`. |
| `LISTAM_MIN_INTERVAL` | `2.5` | Minimum seconds between requests to list.am. |
| `LISTAM_CACHE_TTL` | `300` | Seconds to cache fetched pages. |
| `LISTAM_TIMEOUT` | `20` | HTTP timeout in seconds. |
| `LISTAM_MAX_RETRIES` | `2` | Retries (with growing backoff) after a 403/429 before giving up. A Cloudflare browser check is reported at once, without retrying. |
| `LISTAM_RATES` | `USD=363.5,EUR=425,RUB=4.3` | Approximate AMD per currency unit, used for cross-currency price filters. |
| `LISTAM_PAGES_DIR` | `~/list.am` | Folder with the pages you saved, for `read_saved_pages`. |
| `LISTAM_DATA_DIR` | `~/.listam-mcp` | Where the saved-search database lives. |
| `LISTAM_USER_AGENT` | browser-like UA | User-Agent header. |

## Development

```bash
pip install -e ".[dev]"
pytest
ruff check .

# Debug commands hit the live site and print JSON — handy when list.am changes its HTML:
listam-mcp search "iphone 15"
listam-mcp search --category 56
listam-mcp get 24201365
listam-mcp categories
```

You can also explore the tools interactively with the MCP Inspector:

```bash
npx @modelcontextprotocol/inspector listam-mcp
```

### How it works

```
src/listam_mcp/
├── server.py    # MCP tools + CLI entry point
├── client.py    # async HTTP client: rate limiting, caching, list.am-only URL guard
├── parsing.py   # HTML → data models (the only place that knows the page layout)
├── saved.py     # reads pages saved from a browser, no requests
├── storage.py   # SQLite for saved searches and seen listing IDs
├── models.py    # dataclasses returned by tools
└── config.py    # environment-based settings
```

The parser relies on stable signals (`/item/<id>` and `/category/<id>` links, `<h1>`, `og:` meta tags and visible text) rather than CSS class names. Each listing also carries its raw card text and attribute lines, so the model can still read the data if a heuristic misses a field. When list.am changes its layout, update `parsing.py`, refresh the fixtures in `tests/fixtures/` and run the tests.

### Responsible use

- list.am's [Terms of Service](https://www.list.am/en/help/14) (5.7) don't allow collecting ads with automated tools without their written permission. For anything beyond your own searches, ask them first.
- Requests are serialized and throttled, and results are cached.
- Only `list.am` URLs can be fetched, so the tools can't be used to reach other hosts.
- Don't use it for bulk data collection, reselling data or contacting sellers at scale.

## License

[MIT](LICENSE)
