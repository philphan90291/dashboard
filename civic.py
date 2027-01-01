"""Traffic deaths, test scores, overdoses, CalFresh, water use, BART, airports and county GDP. Each fails on its own."""
import csv, io, json, os, re, urllib.error, urllib.parse, urllib.request, zipfile
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from more import sheets, table, number

csv.field_size_limit(10**9)
SAMPLES = {}  # a peek at anything that could not be read, saved to civic_debug.json
NOW = datetime.now()

def open_url(url):
    return urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "stats-dashboard"}), timeout=600)
def download(url):
    with open_url(url) as r: return r.read()
def get_json(url):
    return json.loads(download(url))
def norm(s): return re.sub(r"[^a-z0-9]", "", str(s).lower())

def pick(keys, *wanted):
    """The first column whose name, stripped of punctuation, matches one of the wanted names."""
    names = {norm(k): k for k in keys}
    for w in wanted:
        if w in names: return names[w]

def need(tag, sample, **cols):
    missing = [k for k, v in cols.items() if v is None]
    if missing:
        SAMPLES[tag] = sample
        raise RuntimeError(f"columns not found: {missing}")

def load(path):
    try: return json.load(open(path))
    except (OSError, ValueError): return {}

def places_from(old):
    """Turn a saved table back into {place: {measure: {label: value}}}."""
    return {p: {old["measures"][i][0]: {l: v for l, v in zip(old["labels"], s) if v is not None} for i, s in enumerate(series)}
            for p, series in old.get("places", {}).items()}

def build(places, measures):
    if not places: raise RuntimeError("no rows matched")
    labels = sorted({l for p in places.values() for m in p.values() for l in m})
    return table(labels, measures, places)

def current(out, limit=15):  # never publish a source that has stopped updating
    """limit is the oldest the latest figure may be: months for monthly data, years for annual."""
    last = out["labels"][-1]
    age = (NOW.year - int(last[:4])) * 12 + NOW.month - int(last[5:7]) if "-" in last else NOW.year - int(last[:4])
    if age > (limit if "-" in last else min(limit, 3)):
        raise RuntimeError(f"source looks dead: latest figure is {last}")
    return out

# ---- traffic deaths and injuries: California Highway Patrol crash records
def traffic():
    counties = load("elections.json").get("counties", [])
    if len(counties) != 58: raise RuntimeError("county list not available")
    old = load("traffic.json"); places = places_from(old); done = set(old.get("labels", []))
    files = get_json("https://data.ca.gov/api/3/action/package_show?id=ccrs")["result"]["resources"]
    for f in files:
        m = re.fullmatch(r"Crashes_(20\d\d)", f["name"].strip())
        if not m or not 2019 <= int(m[1]) < NOW.year: continue
        year = m[1]
        if year in done and not (int(year) == NOW.year - 1 and NOW.weekday() == 0): continue
        found = {}
        with open_url(f["url"]) as r:
            rows = csv.DictReader(io.TextIOWrapper(r, encoding="utf-8-sig", errors="replace", newline=""))
            keys = rows.fieldnames or []
            county, city = pick(keys, "countycode"), pick(keys, "cityname")
            dead, hurt = pick(keys, "numberkilled"), pick(keys, "numberinjured")
            need("traffic", keys, county=county, city=city, dead=dead, hurt=hurt)
            for row in rows:
                code = int(number(row[county]) or 0)
                where = ["California"] + ([counties[code - 1] + " County"] if 1 <= code <= 58 else [])
                town = " ".join((row[city] or "").split()).title()
                if town and town != "Unincorporated": where.append(town)
                k, i = number(row[dead]) or 0, number(row[hurt]) or 0
                for p in where:
                    t = found.setdefault(p, [0, 0, 0]); t[0] += k; t[1] += i; t[2] += 1
        for p, (k, i, n) in found.items():
            for name, v in (("People killed", k), ("People injured", i), ("Crashes recorded", n)):
                places.setdefault(p, {}).setdefault(name, {})[year] = v
    return current(build(places, [["People killed", "n"], ["People injured", "n"], ["Crashes recorded", "n"]]))

