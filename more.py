"""Population, deaths, businesses, home price index and crimes solved. Each source fails on its own."""
import csv, io, json, os, re, urllib.error, urllib.parse, urllib.request, zipfile
import xml.etree.ElementTree as ET
from datetime import date, datetime, timedelta, timezone

SAMPLES = {}  # a peek at any file that could not be read, saved to debug.json

def download(url):
    req = urllib.request.Request(url, headers={"User-Agent": "stats-dashboard"})
    with urllib.request.urlopen(req, timeout=300) as r:
        return r.read()

def number(s):
    try: return float(str(s).replace(",", "").replace("$", ""))
    except ValueError: return None

def sheets(blob):
    """Rows of every sheet in an .xlsx file, as lists of text."""
    z = zipfile.ZipFile(io.BytesIO(blob))
    ns = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
    shared = []
    if "xl/sharedStrings.xml" in z.namelist():
        shared = ["".join(t.text or "" for t in si.iter(ns + "t")) for si in ET.fromstring(z.read("xl/sharedStrings.xml")).iter(ns + "si")]
    out = []
    for name in sorted(n for n in z.namelist() if re.match(r"xl/worksheets/sheet\d+\.xml$", n)):
        rows = []
        for row in ET.fromstring(z.read(name)).iter(ns + "row"):
            cells = {}
            for c in row.iter(ns + "c"):
                col = 0
                for ch in re.match(r"[A-Z]+", c.get("r")).group(): col = col * 26 + ord(ch) - 64
                v = c.findtext(ns + "v")
                if c.get("t") == "s" and v is not None: v = shared[int(v)]
                elif c.get("t") == "inlineStr": v = "".join(t.text or "" for t in c.iter(ns + "t"))
                cells[col - 1] = (v or "").strip()
            rows.append([cells.get(i, "") for i in range(max(cells, default=-1) + 1)])
        out.append(rows)
    return out

def table(labels, measures, places):
    """places: {name: {measure name: {label: value}}}"""
    return {"labels": [str(l) for l in labels], "measures": measures,
            "places": {p: [[v.get(m, {}).get(l) for l in labels] for m, _ in measures] for p, v in sorted(places.items())}}

# ---- population: Department of Finance report E-4
def header_year(cell):
    if re.fullmatch(r"20[2-4]\d", cell): return int(cell)
    m = re.search(r"(?:1/1/|January\s+(?:1,\s*)?)(20\d\d)", cell)
    if m: return int(m[1])
    n = number(cell)
    if n and 43800 < n < 55000:  # Excel date
        d = date(1899, 12, 30) + timedelta(days=int(n))
        if d.month == 1 and d.day == 1: return d.year
    return None

def parse_population(books):
    places = {}
    for rows in books:
        cols, county = {}, None
        for row in rows:
            found = {i: header_year(c) for i, c in enumerate(row) if header_year(c)}
            years = sorted(found.values())
            if len(found) >= 3 and years == list(range(years[0], years[0] + len(years))) and years[-1] <= date.today().year + 1:
                cols = found; continue
            if not cols or not row or not row[0] or number(row[0]) is not None: continue
            name = " ".join(row[0].split())
            values = {y: number(row[i]) for i, y in cols.items() if i < len(row) and number(row[i]) is not None}
            if not values:
                if len(name) < 30: county = name.replace(" County", "")
                continue
            low = name.lower()
            if low.startswith("balance") or low in ("incorporated", "unincorporated"): continue
            if low == "county total":
                if not county: continue
                name = county + " County"
            elif low in ("state total", "california", "state"): name = "California"
            places.setdefault(name, {"pop": {}})["pop"].update(values)
    return places

def population():
    for year in range(date.today().year + 1, 2025, -1):
        url = ("https://dof.ca.gov/media/docs/forecasting/Demographics/estimates/"
               f"e-4-population-estimates-for-cities-counties-and-the-state-2021-{year}-with-2020-census-benchmark/E-4_{year}_InternetVersion.xlsx")
        try: blob = download(url); break
        except urllib.error.HTTPError as e:
            if e.code != 404: raise
    else: raise RuntimeError("E-4 file not found")
    books = sheets(blob)
    places = parse_population(books)
    if len(places) < 400 or "San Jose" not in places:
        SAMPLES["population"] = [b[:45] for b in books[:6]]
        raise RuntimeError(f"layout not understood: {len(places)} places")
    years = sorted({y for p in places.values() for y in p["pop"]})
    return {"pop.json": table(years, [["pop", "n"]], places)}

