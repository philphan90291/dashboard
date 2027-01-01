"""Rent burden from the Census Bureau's American Community Survey, 5-year estimates. Uses CENSUS_KEY."""
import json, math, os, re, time, urllib.parse, urllib.request, urllib.error
from datetime import date, datetime, timezone

# B25070: renter households by gross rent as a share of income. B25064: median gross rent.
OVER30 = ["B25070_007", "B25070_008", "B25070_009", "B25070_010"]
TOTAL, OVER50, UNKNOWN, RENT = "B25070_001", "B25070_010", "B25070_011", "B25064_001"
FIELDS = [v + s for v in [TOTAL, *OVER30, UNKNOWN, RENT] for s in "EM"]

def get(year, geo):
    query = {"get": "NAME," + ",".join(FIELDS), **geo, "key": os.environ["CENSUS_KEY"].strip()}
    url = f"https://api.census.gov/data/{year}/acs/acs5?" + urllib.parse.urlencode(query, safe=":*,")
    for wait in (10, 30, None):
        try:
            with urllib.request.urlopen(url, timeout=180) as r:
                table = json.load(r)
            return [dict(zip(table[0], row)) for row in table[1:]]
        except (urllib.error.URLError, TimeoutError, ValueError) as e:
            code = getattr(e, "code", None)
            if code == 404: return None  # that year is not published yet
            if wait is None: raise RuntimeError(f"Census {year}: {e}") from None  # never print the key
            time.sleep(wait)

def value(row, name):  # the Census marks missing figures with large negative numbers
    try: v = float(row[name])
    except (TypeError, ValueError, KeyError): return None
    return v if v >= 0 else None

def share(row, parts):
    """Percent of renters (where the share could be computed) and its margin of error."""
    total, unknown = value(row, TOTAL + "E"), value(row, UNKNOWN + "E")
    counts = [value(row, p + "E") for p in parts]
    if total is None or unknown is None or None in counts or total - unknown <= 0: return None, None
    top, base = sum(counts), total - unknown
    p = top / base
    errors = [value(row, x + "M") for x in [*parts, TOTAL, UNKNOWN]]
    if None in errors: return round(100 * p, 1), None
    top_error = math.hypot(*errors[:-2]); base_error = math.hypot(*errors[-2:])
    under = top_error**2 - (p * base_error)**2
    if under < 0: under = top_error**2 + (p * base_error)**2
    return round(100 * p, 1), round(100 * math.sqrt(under) / base, 1)

def place_name(name):
    name = name.split(",")[0]
    return re.sub(r" CDP$", " (unincorporated)", re.sub(r" (city|town)$", "", name))

def main():
    if not os.getenv("CENSUS_KEY"):
        print("::warning::Rent burden skipped: no CENSUS_KEY"); return
    try: old = json.load(open("rent.json"))
    except (OSError, ValueError): old = {}
    years = {}
    for year in range(2011, date.today().year + 1):
        rows = get(year, {"for": "us:1"})
        if not rows: continue
        rows[0]["NAME"] = "United States"
        rows += get(year, {"for": "state:06"}) or []
        rows += get(year, {"for": "county:*", "in": "state:06"}) or []
        rows += get(year, {"for": "place:*", "in": "state:06"}) or []
        years[str(year)] = {place_name(r["NAME"]): [*share(r, OVER30), *share(r, [OVER50]),
                            value(r, RENT + "E"), value(r, RENT + "M")] for r in rows}
    if not years: raise RuntimeError("The Census returned no years")
    labels = sorted(years)
    names = sorted({n for y in years.values() for n in y})
    new = {"labels": labels, "places": {n: [years[y].get(n) for y in labels] for n in names}}
    if new["labels"] != old.get("labels") or new["places"] != old.get("places"):
        json.dump({"changed": datetime.now(timezone.utc).isoformat(), **new}, open("rent.json", "w"), separators=(",", ":"))
        print(f"Rent burden: {len(names)} places, {labels[0]} to {labels[-1]}")
    else:
        print("No new rent burden data")