# ---- test scores: Smarter Balanced results from the Department of Education
def caret(blob):
    z = zipfile.ZipFile(io.BytesIO(blob))
    with z.open(max(z.namelist(), key=lambda n: z.getinfo(n).file_size)) as f:
        yield from csv.DictReader(io.TextIOWrapper(f, encoding="latin-1", newline=""), delimiter="^")

def parse_tests(results, entities):
    names = {}
    for r in entities:
        k = list(r)
        c, d, s = pick(k, "countycode"), pick(k, "districtcode"), pick(k, "schoolcode")
        cn, dn = pick(k, "countyname"), pick(k, "districtname")
        need("tests entities", k, c=c, d=d, s=s, cn=cn, dn=dn)
        if int(r[s] or 0): continue
        if int(r[c] or 0) == 0: names[(0, 0)] = "California"
        elif int(r[d] or 0) == 0: names[(int(r[c]), 0)] = r[cn].strip() + " County"
        else: names[(int(r[c]), int(r[d]))] = f"{r[dn].strip()} ({r[cn].strip()})"
    out = {}
    for r in results:
        k = list(r)
        c, d, s = pick(k, "countycode"), pick(k, "districtcode"), pick(k, "schoolcode")
        test, grade = pick(k, "testid"), pick(k, "grade")
        pct = pick(k, "percentagestandardmetandabove", "percentageproficientandabove")
        need("tests results", k, c=c, d=d, s=s, test=test, grade=grade, pct=pct)
        kind = pick(k, "typeid")
        if int(r[s] or 0) or int(r[grade] or 0) != 13 or (kind and int(r[kind] or 0) not in (4, 5, 6)): continue
        subject = {1: "English: share meeting or exceeding standard", 2: "Math: share meeting or exceeding standard"}.get(int(r[test] or 0))
        key = (int(r[c] or 0), int(r[d] or 0))
        v = number(r[pct])
        if subject and key in names and v is not None: out.setdefault(names[key], {})[subject] = v
    return out

def tests():
    base = "https://caaspp-elpac.ets.org/caaspp/researchfiles/"
    old = load("tests.json"); places = places_from(old); done = set(old.get("labels", []))
    for year in range(2021, NOW.year + 1):
        if str(year) in done: continue
        blob = None
        for v in (1, 2, 3, 4):
            try: blob = download(f"{base}sb_ca{year}_1_csv_v{v}.zip"); break
            except urllib.error.HTTPError as e:
                if e.code != 404: raise
        if not blob or blob[:2] != b"PK": SAMPLES[f"tests {year}"] = "not found"; continue
        found = parse_tests(caret(blob), list(caret(download(f"{base}sb_ca{year}entities_csv.zip"))))
        for p, subjects in found.items():
            for s, v in subjects.items(): places.setdefault(p, {}).setdefault(s, {})[str(year)] = v
    return current(build(places, [["English: share meeting or exceeding standard", "%"], ["Math: share meeting or exceeding standard", "%"]]))

# ---- overdose deaths: CDC provisional county counts, 12 months ending
def overdose():
    q = urllib.parse.urlencode({"$where": "st_abbrev='CA'", "$limit": 50000})
    rows = get_json("https://data.cdc.gov/resource/gb4e-yj24.json?" + q)
    keys = set().union(*rows[:200]) if rows else set()
    county, year, month = pick(keys, "countyname"), pick(keys, "year"), pick(keys, "month")
    deaths = pick(keys, "provisionaldrugoverdose", "provisionaldrugoverdosedeaths")
    need("overdose", rows[:5], county=county, year=year, month=month, deaths=deaths)
    places = {}
    for r in rows:
        v = number(r.get(deaths, ""))
        if v is None: continue
        places.setdefault(r[county], {}).setdefault("Drug overdose deaths, past 12 months", {})[f"{int(r[year])}-{int(r[month]):02d}"] = v
    return current(build(places, [["Drug overdose deaths, past 12 months", "n"]]))

