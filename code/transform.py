'''
transform.py turns the addresses clean.py found into (lat, lon) coordinates using the Syracuse geocoder. It saves the results in data/properties.json and data/geocodes.json.
'''

import json
import os
import sys
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen
from playwright.sync_api import sync_playwright

import extract
from cache import CACHE_FILE, load_cache
from clean import get_listing

DATA_DIR = Path(CACHE_FILE).parent
PROPERTIES_FILE = DATA_DIR / "properties.json"
GEOCODES_FILE = DATA_DIR / "geocodes.json"
GEOCODE_URL = "https://portal.app.cent-su.org/api/google/geocode"


def get_api_key() -> str:
    """CENT_API_KEY from the environment, else from the .env file in the project folder (above data/)."""
    env = DATA_DIR.parent / ".env"
    pairs = [line.partition("=") for line in env.read_text().splitlines()] if env.is_file() else []
    values = [v.strip("\"' ") for k, _, v in pairs if k.replace("export", "").strip() == "CENT_API_KEY"]
    return os.environ.get("CENT_API_KEY") or next(filter(None, values), None) or sys.exit(
        f"CENT_API_KEY not found: add a line CENT_API_KEY=your-key to {env}")


def fetch_geocode_json(address: str, key: str):
    url = f"{GEOCODE_URL}?{urlencode({'location': address})}"
    # How the key is sent is a guess (the two most common headers). If the API wants it differently, change it here.
    headers = {"Authorization": f"Bearer {key}", "X-API-Key": key, "Accept": "application/json"}
    try:
        with urlopen(Request(url, headers=headers), timeout=20) as resp:
            return json.load(resp)
    except HTTPError as exc:
        raise RuntimeError(f"geocoder returned HTTP {exc.code}: {exc.read()[:200].decode(errors='replace')}") from None
    except (URLError, ValueError) as exc:
        raise RuntimeError(f"geocoder request failed: {exc}") from None


def find_latlon(data):
    """Dig (lat, lon) out of the response whatever its shape: Google-style results[0].geometry.location
    {lat, lng}, or flat {lat, lng} / {latitude, longitude}."""
    if isinstance(data, dict):
        try:
            lat, lon = data.get("lat", data.get("latitude")), data.get("lng", data.get("lon", data.get("longitude")))
            return float(lat), float(lon)
        except (TypeError, ValueError):
            likely = ("results", "result", "geometry", "location", "data")  # before "viewport"/"bounds" boxes
            data = [data[n] for n in likely if n in data] + [v for n, v in data.items() if n not in likely]
    for item in data if isinstance(data, list) else []:
        if found := find_latlon(item):
            return found
    return None


def geocode(address: str, key: str):
    """(lat, lon), or None if not found or outside Syracuse. Raises RuntimeError if the API itself failed."""
    data = fetch_geocode_json(address, key)
    if isinstance(data, dict) and data.get("status") not in (None, "OK", "ZERO_RESULTS"):
        raise RuntimeError(f"geocoder status {data['status']}: {data.get('error_message', '')}")
    point = find_latlon(data)
    in_syracuse = point and 42.90 < point[0] < 43.20 and -76.35 < point[1] < -75.95  # else it's a wrong match
    return point if in_syracuse else None


def load_json(path: Path) -> dict:
    return json.loads(path.read_text()) if path.exists() else {}


def save_json(path: Path, data: dict) -> None:
    tmp = path.with_suffix(".tmp")  # write-then-rename so a crash can't corrupt the file
    tmp.write_text(json.dumps(data, indent=2, sort_keys=True))
    tmp.replace(path)


def transform_all(cache, props, geocodes, page, key, only=None):
    """Fill in address and coordinates for every active cached link that doesn't have them yet."""
    api_ok = True
    for site, entries in cache.items():
        if only and site not in only:
            continue
        print(site)
        for link_key, entry in entries.items():
            rec = props.setdefault(link_key, {"site": site, "url": entry["url"], "address": None,
                                              "address_source": None, "lat": None, "lon": None})
            rec["active"] = entry["active"]
            read = "beds" in rec  # records from before rent/beds/baths were added lack this key
            if not entry["active"] or (rec["lat"] is not None and read):
                continue  # gone from the site, or already done
            if not rec["address"] or not read:
                try:
                    found = get_listing(page, site, entry["url"])
                    rec.update({k: v for k, v in found.items() if v is not None or k not in rec})  # keep old values
                except Exception as exc:  # one bad page shouldn't stop the rest
                    print(f"  FAILED reading {entry['url']}: {exc!r}")
                print(f"  {rec['address']}   [{rec['address_source']}]  {entry['url']}")
                if not rec["address"]:
                    continue
            if rec["address"] not in geocodes and api_ok:
                try:
                    point = geocode(rec["address"], key)
                except RuntimeError as exc:
                    print(f"  geocoding stopped: {exc}")
                    api_ok = False
                else:
                    if point:
                        geocodes[rec["address"]] = list(point)
                    else:
                        print("  not found by geocoder")
            if rec["address"] in geocodes:
                rec["lat"], rec["lon"] = geocodes[rec["address"]]
        save_json(PROPERTIES_FILE, props)
        save_json(GEOCODES_FILE, geocodes)


if __name__ == "__main__":
    key = get_api_key()
    if sys.argv[1:2] == ["geocode"]:  # python transform.py geocode "505 Walnut Ave, Syracuse, NY"
        address = " ".join(sys.argv[2:]) or "505 Walnut Ave, Syracuse, NY 13210"
        try:
            print("raw response:", json.dumps(fetch_geocode_json(address, key), indent=2)[:1500])
            sys.exit(f"parsed (lat, lon): {geocode(address, key)}")
        except RuntimeError as exc:
            sys.exit(f"geocoding failed: {exc}")
    props, geocodes = load_json(PROPERTIES_FILE), load_json(GEOCODES_FILE)
    extract.DELAY = 0.3  # extract.py waits 1.5s per page; we only need to read one page per link
    with sync_playwright() as pw:
        page = pw.chromium.launch().new_page()
        skip = ("image", "font", "media")  # not needed to read text
        page.route("**/*", lambda r: r.abort() if r.request.resource_type in skip else r.continue_())
        transform_all(load_cache(), props, geocodes, page, key, only=sys.argv[1:])
    active = [p for p in props.values() if p["active"]]
    mapped = sum(p["lat"] is not None for p in active)
    print(f"\n{len(active)} active listings: {mapped} on the map, {len(active) - mapped} without coordinates")
    print(f"saved to {PROPERTIES_FILE}")