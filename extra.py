"""Demographics (Census ACS 5-year) and county air quality (EPA). Each fails on its own."""
import csv, io, json, os, time, urllib.error, urllib.parse, urllib.request, zipfile
from datetime import date, datetime, timezone
from rent import value, place_name

# label, format, column, column it is a share of
DEMO = [("Median age", "n", "B01002_001E", None),
        ("Hispanic or Latino", "%", "B03002_012E", "B03002_001E"),
        ("White, not Hispanic", "%", "B03002_003E", "B03002_001E"),
        ("Black, not Hispanic", "%", "B03002_004E", "B03002_001E"),
        ("Asian, not Hispanic", "%", "B03002_006E", "B03002_001E"),
        ("Born outside the United States", "%", "B05002_013E", "B05002_001E"),
        ("Occupied homes that are rented", "%", "B25003_003E", "B25003_001E")]
FIELDS = sorted({c for d in DEMO for c in d[2:] if c})

def census(year, geo):
    query = {"get": "NAME," + ",".join(FIELDS), **geo, "key": os.environ["CENSUS_KEY"].strip()}
    url = f"https://api.census.gov/data/{year}/acs/acs5?" + urllib.parse.urlencode(query, safe=":*,")
    for wait in (10, 30, None):
        try:
            with urllib.request.urlopen(url, timeout=180) as r:
                head, *rows = json.load(r)
            return [dict(zip(head, row)) for row in rows]
        except (urllib.error.URLError, TimeoutError, ValueError) as e:
            if getattr(e, "code", None) in (400, 404): return []
            if wait is None: raise RuntimeError(f"Census {year}: {e}") from None  # never print the key
            time.sleep(wait)

def figure(row, col, base):
    v = value(row, col)
    if not base: return v
    whole = value(row, base)
    return None if v is None or not whole else round(100 * v / whole, 1)

def demographics():
    years = {}
    for year in range(2013, date.today().year + 1):
        rows = census(year, {"for": "us:1"})
        if not rows: continue
        rows[0]["NAME"] = "United States"
        for geo in ({"for": "state:06"}, {"for": "county:*", "in": "state:06"}, {"for": "place:*", "in": "state:06"}):
            rows += census(year, geo)
        years[year] = {place_name(r["NAME"]): [figure(r, c, b) for _, _, c, b in DEMO] for r in rows}
    if not years: raise RuntimeError("no years returned")
    names = sorted({n for y in years.values() for n in y})
    return {"labels": [str(y) for y in sorted(years)], "measures": [[d[0], d[1]] for d in DEMO],
            "places": {n: [[years[y].get(n, [None] * len(DEMO))[i] for y in sorted(years)] for i in range(len(DEMO))] for n in names}}

AIR = [("Median Air Quality Index (lower is cleaner)", "n"), ("Days unhealthy for sensitive groups or worse", "n")]
BAD = ("Unhealthy for Sensitive Groups Days", "Unhealthy Days", "Very Unhealthy Days", "Hazardous Days")

def air_file(year):
    req = urllib.request.Request(f"https://aqs.epa.gov/aqsweb/airdata/annual_aqi_by_county_{year}.zip", headers={"User-Agent": "stats-dashboard"})
    try:
        with urllib.request.urlopen(req, timeout=180) as r:
            z = zipfile.ZipFile(io.BytesIO(r.read()))
    except urllib.error.HTTPError as e:
        if e.code == 404: return []
        raise
    return list(csv.DictReader(io.StringIO(z.read(z.namelist()[0]).decode("utf-8-sig"))))

def air(get=air_file):
    data = {}
    for year in range(2010, date.today().year + 1):
        for row in get(year):
            if row["State"] != "California": continue
            data.setdefault(row["County"] + " County", {})[year] = [float(row["Median AQI"]), sum(int(row[c]) for c in BAD)]
    if not data: raise RuntimeError("no California rows")
    years = range(2010, max(y for v in data.values() for y in v) + 1)
    return {"labels": [str(y) for y in years], "measures": [list(a) for a in AIR],
            "places": {n: [[v.get(y, [None, None])[i] for y in years] for i in range(2)] for n, v in sorted(data.items())}}

def main():
    for name, path, source in (("Demographics", "demographics.json", demographics), ("Air quality", "air.json", air)):
        try:
            if path == "demographics.json" and not os.getenv("CENSUS_KEY"): raise RuntimeError("no CENSUS_KEY")
            new = source()
            try: old = json.load(open(path))
            except (OSError, ValueError): old = {}
            if any(new[k] != old.get(k) for k in new):
                json.dump({"changed": datetime.now(timezone.utc).isoformat(), **new}, open(path, "w"), separators=(",", ":"))
                print(f"{name}: {len(new['places'])} places through {new['labels'][-1]}")
        except Exception as e:
            print(f"::warning::{name} failed: {e!r}")
