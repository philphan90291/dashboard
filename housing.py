"""Home prices (FHFA), building permits (Census) and mortgage rates (Freddie Mac)."""
import csv, json, re, urllib.request, urllib.error
from datetime import date

FHFA = "https://www.fhfa.gov/hpi/download/monthly/hpi_master.csv"
PERMITS = "https://www2.census.gov/econ/bps/County/"
RATES = "https://www.freddiemac.com/pmms/docs/PMMS_history.csv"
PRICE_AREAS = {("MSA", "41940"): "San Jose metro", ("MSA", "41884"): "San Francisco metro",
               ("MSA", "42034"): "San Rafael metro", ("MSA", "34900"): "Napa metro",
               ("MSA", "42220"): "Santa Rosa metro", ("MSA", "46700"): "Vallejo metro",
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

CITY_FILES = "https://www2.census.gov/econ/bps/Place/West%20Region/"

def city_file(name):
    """Homes permitted by California city: name -> [single-family, in apartment and other multi-unit buildings]."""
    try: text = fetch(CITY_FILES + name)
    except urllib.error.HTTPError as e:
        if e.code == 404: return None
        raise
    out = {}
    for row in csv.reader(text.splitlines()):
        row = [c.strip() for c in row]
        if len(row) < 30 or row[1] != "06": continue
        # the place name is the last field with letters; building, unit and value figures follow it
        i = max(k for k, c in enumerate(row) if any(ch.isalpha() for ch in c))
        if len(row) < i + 13: continue
        place = re.sub(r"\s+(city|town)$", "", row[i].rstrip("."))
        units = [int(row[i + k] or 0) for k in (2, 5, 8, 11)]
        have = out.setdefault(place, [0, 0])
        have[0] += units[0]; have[1] += sum(units[1:])
    if not out: raise RuntimeError(f"No California places in {name}. File begins: {text[:500]!r}")
    return out

def cities():
    today = date.today()
    years = {}
    for year in range(2015, today.year + 1):
        got = city_file(f"we{year}a.txt")
        if got: years[str(year)] = got
    if not years: raise RuntimeError("Census place files not found")
    labels = sorted(years)
    names = sorted({n for y in years.values() for n in y})
    out = {"labels": labels,
           "series": {n: [sum(years[y][n]) if n in years[y] else None for y in labels] for n in names},
           "single": {n: years[labels[-1]].get(n, [None])[0] for n in names}}
    # the newest year-to-date file, and the same months a year earlier
    for back in range(1, 15):
        y, m = divmod(today.year * 12 + today.month - 1 - back, 12)
        if str(y) in years: break
        got = city_file(f"we{y % 100:02d}{m + 1:02d}y.txt")
        if not got: continue
        before = city_file(f"we{(y - 1) % 100:02d}{m + 1:02d}y.txt") or {}
        out["ytd"] = {"through": f"{y}-{m + 1:02d}",
                      "now": {n: sum(v) for n, v in got.items()}, "before": {n: sum(v) for n, v in before.items()}}
        break
    return out

def city_monthly():
    """Homes permitted by California city in each of the last 60 months."""
    today = date.today()
    months, failed = {}, []
    for back in range(60, 0, -1):
        y, m = divmod(today.year * 12 + today.month - 1 - back, 12)
        name = f"we{y % 100:02d}{m + 1:02d}c.txt"
        try: got = city_file(name)
        except Exception as e:  # one bad month should not lose the rest
            failed.append(f"{name}: {e!r}"); continue
        if got: months[f"{y}-{m + 1:02d}"] = {n: sum(v) for n, v in got.items()}
        else: failed.append(f"{name}: not found")
    json.dump({"months_read": len(months), "problems": failed[:2]}, open("housing_debug.json", "w"), indent=1)
    if not months: raise RuntimeError(f"Census monthly place files not read: {failed[:3]}")
    labels = sorted(months)
    names = sorted({n for v in months.values() for n in v})
    return {"labels": labels, "series": {n: [months[k].get(n) for k in labels] for n in names}}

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
    for part in (prices, permits, cities, city_monthly, rates):
        try: new[part.__name__] = part()
        except Exception as e: print(f"::warning::Housing {part.__name__} failed: {e!r}")
    if new != old:
        json.dump(new, open("housing.json", "w"), separators=(",", ":"))
    print("Housing sections saved:", ", ".join(new) or "none")

if __name__ == "__main__":
    main()
