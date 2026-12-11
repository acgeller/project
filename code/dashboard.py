'''
dashboard.py is the Streamlit page: a map of the Syracuse area with a dot per available listing, plus a table of links.

    streamlit run code/dashboard.py

It only reads data/properties.json (written by transform.py); it never scrapes or calls the geocoding API.
Pipeline: load.py (find links) -> transform.py (addresses + coordinates) -> dashboard.py (this page).
'''

import json
from pathlib import Path

import pandas as pd
import streamlit as st

from cache import find_data_dir

PROPERTIES_FILE = Path(find_data_dir()) / "properties.json"  # written by transform.py
SITE_NAMES = {
    "uarea": "University Area Apartments",
    "rentfromben": "Rent From Ben",
    "opr": "OPR Developers",
    "victory": "Victory at Syracuse",
    "505": "The 505 on Walnut",
    "campuswest": "Campus West",
    "theory": "Theory",
}

st.set_page_config(page_title="Off Campus Housing", layout="wide")
st.title("Off Campus Housing - One Stop Shop")

if not PROPERTIES_FILE.exists():
    st.warning("No data yet. Run `python code/load.py`, then `python code/transform.py`, then reload this page.")
    st.stop()

df = pd.DataFrame(list(json.loads(PROPERTIES_FILE.read_text()).values()))
if df.empty:
    st.warning("properties.json is empty. Run `python code/transform.py` first.")
    st.stop()

df = df[df["active"]].copy()  # only listings still on their sites
df["company"] = df["site"].map(SITE_NAMES).fillna(df["site"])
for col in ("price", "beds", "baths"):  # older properties.json files don't have these yet
    df[col] = pd.to_numeric(df.get(col), errors="coerce")

# --------- sidebar filters ------------------------------------------------------------------------


def bed_label(beds: float) -> str:
    return "Studio" if beds == 0 else f"{beds:g}"


with st.sidebar:
    st.header("Filters")
    companies = sorted(df["company"].unique())
    df = df[df["company"].isin(st.multiselect("Listing sources", companies, default=companies))]
    unknown = st.checkbox("Include listings with unknown rent / beds / baths", value=True)

    def passes(column, test):  # rows that pass `test`, plus rows with no value for it if `unknown` is ticked
        return test(df[column]) | (df[column].isna() & unknown)

    low, high = df["price"].min(), df["price"].max()
    if low < high:
        max_rent = st.slider("Max rent ($/month)", int(low), int(high), int(high), step=50)
        df = df[passes("price", lambda p: p <= max_rent)]
    bed_options = sorted(df["beds"].dropna().unique())
    if bed_options:
        beds = st.multiselect("Bedrooms", bed_options, default=bed_options, format_func=bed_label)
        df = df[passes("beds", lambda b: b.isin(beds))]
    min_baths = st.selectbox("Bathrooms (at least)", [0, 1, 1.5, 2, 3], format_func=lambda b: f"{b:g}+" if b else "Any")
    df = df[passes("baths", lambda b: b >= min_baths)]
    order = st.selectbox("Sort by", ["Cheapest first", "Most expensive first", "Most bedrooms", "Fewest bedrooms"])

mapped = df.dropna(subset=["lat", "lon"])

left, middle, right = st.columns(3)
left.metric("Available listings", len(df))
middle.metric("Shown on the map", len(mapped))
right.metric("Missing an address", len(df) - len(mapped))

if mapped.empty:
    st.info("Nothing to put on the map yet. Run `python code/transform.py` to find addresses and coordinates.")
else:  # one dot per address; a building with several listings gets a bigger dot
    points = mapped.assign(lat=mapped["lat"].astype(float), lon=mapped["lon"].astype(float))
    points = points.groupby(["lat", "lon"], as_index=False).agg(listings=("url", "count"))
    points["size"] = 25 + 10 * points["listings"].clip(upper=15)  # metres
    st.map(points, latitude="lat", longitude="lon", size="size")
    st.caption("Bigger dots are buildings with more listings. Open each listing from the table below.")

st.subheader("All available listings")
sort_by = {"Cheapest first": ("price", True), "Most expensive first": ("price", False),
           "Most bedrooms": ("beds", False), "Fewest bedrooms": ("beds", True)}[order]
table = df.sort_values(sort_by[0], ascending=sort_by[1], na_position="last")
table = table[["company", "address", "price", "beds", "baths", "url"]].rename(columns={
    "company": "Source", "address": "Address", "price": "Rent", "beds": "Beds", "baths": "Baths", "url": "Link"})
st.dataframe(
    table,
    hide_index=True,
    column_config={
        "Rent": st.column_config.NumberColumn(format="$%d"),
        "Beds": st.column_config.NumberColumn(format="%d", help="0 = studio"),
        "Link": st.column_config.LinkColumn("Link", display_text="Open listing"),
    },
)
if len(df) > len(mapped):
    st.caption("Listings with no address yet aren't on the map; they're in the table with a blank Address. "
               "For Victory, add its buildings' addresses to ADDRESS_OVERRIDES in clean.py.")