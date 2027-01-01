"""Private capital raised, from Form D notices filed with the Securities and Exchange Commission."""
import csv, io, json, os, re, time, urllib.request, urllib.error, zipfile
from datetime import datetime, timezone

FIRST_YEAR = 2019
BASES = ["https://www.sec.gov/files/datastandardsinnovation/data/form-d-data-sets/",
         "https://www.sec.gov/files/structureddata/data/form-d-data-sets/"]
BAY = {
 "Alameda County": "Alameda,Albany,Berkeley,Dublin,Emeryville,Fremont,Hayward,Livermore,Newark,Oakland,Piedmont,Pleasanton,San Leandro,Union City",
 "Contra Costa County": "Antioch,Brentwood,Clayton,Concord,Danville,El Cerrito,Hercules,Lafayette,Martinez,Moraga,Oakley,Orinda,Pinole,Pittsburg,Pleasant Hill,Richmond,San Pablo,San Ramon,Walnut Creek",
 "Marin County": "Belvedere,Corte Madera,Fairfax,Larkspur,Mill Valley,Novato,Ross,San Anselmo,San Rafael,Sausalito,Tiburon",
 "Napa County": "American Canyon,Calistoga,Napa,St. Helena,Yountville",
 "San Francisco County": "San Francisco",
 "San Mateo County": "Atherton,Belmont,Brisbane,Burlingame,Colma,Daly City,East Palo Alto,Foster City,Half Moon Bay,Hillsborough,Menlo Park,Millbrae,Pacifica,Portola Valley,Redwood City,San Bruno,San Carlos,San Mateo,South San Francisco,Woodside",
 "Santa Clara County": "Campbell,Cupertino,Gilroy,Los Altos,Los Altos Hills,Los Gatos,Milpitas,Monte Sereno,Morgan Hill,Mountain View,Palo Alto,San Jose,Santa Clara,Saratoga,Sunnyvale",
 "Solano County": "Benicia,Dixon,Fairfield,Rio Vista,Suisun City,Vacaville,Vallejo",
 "Sonoma County": "Cloverdale,Cotati,Healdsburg,Petaluma,Rohnert Park,Santa Rosa,Sebastopol,Sonoma,Windsor"}
COUNTY = {city: county for county, cities in BAY.items() for city in cities.split(",")}
debug = {}

def download(url):
    contact = os.getenv("SEC_CONTACT")
    if not contact: raise RuntimeError("SEC_CONTACT is not set")
    time.sleep(1)  # well within the SEC's request limit
    req = urllib.request.Request(url, headers={"User-Agent": contact})
    with urllib.request.urlopen(req, timeout=180) as r:
        return r.read()

def fetch(year, q):
    """The quarter's zip file, or None if the SEC has not posted it."""
    for base in BASES:
        for name in (f"{year}q{q}_d.zip", f"{year}q{q}_d_0.zip"):
            try: return download(base + name)
            except urllib.error.HTTPError as e:
                if e.code != 404: raise

def tsv(z, name):
    path = next(n for n in z.namelist() if n.upper().endswith(name + ".TSV"))
    with z.open(path) as f:
        yield from csv.DictReader(io.TextIOWrapper(f, encoding="utf-8", errors="replace"), delimiter="\t", quoting=csv.QUOTE_NONE)

def yes(v): return str(v).strip().lower() in ("true", "yes", "y", "1")

def city_name(s):
    s = " ".join(s.split()).title()
    return {"So. San Francisco": "South San Francisco", "S. San Francisco": "South San Francisco",
            "Saint Helena": "St. Helena", "St Helena": "St. Helena"}.get(s, s)

def summarize(blob):
    """One quarter: new filings and the dollars they report as sold, by area and industry."""
    z = zipfile.ZipFile(io.BytesIO(blob))
    new = {r["ACCESSIONNUMBER"] for r in tsv(z, "FORMDSUBMISSION") if r["SUBMISSIONTYPE"].strip().upper() == "D"}
    firms = {r["ACCESSIONNUMBER"]: (r["ENTITYNAME"].strip(), city_name(r["CITY"]), r["STATEORCOUNTRY"].strip().upper())
             for r in tsv(z, "ISSUERS") if yes(r["IS_PRIMARYISSUER_FLAG"])}
    areas, top = {}, []
    for r in tsv(z, "OFFERING"):
        key = r["ACCESSIONNUMBER"]
        industry = r["INDUSTRYGROUPTYPE"].strip()
        if key not in new or key not in firms or industry == "Pooled Investment Fund": continue
        if yes(r.get("ISPOOLEDINVESTMENTFUNDTYPE")) or yes(r.get("ISBUSINESSCOMBINATIONTRANS")): continue
        if yes(r.get("ISDEBTTYPE")) and not yes(r.get("ISEQUITYTYPE")): continue
        try: sold = round(float(r["TOTALAMOUNTSOLD"] or 0))
        except ValueError: continue
        name, city, state = firms[key]
        where = ["United States"]
        if state == "CA":
            where.append("California")
            if city: where.append(city)
            if city in COUNTY:
                where += ["Bay Area", COUNTY[city]]
                top.append([name, city, sold, industry])
        for area in where:
            for ind in ("All industries", industry):
                slot = areas.setdefault(area, {}).setdefault(ind, [0, 0])
                slot[0] += 1
                slot[1] += sold
    if "California" not in areas: raise RuntimeError("no California filings found in the file")
    return {"areas": areas, "top": sorted(top, key=lambda x: -x[2])[:25]}

def main():
    try: old = json.load(open("vc.json"))
    except (OSError, ValueError): old = {}
    quarters = dict(old.get("quarters", {}))  # posted quarters are read once
    now = datetime.now()
    try:
        for year in range(FIRST_YEAR, now.year + 1):
            for q in range(1, 5):
                label = f"{year} Q{q}"
                if label in quarters or (year, q) >= (now.year, (now.month + 2) // 3): continue
                try:
                    blob = fetch(year, q)
                    if blob is None: debug[label] = "not posted"
                    else: quarters[label] = summarize(blob)
                except urllib.error.HTTPError: raise  # refused: stop asking
                except RuntimeError as e:
                    if "SEC_CONTACT" in str(e): raise
                    debug[label] = repr(e)
                except Exception as e:
                    debug[label] = repr(e)
    finally:
        if quarters != old.get("quarters", {}):
            json.dump({"changed": datetime.now(timezone.utc).isoformat(), "counties": list(BAY), "quarters": dict(sorted(quarters.items()))},
                      open("vc.json", "w"), separators=(",", ":"))
            print(f"vc.json saved: {len(quarters)} quarters")
        try: same = json.load(open("vc_debug.json")) == debug
        except (OSError, ValueError): same = False
        if not same: json.dump(debug, open("vc_debug.json", "w"), indent=1)
