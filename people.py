"""Income, poverty, home values, education, insurance and working from home (Census ACS 5-year)."""
import json, os, time, urllib.parse, urllib.request, urllib.error
from datetime import date, datetime, timezone
from rent import value, place_name

# key: (label, kind, counted columns, column they are a share of)
MEASURES = {
    "income": ("Median household income", "$", ["B19013_001"], None),
    "poverty": ("People below the poverty line", "%", ["B17001_002"], "B17001_001"),
    "homevalue": ("Median home value, as estimated by owners", "$", ["B25077_001"], None),
    "degree": ("Adults 25 and over with a bachelor's degree or more", "%",
               ["B15003_022", "B15003_023", "B15003_024", "B15003_025"], "B15003_001"),
    "uninsured": ("People without health insurance", "%",
                  ["B27010_017", "B27010_033", "B27010_050", "B27010_066"], "B27010_001"),
    "athome": ("Workers who work from home", "%", ["B08301_021"], "B08301_001"),
}
FIELDS = sorted({c + s for _, _, parts, base in MEASURES.values() for c in parts + ([base] if base else []) for s in "EM"})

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
            if code in (400, 404): return None  # that year or table is not there
            if wait is None: raise RuntimeError(f"Census {year}: {e}") from None  # never print the key
            time.sleep(wait)

def figure(row, parts, base):
    """[figure, margin of error]"""
    if not base: return [value(row, parts[0] + "E"), value(row, parts[0] + "M")]
    counts, whole = [value(row, p + "E") for p in parts], value(row, base + "E")
    if None in counts or not whole: return [None, None]
    p = sum(counts) / whole
    errors, whole_error = [value(row, x + "M") for x in parts], value(row, base + "M")
    if None in errors or whole_error is None: return [round(100 * p, 1), None]
    top = sum(e * e for e in errors)
    under = top - (p * whole_error) ** 2
    if under < 0: under = top + (p * whole_error) ** 2
    return [round(100 * p, 1), round(100 * under ** 0.5 / whole, 1)]

def main():
    if not os.getenv("CENSUS_KEY"):
        print("::warning::Census profile skipped: no CENSUS_KEY"); return
    try: old = json.load(open("people.json"))
    except (OSError, ValueError): old = {}
    years = {}
    for year in range(2013, date.today().year + 1):
        rows = get(year, {"for": "us:1"})
        if not rows: continue
        rows[0]["NAME"] = "United States"
        for geo in ({"for": "state:06"}, {"for": "county:*", "in": "state:06"}, {"for": "place:*", "in": "state:06"}):
            rows += get(year, geo) or []
        years[str(year)] = {place_name(r["NAME"]): [x for _, _, parts, base in MEASURES.values()
                            for x in figure(r, parts, base)] for r in rows}
    if not years: raise RuntimeError("The Census returned no years")
    labels = sorted(years)
    names = sorted({n for y in years.values() for n in y})
    new = {"labels": labels, "measures": [[label, kind] for label, kind, _, _ in MEASURES.values()],
           "places": {n: [years[y].get(n) for y in labels] for n in names}}
    if any(new[k] != old.get(k) for k in new):
        json.dump({"changed": datetime.now(timezone.utc).isoformat(), **new}, open("people.json", "w"), separators=(",", ":"))
        print(f"Census profile: {len(names)} places, {labels[0]} to {labels[-1]}")
    else:
        print("No new Census profile data")