# ---- deaths: Department of Public Health
CHHS = "https://data.chhs.ca.gov/api/3/action/"
def chhs(action, **p):
    return json.loads(download(CHHS + action + "?" + urllib.parse.urlencode(p)))["result"]

def records(resource, geography="Residence"):
    out, offset = [], 0
    while True:
        page = chhs("datastore_search", resource_id=resource, limit=30000, offset=offset,
                    filters=json.dumps({"Strata": "Total Population", "Geography_Type": geography}))["records"]
        out += page; offset += len(page)
        if len(page) < 30000: return out

def deaths():
    files = chhs("package_show", id="death-profiles-by-county")["resources"]
    out = {}
    for target, pattern, monthly in (("deaths.json", r"final deaths by year by county", False),
                                     ("deaths_recent.json", r"provisional deaths by month by county", True)):
        found = [r for r in files if re.search(pattern, r["name"], re.I) and "dictionary" not in r["name"].lower()]
        found.sort(key=lambda r: r["name"], reverse=True)
        if not found: raise RuntimeError("missing file: " + pattern)
        places, labels, causes = {}, set(), {}
        for row in records(found[0]["id"]) or records(found[0]["id"], "Occurrence"):
            n = number(row.get("Count"))
            label = str(row["Year"]) + (f"-{int(row['Month']):02d}" if monthly else "")
            cause = (row.get("Cause_Desc") or row.get("Cause") or "").strip()
            if not cause or not row.get("County"): continue
            causes[cause] = row.get("Cause")
            labels.add(label)
            if n is not None: places.setdefault(row["County"] + " County", {}).setdefault(cause, {})[label] = n
        if not places:
            SAMPLES["deaths"] = chhs("datastore_search", resource_id=found[0]["id"], limit=5)
            raise RuntimeError("no rows matched")
        state = {}
        for cause in causes:
            for label in labels:
                vals = [p.get(cause, {}).get(label) for p in places.values()]
                if len(vals) >= 58 and None not in vals: state.setdefault(cause, {})[label] = sum(vals)  # skip if any county is withheld
        places["California"] = state
        order = sorted(causes, key=lambda c: (causes[c] != "ALL", c))
        out[target] = table(sorted(labels), [[c, "n"] for c in order], places)
    return out

# ---- businesses: Census County Business Patterns
SECTORS = {"00": "All industries", "23": "Construction", "31-33": "Manufacturing", "42": "Wholesale trade", "44-45": "Retail trade",
           "48-49": "Transportation and warehousing", "51": "Information", "52": "Finance and insurance", "53": "Real estate",
           "54": "Professional, scientific and technical", "56": "Administrative and support", "61": "Private education",
           "62": "Health care and social assistance", "71": "Arts and recreation", "72": "Hotels and restaurants", "81": "Other services"}
KINDS = (("ESTAB", "business locations", "n"), ("EMP", "employees", "n"), ("PAYANN", "annual payroll", "$"))

def cbp(year, where):
    for code in ("NAICS2017", "NAICS2022"):
        q = [("get", "NAME,ESTAB,EMP,PAYANN")] + where + [(code, s) for s in SECTORS] + [("key", os.environ.get("CENSUS_KEY", ""))]
        try: body = download(f"https://api.census.gov/data/{year}/cbp?" + urllib.parse.urlencode(q))
        except urllib.error.HTTPError as e:
            if e.code in (400, 404): continue
            raise
        head, *rows = json.loads(body)
        return [dict(zip(head, r), SECTOR=dict(zip(head, r))[code]) for r in rows]
    return []

def business():
    places, years = {}, []
    for year in range(2017, date.today().year):
        rows = cbp(year, [("for", "county:*"), ("in", "state:06")])
        if not rows: continue
        years.append(year)
        for row in rows + cbp(year, [("for", "state:06")]) + cbp(year, [("for", "us:1")]):
            name = row["NAME"].replace(", California", "")
            for key, _, _ in KINDS:
                v = number(row[key])
                if v:  # zero means withheld or none
                    places.setdefault(name, {}).setdefault(f"{SECTORS[row['SECTOR']]}: {key}", {})[year] = v * (1000 if key == "PAYANN" else 1)
    if not years: raise RuntimeError("no years returned")
    measures = [[f"{s}: {k}", f] for s in SECTORS.values() for k, _, f in KINDS]
    out = table(years, measures, places)
    out["names"] = {f"{s}: {k}": f"{s}: {label}" for s in SECTORS.values() for k, label, _ in KINDS}
    return {"business.json": out}

