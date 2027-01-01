"""Reads list.am pages the user saved from a browser. Makes no requests."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

from .models import ListingDetail, ListingSummary
from .parsing import parse_listing_page, parse_search_page

# Chrome writes the original address at the top of a page saved as "Webpage, Complete".
SAVED_FROM_RE = re.compile(r"<!-- saved from url=\(\d+\)(\S+) -->")
ITEM_URL_RE = re.compile(r"/item/\d+")
# Other browsers don't, but an ad page shows its ID in the footer (English, Armenian).
AD_ID_RE = re.compile(r"(?:Ad id|Հայտարարության համարը)(?:\s|<[^>]*>)*(\d+)")
BROWSER_CHECK_RE = re.compile(r"<title>\s*Just a moment", re.IGNORECASE)


@dataclass
class SavedPage:
    file: str
    saved_at: str
    heading: str | None = None
    listings: list[ListingSummary] = field(default_factory=list)  # a search or category page
    ad: ListingDetail | None = None  # a single ad page
    problem: str | None = None

    @property
    def ids(self) -> set[str]:
        return {self.ad.id} if self.ad else {item.id for item in self.listings}


def _item_url(html: str) -> str | None:
    """The ad's URL if this is an ad page, None if it is a search or category page."""
    if saved_from := SAVED_FROM_RE.search(html[:2000]):
        return saved_from.group(1) if ITEM_URL_RE.search(saved_from.group(1)) else None
    ad_id = AD_ID_RE.search(html)
    return f"https://www.list.am/item/{ad_id.group(1)}" if ad_id else None


def read_page(path: Path) -> SavedPage:
    saved_at = datetime.fromtimestamp(path.stat().st_mtime, timezone.utc).isoformat(timespec="seconds")
    page = SavedPage(file=path.name, saved_at=saved_at)
    html = path.read_text(encoding="utf-8", errors="replace")
    if BROWSER_CHECK_RE.search(html):
        page.problem = "This is the browser check, not the page. Wait for the page to load, then save it."
    elif url := _item_url(html):
        page.ad = parse_listing_page(html, url)
        page.heading = page.ad.title
    else:
        search = parse_search_page(html)
        page.heading, page.listings = search.heading, search.listings
        for item in page.listings:
            if item.image and "_files/" in item.image:  # a local copy, not a list.am address
                item.image = None
        if not page.listings:
            page.problem = "No ads found on this page."
    return page


def read_pages(folder: Path) -> list[SavedPage]:
    """Every saved page in the folder, oldest first."""
    files = [p for p in folder.glob("*") if p.suffix.lower() in (".html", ".htm") and p.is_file()]
    return [read_page(p) for p in sorted(files, key=lambda p: (p.stat().st_mtime, p.name))]