# ---- CalFresh: Department of Social Services report DFA 256
MONTHS = {m: i for i, m in enumerate("jan feb mar apr may jun jul aug sep oct nov dec".split(), 1)}
def month_of(s):
    s = s.strip().lower()
    if m := re.match(r"(\d{4})-(\d\d)", s): return f"{m[1]}-{m[2]}"
    if m := re.match(r"(\d\d?)/\d\d?/(\d{4})", s): return f"{m[2]}-{int(m[1]):02d}"
    if (m := re.match(r"([a-z]{3})[a-z]*[ -]+(\d{2,4})$", s)) and m[1] in MONTHS:
        return f"{int(m[2]) + (2000 if len(m[2]) == 2 else 0)}-{MONTHS[m[1]]:02d}"

def calfresh():
    url = ("https://data.chhs.ca.gov/dataset/a83fcac1-9e4f-4322-bab4-4e4438135535/resource/"
           "9336db42-059b-43cd-ad7b-dc9f2d86608a/download/dfa256m.csv")
    rows = csv.DictReader(io.StringIO(download(url).decode("utf-8-sig", "replace")))
    keys = rows.fieldnames or []
    county, date = pick(keys, "county", "countyname"), pick(keys, "date", "reportmonth", "month", "reportdate")
    persons = next((k for k in keys if "person" in norm(k) and "total" in norm(k) and not re.search(r"issu|benefit|amount", norm(k))), None)
    homes = next((k for k in keys if "household" in norm(k) and "total" in norm(k) and not re.search(r"issu|benefit|amount", norm(k))), None)
    first = [r for _, r in zip(range(3), rows)]
    need("calfresh", {"columns": keys, "rows": first}, county=county, date=date, persons=persons, homes=homes)
    places = {}
    def add(r):
        when = month_of(r[date] or "")
        if not when or when < "2015": return
        name = r[county].strip()
        name = "California" if norm(name) in ("statewide", "california") else name + " County"
        for label, col in (("People receiving CalFresh", persons), ("Households receiving CalFresh", homes)):
            v = number(r[col] or "")
            if v is not None and v >= 0: places.setdefault(name, {}).setdefault(label, {})[when] = v
    for r in first: add(r)
    for r in rows: add(r)
    if not places: SAMPLES["calfresh"] = {"columns": keys, "rows": first}
    return current(build(places, [["People receiving CalFresh", "n"], ["Households receiving CalFresh", "n"]]))

# ---- water use: State Water Board supplier reports
def water():
    files = get_json("https://data.ca.gov/api/3/action/package_show?id=urws-conservation-supply-demand")["result"]["resources"]
    f = next((f for f in files if re.search(r"supply and demand", f["name"], re.I) and f.get("format", "").upper() == "CSV"
              and "dictionary" not in f["name"].lower()), None)
    if not f:
        SAMPLES["water"] = [x["name"] for x in files]
        raise RuntimeError("supplier file not found")
    rows = csv.DictReader(io.StringIO(download(f["url"]).decode("utf-8-sig", "replace")))
    keys = rows.fieldnames or []
    name = pick(keys, "suppliername", "watersystemname", "supplier")
    date = pick(keys, "reportperiodstartdate", "reportingmonth", "month", "reportmonth", "date")
    gpcd = next((k for k in keys if "gpcd" in norm(k)), None)
    first = [r for _, r in zip(range(3), rows)]
    need("water", {"columns": keys, "rows": first}, name=name, date=date, gpcd=gpcd)
    places = {}
    for r in first + list(rows):
        when, v = month_of(r[date] or ""), number(r[gpcd] or "")
        if when and v and 0 < v < 1000:
            places.setdefault(r[name].strip(), {}).setdefault("Residential gallons per person per day", {})[when] = round(v, 1)
    if not places: SAMPLES["water"] = {"columns": keys, "rows": first}
    return current(build(places, [["Residential gallons per person per day", "n"]]))

