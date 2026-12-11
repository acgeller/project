'''
extract.py makes the crawler. It just defines functions that extracts links for available properties using playwright. It then dedupes the extractions as it goes.
Each developer/landlord requires its own extract function b/c each website is different and requires a different approach to extract the links.
'''

import re
import time
from playwright.sync_api import Page
from playwright.sync_api import TimeoutError as PlaywrightTimeout

DELAY = 1.5
# Words that mean a card is NOT available
UNAVAILABLE = re.compile(
    r"sold\s*out|wait\s*list|rented|leased|no longer available"
    r"|not available|unavailable",
    re.I,
)
# --------- boiler plate ----------------------------------------------------------------------

# ok so for every <a> whose url matches the patttern we have to find the parent that contains the matching link.
# then we have to return the link + the text and images inside the parent so we can read the status (sold out, 3 units left, available, etc)
_CARDS_JS = """
(els, pat) => {
  const re = new RegExp(pat);
  const distinct = n => new Set(
      [...n.querySelectorAll('a[href]')].map(a => a.href).filter(h => re.test(h)));
  return els.filter(a => re.test(a.href)).map(a => {
    let card = a;
    while (card.parentElement && card.parentElement !== document.body &&
           distinct(card.parentElement).size <= 1) card = card.parentElement;
    const imgs = [...card.querySelectorAll('img')]
        .map(i => (i.currentSrc || i.src || '') + ' ' + (i.alt || '')).join(' ');
    return {href: a.href, text: ((card.innerText || '') + ' ' + imgs).trim()};
  });
}
"""

def goto(page: Page, url: str):
    """Open a URL, wait for it to settle, and return the response."""
    resp = page.goto(url, wait_until="domcontentloaded", timeout=45_000)
    try:
        page.wait_for_load_state("networkidle", timeout=10_000)
    except PlaywrightTimeout:
        pass
    time.sleep(DELAY)
    return resp

def ok(resp) -> bool:
    return resp is not None and resp.status < 400 # literally just makes sure there was a response and it wasn't an error

def available_links(source, pattern, is_available=None, keep_fragment=False, show_cards=False):
    """Links on `source` (a Page or Frame) whose URL matches regex `pattern`
    and whose card passes `is_available(card_text)`.

    show_cards=True prints each card's text and the keep/drop decision, for
    debugging a filter. Returns (available_links, total_links_found).
    """
    if is_available is None:
        def is_available(text):
            return not UNAVAILABLE.search(text)

    verdict: dict[str, bool] = {}
    for card in source.eval_on_selector_all("a[href]", _CARDS_JS, pattern):
        href = card["href"] if keep_fragment else card["href"].split("#")[0]
        good = is_available(card["text"])
        if show_cards:
            lines = [ln.strip() for ln in card["text"].splitlines() if ln.strip()]
            print(f"      {'KEEP' if good else 'DROP'}  {href}\n            {' | '.join(lines)[:300]}")
        verdict[href] = verdict.get(href, True) and good
    available = [h for h, good in verdict.items() if good]
    print(f"    {len(verdict)} found, {len(available)} available")
    return available, len(verdict)


def dedupe(links):
    return list(dict.fromkeys(links))

# --------- sites scrapers ------------------------------------------------------------------------

def scrape_uarea(page: Page) -> list[str]:
    """University Area Apartments: numbered pages /apartments/page/N/."""
    base = "https://www.universityarea.com/apartments/"
    pattern = r"universityarea\.com/apartments/[^/?#]+/?$"
    links: list[str] = []
    for n in range(1, 31):
        url = base if n == 1 else f"{base}page/{n}/"
        print(f"  {url}")
        if not ok(goto(page, url)):
            break  # ran past the last page
        found, total = available_links(page, pattern)
        if total == 0:
            break  # an empty page means we're past the last one
        links += found
    return dedupe(links)


def scrape_rentfromben(page: Page) -> list[str]:
    """Rent From Ben: one page per bedroom count, units like /711-euclid-2/."""
    categories = [f"https://rentfromben.com/{n}-bedrooms/" for n in range(1, 6)]
    categories.append("https://rentfromben.com/x-large-groups-6-and-above-apartments/")
    # Unit slugs start with a street number; "/1-bedrooms/" etc. are categories.
    pattern = r"rentfromben\.com/(?!\d+-bedrooms)\d[^/?#]*/?$"
    links: list[str] = []
    for url in categories:
        print(f"  {url}")
        if not ok(goto(page, url)):
            continue
        links += available_links(page, pattern)[0]
    return dedupe(links)


