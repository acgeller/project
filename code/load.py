'''
load.py smoke tests all of the functions in extract.py, scraping each site and updating the cache file. 
It prints a summary of the results for each site, including how many new listings were found and how many are no longer listed
'''

import sys
from playwright.sync_api import sync_playwright
from extract import SCRAPERS
from cache import CACHE_FILE, load_cache, save_cache, update_cache

# --------- smoke testing --------------------------------------------------------------------
if __name__ == "__main__":
    print(f"cache file: {CACHE_FILE}")
    cache = load_cache()
    with sync_playwright() as pw:
        page = pw.chromium.launch().new_page()
        for name in sys.argv[1:] or SCRAPERS:  # site names typed after the filename
            try:
                links = SCRAPERS[name](page)
            except Exception as exc:  # a broken site (or a typo'd name) shouldn't stop the rest
                print(f"{name}: FAILED {exc!r} (cache unchanged)")
                continue
            if not links:  # empty = real or broken? Don't wipe  cache on a result we can't trust
                print(f"{name}: found nothing (cache unchanged)")
                continue
            new, gone = update_cache(cache, name, links)
            save_cache(cache)  # per site, so a later crash loses nothing
            summary = f"{new} NEW listing{'s' * (new != 1)}" if new else "no new listings found"
            print(f"{name}: {summary} ({gone} no longer listed, "
                  f"{sum(e['active'] for e in cache[name].values())} active)")