# ---- BART ridership: average weekday trips by entry station
STATIONS = dict(zip("RM EN EP NB BK AS MA 19 12 LM FV CL SL BF HY SH UC FM CN PH WC LF OR RR OW EM MT PL CC 16 24 GP BP DC CM SS SB SO MB WD OA WS NC WP AN PC ML BE".split(),
    ["Richmond", "El Cerrito del Norte", "El Cerrito Plaza", "North Berkeley", "Downtown Berkeley", "Ashby", "MacArthur",
     "19th St. Oakland", "12th St. Oakland", "Lake Merritt", "Fruitvale", "Coliseum", "San Leandro", "Bay Fair", "Hayward",
     "South Hayward", "Union City", "Fremont", "Concord", "Pleasant Hill", "Walnut Creek", "Lafayette", "Orinda", "Rockridge",
     "West Oakland", "Embarcadero", "Montgomery", "Powell", "Civic Center", "16th St. Mission", "24th St. Mission", "Glen Park",
     "Balboa Park", "Daly City", "Colma", "South San Francisco", "San Bruno", "SFO airport", "Millbrae", "West Dublin",
     "Oakland airport", "Warm Springs", "North Concord", "Pittsburg/Bay Point", "Antioch", "Pittsburg Center", "Milpitas",
     "Berryessa/North San Jose"]))

def sheet_names(blob):
    z = zipfile.ZipFile(io.BytesIO(blob))
    return [s.get("name") for s in ET.fromstring(z.read("xl/workbook.xml")).iter() if s.tag.endswith("}sheet")]

def parse_bart(blob):
    """Average weekday entries by station code, summed down the columns of the origin-destination grid."""
    books, names = sheets(blob), sheet_names(blob)
    i = next((i for i, n in enumerate(names) if "weekday" in n.lower()), 0)
    rows = books[min(i, len(books) - 1)]
    for h, head in enumerate(rows[:8]):
        cols = {j: c.upper() for j, c in enumerate(head) if c.upper() in STATIONS}
        if len(cols) >= 40: break
    else:
        SAMPLES["bart"] = {"sheets": names, "rows": [r[:12] for r in rows[:8]]}
        raise RuntimeError("station grid not found")
    totals = {code: 0.0 for code in cols.values()}
    for r in rows[h + 1:]:
        if not r or r[0].upper().removesuffix(".0") not in STATIONS: continue
        for j, code in cols.items():
            totals[code] += number(r[j]) or 0 if j < len(r) else 0
    return totals

def bart():
    page = download("https://www.bart.gov/about/reports/ridership").decode("utf-8", "replace")
    links = [urllib.parse.urljoin("https://www.bart.gov/", l) for l in re.findall(r'href="([^"]+\.(?:xlsx|zip))"', page, re.I)]
    old = load("bart.json"); places = places_from(old); done = set(old.get("labels", []))
    def take(blob, when):
        totals = parse_bart(blob)
        for code, v in totals.items(): places.setdefault(STATIONS[code], {}).setdefault("Average weekday entries", {})[when] = round(v)
        places.setdefault("All BART", {}).setdefault("Average weekday entries", {})[when] = round(sum(totals.values()))
    for url in links:
        name = urllib.parse.unquote(url.rsplit("/", 1)[-1])
        if m := re.search(r"Ridership_(20\d\d)(\d\d)\.xlsx$", name, re.I):
            if f"{m[1]}-{m[2]}" not in done: take(download(url), f"{m[1]}-{m[2]}")
        elif (m := re.search(r"ridership.*(20\d\d)\.zip$", name, re.I)) and int(m[1]) >= 2019:
            if f"{m[1]}-12" in done: continue
            z = zipfile.ZipFile(io.BytesIO(download(url)))
            for inner in z.namelist():
                if not inner.startswith("__MACOSX") and (n := re.search(r"(20\d\d)(\d\d)\.xlsx$", inner)): take(z.read(inner), f"{n[1]}-{n[2]}")
    if not places: SAMPLES["bart"] = links[:30]
    return current(build(places, [["Average weekday entries", "n"]]))

