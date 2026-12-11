'''
cache.py uses the functions from extract.py to scrape a site and store the links in a cache file. It also provides
functions for managing the cache
'''

import json
import os
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit
from datetime import date


def find_data_dir() -> str:     # put data in data folder 
    """Start in this file's folder and look upward for an existing 'data' folder."""
    folder = os.path.dirname(os.path.abspath(__file__))
    while not os.path.isdir(os.path.join(folder, "data")):
        parent = os.path.dirname(folder)
        if parent == folder:  # reached the top of the drive without finding one
            raise FileNotFoundError("No 'data' folder found in or above the folder holding extract.py")
        folder = parent
    return os.path.join(folder, "data")

CACHE_FILE = os.path.join(find_data_dir(), "links_cache.json") # changed from CACHE_FILE = "links_cache.json" bc my cache file wasn't actually
# being created in the variables tab

# --------- cache-ing ----------------------------------------------------------------------

def normalize(url: str) -> str:
    """Dedupe key: same page => same key, however the link was written.

    Ignores http/https, "www.", trailing slashes, ad-tracking parameters and
    query order. Keeps the #fragment, because Theory's units differ only by it.
    """
    p = urlsplit(url.strip())
    host = (p.hostname or "").lower().removeprefix("www.")
    netloc = host if p.port in (None, 80, 443) else f"{host}:{p.port}"
    path = p.path.rstrip("/") or "/"
    query = urlencode(sorted(parse_qsl(p.query, keep_blank_values=True)))
    return urlunsplit(("https", netloc, path, query, p.fragment))


def load_cache() -> dict:
    if not os.path.exists(CACHE_FILE):
        return {}
    with open(CACHE_FILE) as f:
        return json.load(f)


def save_cache(cache: dict) -> None:
    tmp = CACHE_FILE + ".tmp"  # write-then-rename so a crash can't corrupt it
    with open(tmp, "w") as f:
        json.dump(cache, f, indent=2, sort_keys=True)
    os.replace(tmp, CACHE_FILE)


def update_cache(cache: dict, site: str, links: list[str]) -> tuple[int, int]:
    """Merge one site's fresh scrape into the cache.

    New links are added, links seen again get a new last_seen, and links that
    were cached but are missing from this scrape are marked inactive (kept,
    not deleted, in case they come back). Returns (new_count, gone_count).
    """
    today = date.today().isoformat()
    entries = cache.setdefault(site, {})
    seen = set()
    new = 0
    for url in links:
        key = normalize(url)
        seen.add(key)
        if key in entries:
            entries[key].update(last_seen=today, active=True)
        else:
            entries[key] = {"url": url, "first_seen": today,
                            "last_seen": today, "active": True}
            new += 1
    gone = 0
    for key, entry in entries.items():
        if key not in seen and entry["active"]:
            entry["active"] = False
            gone += 1
    return new, gone


def cached_links(site: str | None = None, active_only: bool = True) -> list[str]:
    """Read links back out of the cache (for later stages to import and use)."""
    cache = load_cache()
    return [e["url"]
            for s in ([site] if site else list(cache))
            for e in cache.get(s, {}).values()
            if e["active"] or not active_only]