# ---- home price index: Federal Housing Finance Agency
def parse_prices(books):
    places = {}
    for rows in books:
        head = None
        for row in rows:
            low = [c.lower() for c in row]
            if head is None:
                if any("fips" in c for c in low) and "year" in low: head = low
                continue
            r = dict(zip(head, row))
            value = number(next((v for k, v in r.items() if "2000" in k), ""))
            if r.get("state") != "CA" or value is None: continue
            places.setdefault(r["county"] + " County", {"hpi": {}})["hpi"][int(float(r["year"]))] = value
    return places

def prices():
    books = sheets(download("https://www.fhfa.gov/hpi/download/annual/hpi_at_county.xlsx"))
    places = parse_prices(books)
    if len(places) < 40:
        SAMPLES["prices"] = [b[:15] for b in books[:2]]
        raise RuntimeError("layout not understood")
    years = [y for y in sorted({y for p in places.values() for y in p["hpi"]}) if y >= 2000]
    return {"prices.json": table(years, [["hpi", "n"]], places)}

# ---- crimes solved: Department of Justice
KNOWN = "https://data-openjustice.doj.ca.gov/sites/default/files/dataset/2026-07/Crimes_and_Clearances_with_Arson-1985-2025.csv"
def newest_crime_file():
    try:
        page = download("https://openjustice.doj.ca.gov/data").decode("utf-8", "replace")
        links = re.findall(r'[^"\']*Crimes_and_Clearances_with_Arson-1985-\d{4}\.csv', page)
        if links: return urllib.parse.urljoin("https://openjustice.doj.ca.gov/", max(links, key=lambda u: u[-8:-4]))
    except OSError: pass
    return KNOWN

CRIMES = (("Violent", "violent crimes"), ("Property", "property crimes"), ("Homicide", "homicides"))
def parse_crimes(text):
    reader = csv.DictReader(io.StringIO(text))
    need = {"Year", "County", "NCICCode"} | {k + s for k, _ in CRIMES for s in ("_sum", "Clr_sum")}
    if not need <= set(reader.fieldnames or []):
        SAMPLES["crimes"] = reader.fieldnames
        raise RuntimeError("unexpected columns")
    sums, latest = {}, 0
    for row in reader:
        year = int(row["Year"])
        if year < 2010: continue
        latest = max(latest, year)
        for place in (row["NCICCode"].strip(), row["County"].strip() + " (all agencies)", "California (all agencies)"):
            for kind, _ in CRIMES:
                a, b = number(row[kind + "_sum"]), number(row[kind + "Clr_sum"])
                if a is None or b is None: continue
                t = sums.setdefault(place, {}).setdefault(kind, {}).setdefault(year, [0, 0])
                t[0] += a; t[1] += b
    places = {}
    for place, kinds in sums.items():
        for kind, label in CRIMES:
            for year, (a, b) in kinds.get(kind, {}).items():
                p = places.setdefault(place, {})
                p.setdefault(f"Reported {label}", {})[year] = a
                if a: p.setdefault(f"Cleared share of {label}", {})[year] = round(100 * b / a, 1)
    measures = [m for _, l in CRIMES for m in ([f"Cleared share of {l}", "%"], [f"Reported {l}", "n"])]
    return table(range(2010, latest + 1), measures, places)

def crimes():
    return {"solved.json": parse_crimes(download(newest_crime_file()).decode("utf-8-sig", "replace"))}

def main():
    problems = {}
    for source in (population, deaths, business, prices, crimes):
        try:
            for path, new in source().items():
                try: old = json.load(open(path))
                except (OSError, ValueError): old = {}
                if any(new[k] != old.get(k) for k in new):
                    json.dump({"changed": datetime.now(timezone.utc).isoformat(), **new}, open(path, "w"), separators=(",", ":"))
                    print(f"{path}: {len(new['places'])} places through {new['labels'][-1]}")
        except Exception as e:
            problems[source.__name__] = repr(e)
            print(f"::warning::{source.__name__} failed: {e!r}")
    # saved so that a failure can be read from the repository
    json.dump({"problems": problems, "samples": {k: v for k, v in SAMPLES.items() if k in problems or (k == "crimes" and "crimes" in problems)}}, open("debug.json", "w"), default=str)