# ---- airports: Bureau of Transportation Statistics, passengers departing
AIRPORTS = {"SFO": "San Francisco (SFO)", "OAK": "Oakland (OAK)", "SJC": "San Jose (SJC)", "STS": "Sonoma County (STS)"}
def airports():
    rows, size = [], 50000
    while True:
        page = get_json(f"https://data.bts.gov/resource/r495-tyji.json?$limit={size}&$offset={len(rows)}&$order=:id")
        rows += page
        if len(page) < size: break
    keys = set().union(*rows[:500]) if rows else set()
    code = pick(keys, "origin", "originairportcode", "airportcode", "origincode", "airport")
    year, month, date = pick(keys, "year"), pick(keys, "month"), pick(keys, "reportingmonth", "date", "period", "monthyear")
    riders = pick(keys, "passengers", "totalpassengers", "pax", "totalpax", "sumpassengers")
    need("airports", rows[:5], code=code, when=date or (year and month), riders=riders)
    places = {}
    for r in rows:
        a = str(r.get(code, "")).strip().upper()
        v = number(r.get(riders, ""))
        if a not in AIRPORTS or v is None: continue
        when = f"{int(float(r[year]))}-{int(float(r[month])):02d}" if year and month else month_of(str(r.get(date, "")))
        if when and when >= "2015":
            slot = places.setdefault(AIRPORTS[a], {}).setdefault("Passengers departing", {})
            slot[when] = slot.get(when, 0) + v
    if not places: SAMPLES["airports"] = rows[:5]
    return current(build(places, [["Passengers departing", "n"]]))

# ---- county economic output: Bureau of Economic Analysis
def gdp():
    key = os.getenv("BEA_KEY")
    if not key: raise RuntimeError("BEA_KEY is not set")
    places = {}
    for line, label, scale in (("1", "Real economic output (inflation-adjusted)", 1000), ("3", "Economic output (current dollars)", 1000)):
        q = urllib.parse.urlencode({"UserID": key, "method": "GetData", "datasetname": "Regional", "TableName": "CAGDP1",
                                    "LineCode": line, "GeoFips": "COUNTY", "Year": "ALL", "ResultFormat": "json"})
        res = get_json("https://apps.bea.gov/api/data?" + q)["BEAAPI"]["Results"]
        if "Data" not in res:
            SAMPLES["gdp"] = str(res)[:500]
            raise RuntimeError("BEA returned no data")
        for r in res["Data"]:
            v = number(r["DataValue"])
            if r["GeoFips"].startswith("06") and v is not None:
                name = r["GeoName"].split(",")[0].strip() + " County"
                places.setdefault(name, {}).setdefault(label, {})[r["TimePeriod"]] = v * scale
    return current(build(places, [["Real economic output (inflation-adjusted)", "$"], ["Economic output (current dollars)", "$"]]))

def main():
    problems = {}
    for source in (traffic, tests, overdose, water, bart, airports, gdp):
        path = source.__name__ + ".json"
        try:
            new, old = source(), load(path)
            if any(new[k] != old.get(k) for k in new):
                json.dump({"changed": datetime.now(timezone.utc).isoformat(), **new}, open(path, "w"), separators=(",", ":"))
                print(f"{path}: {len(new['places'])} places through {new['labels'][-1]}")
        except Exception as e:
            problems[source.__name__] = repr(e).replace(os.getenv("BEA_KEY") or "\0", "***")
            print(f"::warning::{source.__name__} failed: {problems[source.__name__]}")
    out = {"problems": problems, "samples": SAMPLES}
    if out != load("civic_debug.json"): json.dump(out, open("civic_debug.json", "w"), indent=1, default=str)
