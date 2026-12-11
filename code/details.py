'''
details.py just reads the rent, bedroom count and bathroom count out of a listing page's text (used by clean.py).
'''

import re

WORDS = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8}
NUM = r"(\d+(?:\.\d)?|" + "|".join(WORDS) + ")"
BEDS = re.compile(NUM + r"[\s-]*(?:bed(?:room)?s?|bd|br)\b|\b(studio)\b", re.I)  # "3 Bedroom", "4bd", "Studio"
BATHS = re.compile(NUM + r"[\s-]*(?:bath(?:room)?s?|ba)\b", re.I)
PRICE = re.compile(r"\$\s*(\d{1,2},\d{3}|\d{3,5})(?!\d)")  # "$1500", "$3,300"


def number(word: str):
    value = float(WORDS.get(word.lower(), word))
    return int(value) if value.is_integer() else value


def details_from_text(text: str) -> dict:
    """First plausible monthly rent, then the first bed/bath count on the page (None where not found)."""
    prices = [int(p.replace(",", "")) for p in PRICE.findall(text)]  # skips fees like "$50 application"
    beds, baths = BEDS.search(text), BATHS.search(text)
    return {
        "price": next((p for p in prices if 300 <= p <= 10000), None),
        "beds": (0 if beds.group(2) else number(beds.group(1))) if beds else None,
        "baths": number(baths.group(1)) if baths else None,
    }