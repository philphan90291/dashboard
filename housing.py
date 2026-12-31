"""Home prices (FHFA), building permits (Census) and mortgage rates (Freddie Mac)."""
import csv, json, urllib.request, urllib.error
from datetime import date

FHFA = "https://www.fhfa.gov/hpi/download/monthly/hpi_master.csv"
PERMITS = "https://www2.census.gov/econ/bps/County/"
RATES = "https://www.freddiemac.com/pmms/docs/PMMS_history.csv"
PRICE_AREAS = {("MSA", "41940"): "San Jose metro", ("MSA", "41884"): "San Francisco metro",
               ("MSA", "36084"): "Oakland metro", ("State", "CA"): "California",
               ("USA or Census Division", "USA"): "United States"}
COUNTIES = {"001": "Alameda", "013": "Contra Costa", "041": "Marin", "055": "Napa",
            "075": "San Francisco", "081": "San Mateo", "085": "Santa Clara",
            "095": "Solano", "097": "Sonoma"}

def fetch(url):
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 stats-dashboard"})
    with urllib.request.urlopen(req, timeout=300) as r:
        return r.read().decode("latin-1").lstrip("\xef\xbb\xbf")

def prices():
    found = {}
    for r in csv.DictReader(fetch(FHFA).splitlines()):
        area = PRICE_AREAS.get((r["level"], r["place_id"]))
        if (area and r["frequency"] == "quarterly" and r["hpi_flavor"] == "all-transactions"
                and r["hpi_type"] == "traditional" and int(r["yr"]) >= 2010 and r["index_nsa"]):
            found.setdefault(area, {})[f"{r['yr']} Q{r['period']}"] = float(r["index_nsa"])
    if not found: raise RuntimeError("No Bay Area rows in the FHFA file")
    return table(found)

def table(found):
    labels = sorted({k for s in found.values() for k in s})
    return {"labels": labels, "series": {n: [s.get(k) for k in labels] for n, s in found.items()}}

def permit_file(name):
    """Housing units permitted, by California county FIPS code; None if not published."""
    try: text = fetch(PERMITS + name)
    except urllib.error.HTTPError as e:
        if e.code == 404: return None
        raise
    out = {}
    for row in csv.reader(text.splitlines()):
        row = [c.strip() for c in row]
        if len(row) >= 18 and row[1] == "06":
            out[row[2].zfill(3)] = sum(int(row[i]) for i in (7, 10, 13, 16))
    return out

def permits():
    today = date.today()
    annual, monthly = {}, {}
    for year in range(2015, today.year + 1):
        got = permit_file(f"co{year}a.txt")
        if not got: continue
        for code, name in COUNTIES.items():
            if code in got: annual.setdefault(name + " County", {})[str(year)] = got[code]
        annual.setdefault("California", {})[str(year)] = sum(got.values())
    for back in range(36, 0, -1):
        y, m = divmod(today.year * 12 + today.month - 1 - back, 12)
        got = permit_file(f"co{y % 100:02d}{m + 1:02d}c.txt")
        for code, name in COUNTIES.items():
            if got and code in got: monthly.setdefault(name + " County", {})[f"{y}-{m + 1:02d}"] = got[code]
    if not annual or not monthly: raise RuntimeError("Census permit files not found")
    return {"annual": table(annual), "monthly": table(monthly)}

def rates():
    found = {}
    for r in csv.DictReader(fetch(RATES).splitlines()):
        month, day, year = r["date"].split("/")
        if int(year) >= 2015 and r["pmms30"].strip():
            found[f"{year}-{int(month):02d}-{int(day):02d}"] = float(r["pmms30"])
    if not found: raise RuntimeError("No rates in the Freddie Mac file")
    return table({"30-year fixed": found})

def main():
    try: old = json.load(open("housing.json"))
    except (OSError, ValueError): old = {}
    new = dict(old)  # a source that fails keeps its last good figures
    for part in (prices, permits, rates):
        try: new[part.__name__] = part()
        except Exception as e: print(f"::warning::Housing {part.__name__} failed: {e!r}")
    if new != old:
        json.dump(new, open("housing.json", "w"), separators=(",", ":"))
    print("Housing sections saved:", ", ".join(new) or "none")

if __name__ == "__main__":
    main()
