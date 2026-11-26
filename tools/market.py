"""
Look up what a block actually is, from the Anagram marketplace.

The device tells you a block's name and parameters but never says what it
emulates or what it is for. The marketplace (marketplace.anagram.shop) does,
and its product list is keyed by the plugin URI.

Descriptions belong to their vendors, so this fetches on demand and caches
locally rather than shipping anything. Factory blocks are not sold, so they do
not appear here.
"""

from __future__ import annotations

import json
import time
import urllib.error
import urllib.request
from pathlib import Path

CATALOG = "https://api-v2.darkglass.com/marketplace/products/list"
CACHE = Path(__file__).resolve().parent.parent / "reference" / ".market-cache.json"
MAX_AGE = 7 * 24 * 3600
# Say who is asking: this is an unofficial tool reading a public, undocumented endpoint.
USER_AGENT = "anagram-tone-maker (+https://github.com/basster6/anagram-tone-maker)"


class MarketError(RuntimeError):
    pass


def _fetch_all(page_size: int = 20, pages: int = 50) -> dict:
    """Walk the plugin list and index every product by its plugin URI."""
    by_uri: dict[str, dict] = {}
    for page in range(1, pages + 1):
        url = f"{CATALOG}?kind=plugin&page={page}&pageSize={page_size}&withAdvertisement=true"
        try:
            request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
            with urllib.request.urlopen(request, timeout=25) as response:
                body = json.load(response)
            items = body["licenses"]
        except (urllib.error.URLError, KeyError, json.JSONDecodeError) as exc:
            raise MarketError(f"Could not read the marketplace: {exc}") from exc
        for item in items:
            uri = (item.get("uri") or "").strip()
            if not uri:
                continue
            ad = item.get("advertisement") or {}
            by_uri[uri] = {
                "title": ad.get("title") or item.get("name"),
                "vendor": ad.get("vendor") or item.get("author"),
                "productType": ad.get("productType") or item.get("category"),
                "tags": ad.get("tags") or [t for t in (item.get("tags") or "").split(",") if t],
                "description": ad.get("description") or item.get("description"),
                "instrument": item.get("product_type"),
                "price": item.get("price"),
                "page": f"https://marketplace.anagram.shop/learn-more/{item['id']}",
            }
        if page >= body.get("totalPages", 1):
            break
        time.sleep(0.2)
    return by_uri


def catalogue(refresh: bool = False) -> dict:
    """The marketplace index, from a cache no older than a week."""
    if not refresh and CACHE.exists() and time.time() - CACHE.stat().st_mtime < MAX_AGE:
        try:
            return json.loads(CACHE.read_text())
        except json.JSONDecodeError:
            pass
    index = _fetch_all()
    CACHE.parent.mkdir(parents=True, exist_ok=True)
    CACHE.write_text(json.dumps(index))
    return index


def describe(uri: str, refresh: bool = False) -> dict | None:
    """What this block is, or None for a factory block the shop does not sell."""
    index = catalogue(refresh)
    return index.get(uri) or index.get(uri.split("#")[0])
