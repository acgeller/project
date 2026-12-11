'''
clean.py strips and cleans street addresses so that they're ready for transform.py, where they'll be geocoded
'''

import json
import re
from urllib.parse import urlsplit

from details import details_from_text
from extract import goto, ok

# One building per site, so every link on the site shares one address (from each site's own pages).
SITE_ADDRESSES = {
    "505": "505 Walnut Ave, Syracuse, NY 13210",
    "campuswest": "150 Henry Street, Syracuse, NY 13244",
    "theory": "919 E Genesee St, Syracuse, NY 13210",
}
# Sites where every link is one unit's own page, so its rent/beds/baths can be read off it. (The 505 and
# Theory list all their plans on one page, so a price read there could belong to any of them.)
DETAIL_SITES = {"uarea", "rentfromben", "opr"}
# Victory's site gives no street address for its buildings. Add them here to put them on the map.
ADDRESS_OVERRIDES = {   # part of the link -> address; wins over everything else
    # "victory-at-castle-court": "123 Example St, Syracuse, NY 13210",
}

# "211 Comstock Ave., 1, Syracuse, NY 13210"  (the ", 1" unit part is optional and gets dropped)
TEXT_ADDRESS = re.compile(
    r"(?<![\w$#])(?P<street>\d{1,5}\s+(?=[A-Za-z])[^\n,]{2,60}?)\s*(?:,\s*[^\n,]{1,25}?\s*)?,?\s*"
    r"Syracuse,?\s*(?:NY|New York)\s*(?P<zip>\d{5})?",
    re.I,
)
# "614 South Crouse Ave. Standard Studio" -> "614 South Crouse Ave"
STREET_SUFFIX = re.compile(
    r"^\s*\d{1,5}\s+(?:[A-Za-z.'-]+\s+){0,3}?"
    r"(?:Ave|Avenue|St|Street|Rd|Road|Pl|Place|Blvd|Dr|Drive|Ct|Court|Ln|Lane|Way|Pkwy|Ter|Terrace)\b",
    re.I,
)
# "711 Euclid #2" -> "711 Euclid"   (no street-type word, so take number + one name word)
STREET_FALLBACK = re.compile(r"^\s*\d{1,5}\s+(?:(?:N|S|E|W|North|South|East|West)\.?\s+)?[A-Za-z'-]+", re.I)
HIDE_FURNITURE_JS = "document.querySelectorAll('header, footer, nav').forEach(n => n.style.display = 'none')"


def clean_street(text: str) -> str:
    text = re.sub(r"\s+", " ", text).strip(" ,.;-")
    return re.sub(r"\s+(?:suite|ste|apt|apartment|unit|#)\.?\s*\S+$", "", text, flags=re.I)


def with_city(street: str, zip_code: str | None = None) -> str:
    return f"{street}, Syracuse, NY" + (f" {zip_code}" if zip_code else "")


def address_from_text(text: str) -> str | None:
    m = TEXT_ADDRESS.search(text)
    return with_city(clean_street(m.group("street")), m.group("zip")) if m else None


def street_from_title(text: str) -> str | None:
    m = STREET_SUFFIX.match(text) or STREET_FALLBACK.match(text)
    return with_city(clean_street(m.group(0))) if m else None


def find_key(data, name):
    """First value stored under `name` anywhere inside nested JSON."""
    if isinstance(data, dict):
        if name in data:
            return data[name]
        data = list(data.values())
    if isinstance(data, list):
        for item in data:
            found = find_key(item, name)
            if found:
                return found
    return None


def address_from_jsonld(page) -> str | None:
    """schema.org structured data, if the page has any."""
    scripts = page.eval_on_selector_all('script[type="application/ld+json"]', "els => els.map(e => e.textContent)")
    for raw in scripts:
        try:
            addr = find_key(json.loads(raw), "address")
        except ValueError:
            continue
        if isinstance(addr, str) and addr.strip():
            return addr.strip()
        if isinstance(addr, dict) and addr.get("streetAddress") \
                and (addr.get("addressLocality") or "Syracuse").lower() == "syracuse":
            return with_city(clean_street(addr["streetAddress"]), addr.get("postalCode"))
    return None


def find_address(page, url: str):
    """Read the address off the open page. Tries structured data, then a full "..., Syracuse, NY" in the
    body (header/footer hidden: they hold the landlord's office), then the heading/title, then the link.
    Returns (address, which_method_worked), or (None, None)."""
    address = address_from_jsonld(page)
    if address:
        return address, "structured data"
    page.evaluate(HIDE_FURNITURE_JS)
    address = address_from_text(page.evaluate("document.body.innerText"))
    if address:
        return address, "page text"
    for heading in page.eval_on_selector_all("h1", "els => els.map(e => e.innerText)") + [page.title()]:
        address = street_from_title(heading)
        if address:
            return address, "page title"
    slug = urlsplit(url).path.rstrip("/").rsplit("/", 1)[-1].replace("-", " ")
    address = street_from_title(slug)
    return (address, "link") if address else (None, None)


def get_listing(page, site: str, url: str) -> dict:
    """Address (plus rent/beds/baths on sites where each link is one unit's page) for one link."""
    address, source = next(((a, "override") for part, a in ADDRESS_OVERRIDES.items() if part in url), (None, None))
    if not address and site in SITE_ADDRESSES:
        address, source = SITE_ADDRESSES[site], "known building"
    details = {"price": None, "beds": None, "baths": None}
    if (site in DETAIL_SITES or not address) and ok(goto(page, url)):
        if not address:
            address, source = find_address(page, url)
        if site in DETAIL_SITES:
            page.evaluate(HIDE_FURNITURE_JS)
            details = details_from_text(page.evaluate("document.body.innerText"))
    return {"address": address, "address_source": source, **details}