def scrape_opr(page: Page) -> list[str]:
    """OPR Developers. The vacancy pages fill in their listing cards with
    JavaScript; each card links to /listings/detail/<uuid>, and there is no
    paging. Their listings feed only publishes available units, so every
    link found is kept (no availability filter).

    Note: the page first says "Showing 0 of 0 results" and only fills in after
    loading, so we wait for the detail links to appear rather than trusting
    that text.
    """
    urls = [
        "https://www.oprdevelopers.com/vacancies",
        "https://www.oprdevelopers.com/2027-2028-available-apartment",
    ]
    link_selector = 'a[href*="/listings/detail/"]'
    pattern = r"oprdevelopers\.com/listings/detail/[0-9a-fA-F-]+"
    links: list[str] = []
    for url in urls:
        print(f"  {url}")
        if not ok(goto(page, url)):
            continue
        try:
            page.wait_for_selector(link_selector, timeout=20_000)
        except PlaywrightTimeout:
            print("    no listings appeared (none posted, or the page changed)")
            continue
        page.wait_for_timeout(2_000)  # let the rest of the cards finish rendering
        links += available_links(page, pattern, is_available=lambda text: True)[0]
    return dedupe(links)


def scrape_victory(page: Page) -> list[str]:
    """Victory at Syracuse: five buildings on one site. The site publishes no
    availability (floor plans say "Call for Details"; availability lives on a
    separate host), so this returns all five property pages."""
    print("  https://victoryatsyracuse.com/")
    if not ok(goto(page, "https://victoryatsyracuse.com/")):
        return []
    pattern = r"victoryatsyracuse\.com/victory-(?:at|on)-[^/?#]+/?$"
    return dedupe(available_links(page, pattern)[0])


def scrape_505(page: Page) -> list[str]:
    """The 505 on Walnut: one link per floor plan that has units available
    (cards read like "8 units"; a plan with none shows no count)."""
    url = "https://www.the505onwalnut.com/floor-plans"
    print(f"  {url}")
    if not ok(goto(page, url)):
        return []
    try:
        page.wait_for_selector('a[href*="model="]', timeout=15_000)
    except PlaywrightTimeout:
        print("    no floor plan links appeared")
        return []

    def has_units(text: str) -> bool:
        return bool(re.search(r"\b[1-9]\d*\s+units?\b", text, re.I)) \
            and not UNAVAILABLE.search(text)

    pattern = r"the505onwalnut\.com/floor-plans\?model=\d+"
    return dedupe(available_links(page, pattern, is_available=has_units, show_cards=True)[0])


def scrape_campuswest(page: Page) -> list[str]:
    """Campus West: one link per floor plan. The page shows no availability
    counts (they live in an embedded SightMap), so this only drops plans whose
    card says sold out / waitlist. Treat the result as "plans offered"."""
    url = "https://www.campuswestsyracuse.com/syracuse/campus-west/student/"
    print(f"  {url}")
    if not ok(goto(page, url)):
        return []
    pattern = r"campuswestsyracuse\.com/syracuse/campus-west/floorplans/[^/]+/fp_name/"
    return dedupe(available_links(page, pattern)[0])


def scrape_theory(page: Page) -> list[str]:
    """Theory: all units are on one page; each links to a #unit_<id> anchor.
    Cards carry a status (Available, N UNITS LEFT, SOLD OUT, JOIN WAITLIST);
    sold-out and waitlist-only plans are dropped."""
    url = "https://www.theorysyracuse.com/floor-plans/"
    print(f"  {url}")
    if not ok(goto(page, url)):
        return []
    pattern = r"theorysyracuse\.com/floor-plans/?#unit_\d+"
    return dedupe(available_links(page, pattern, keep_fragment=True)[0])


SCRAPERS = {
    "uarea": scrape_uarea,
    "rentfromben": scrape_rentfromben,
    "opr": scrape_opr,
    "victory": scrape_victory,
    "505": scrape_505,
    "campuswest": scrape_campuswest,
    "theory": scrape_theory,
}
