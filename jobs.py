"""EDD figures: labor force for every county, city and place; jobs and wages by county."""
import csv, json, re, unicodedata, urllib.request

API = "https://publish.data.ca.gov/api/3/action/"
LAUS = "b4bc4656-7866-420f-8d87-4eda4c9996ed"
QCEW = "3f08b68e-1d1a-4ba4-a07d-1ec3392ed191"
CES = "2a5f872d-f7fe-49f2-9581-8f1b17ce5b90"
PLACES = "https://www2.census.gov/geo/docs/reference/codes2020/place/st06_ca_place2020.txt"
MONTHS = "January February March April May June July August September October November December".split()

def lines(url):
    """Read a file one line at a time (some of these are very large)."""
    req = urllib.request.Request(url, headers={"User-Agent": "stats-dashboard"})
    with urllib.request.urlopen(req, timeout=300) as r:
        for raw in r:
            try: yield raw.decode("utf-8-sig")
            except UnicodeDecodeError: yield raw.decode("latin-1")

def api(path):
    return json.loads("".join(lines(API + path)))["result"]

def key(s):
    return "".join(c for c in s.lower() if c.isalnum())

def rows(url):
    """CSV rows as dictionaries, with headings stripped of spaces and punctuation."""
    reader = csv.reader(lines(url))
    head = [key(h) for h in next(reader)]
    for row in reader:
        yield {h: v.strip() for h, v in zip(head, row)}

def number(s):
    try: return float(s.replace(",", ""))
    except (ValueError, AttributeError): return None

def plain(s):  # so "San José city" matches "San Jose city"
    return unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode().lower().strip()

def county_name(s):
    return s if s.endswith("County") else s + " County"

def save(path, new):
    try: old = json.load(open(path))
    except (OSError, ValueError): old = None
    if new != old:
        json.dump(new, open(path, "w"), separators=(",", ":"))

def labor():
    found = {}
    fields = ("unemploymentrate", "laborforce", "employment", "unemployment")
    for r in rows(api("resource_show?id=" + LAUS)["url"]):  # file name changes monthly
        kind, year = r["areatype"].lower(), int(number(r["year"]) or 0)
        adjusted = next((v for k, v in r.items() if k.startswith("seasonallyadjusted")), "N")
        if year < 2015 or adjusted.upper().startswith("Y"): continue
        if kind.startswith("sub"): kind = "place"
        elif "state" in kind: kind = "state"
        elif kind != "county": continue
        month = f"{year}-{MONTHS.index(r['month'])+1:02d}"
        found.setdefault((kind, r["areaname"]), {})[month] = [number(r[f]) for f in fields]
    if not any(k == "place" for k, _ in found): raise RuntimeError("No city rows in the EDD file")
    lookup = {plain(r["PLACENAME"]): [c.strip() for c in r["COUNTIES"].split("~~~")]
              for r in csv.DictReader(lines(PLACES), delimiter="|")}
    months = sorted({m for a in found.values() for m in a})
    areas = []
    for (kind, name), a in sorted(found.items()):
        counties = []
        if kind == "county": counties = [county_name(name)]
        if kind == "place": counties = lookup.get(plain(name), ["Other places"])
        area = {"name": name, "kind": kind, "counties": counties}
        for i, label in enumerate(("rate", "force", "employed", "unemployed")):
            area[label] = [a[m][i] if m in a else None for m in months]
        area["emprate"] = [round(e / f * 100, 1) if e is not None and f else None
                           for e, f in zip(area["employed"], area["force"])]
        areas.append(area)
    save("jobs.json", {"months": months, "areas": areas})
    print(f"EDD labor force: {len(areas)} areas through {months[-1]}")

def wage_files():
    for f in api("package_show?id=" + QCEW)["resources"]:
        name = f["url"].rsplit("/", 1)[-1].lower()
        years = [int(y) for y in re.findall(r"20\d\d", name)]
        if name.startswith("qcew") and name.endswith(".csv") and years and max(years) >= 2020:
            yield f["url"]

def column(row, *names):
    """The first of these headings that the file has (EDD's headings vary)."""
    for n in names:
        if n in row: return n
    raise RuntimeError(f"no {names[0]} column; the file has: {', '.join(row)}")

def quarter_number(s):
    """1-4 from '1st Qtr', 'Q1', '01', '2026-Q1' or 'First'; None for anything else."""
    s = s.lower()
    m = re.search(r"(?<![0-9])0?([1-4])(?![0-9])", s)
    if m: return int(m.group(1))
    return next((i for i, w in enumerate(("first", "second", "third", "fourth"), 1) if w in s), None)

def wages():
    cells = {}  # (area, industry, quarter) -> [jobs, total wages]
    skipped = set()  # quarter values that could not be read
    for url in wage_files():
        cols = None
        for r in rows(url):
            if cols is None:
                cols = {want: column(r, *names) for want, names in {
                    "areatype": ["areatype"], "areaname": ["areaname"], "year": ["year"],
                    "quarter": ["quarter", "timeperiod", "qtr", "period"],
                    "ownership": ["ownership"], "naicscode": ["naicscode"], "industryname": ["industryname"],
                    "averagemonthlyemployment": ["averagemonthlyemployment", "avgmonthlyemployment"],
                    "totalwagesallworkers": ["totalwagesallworkers", "totalwages"]}.items()}
            r = {want: r[have] for want, have in cols.items()}
            kind = r["areatype"].lower()
            # "United States" rows are in this file too, so ask for California by name
            if kind != "county" and not kind.startswith("california"): continue
            code, owner = r["naicscode"], r["ownership"].lower()
            jobs = number(r.get("averagemonthlyemployment"))
            pay = number(r.get("totalwagesallworkers"))
            if owner.startswith("total") or jobs is None or pay is None: continue
            names = []
            if code == "10":
                names = ["All jobs"] + ([] if owner == "private" else ["Government"])
            elif len(code) == 4 and code.startswith("10") and owner == "private":
                names = [r["industryname"]]
            if not names: continue
            qn = quarter_number(r["quarter"])
            if qn is None:
                skipped.add(r["quarter"]); continue
            area = county_name(r["areaname"]) if kind == "county" else "California"
            quarter = f"{int(number(r['year']))} Q{qn}"
            for n in names:
                c = cells.setdefault((area, n, quarter), [0, 0])
                c[0] += jobs; c[1] += pay
    if not cells: raise RuntimeError(f"No rows read from the EDD wage files; quarter values seen: {sorted(skipped)[:8]}")
    quarters = sorted({q for _, _, q in cells})
    areas = {}
    for (area, industry, q), (jobs, pay) in sorted(cells.items()):
        series = areas.setdefault(area, {}).setdefault(industry, [[None] * len(quarters), [None] * len(quarters)])
        i = quarters.index(q)
        series[0][i] = round(jobs)
        series[1][i] = round(pay / jobs / 13) if jobs else None  # average weekly wage
    save("wages.json", {"quarters": quarters, "areas": areas})
    print(f"EDD jobs and wages: {len(areas)} areas through {quarters[-1]}")

def industries():
    """Monthly payroll jobs by industry, for metro areas and counties."""
    found = {}
    for f in api("package_show?id=" + CES)["resources"]:
        name = f["url"].rsplit("/", 1)[-1].lower()
        span = re.match(r"ces_(\d{4})(?:-(\d{4}))?_", name)
        if not span or int(span.group(2) or span.group(1)) < 2015: continue
        for r in rows(f["url"]):
            adjusted = next((v for k, v in r.items() if k.startswith("seasonallyadjusted")), "N")
            jobs = number(r.get("currentemployment"))
            if adjusted.upper().startswith("Y") or jobs is None: continue
            if r.get("year") and r.get("month"):
                year, m = int(number(r["year"])), r["month"]
                month = int(m) if m.isdigit() else MONTHS.index(m) + 1
            else:  # dates written 03/01/2026 or 2026-03-01
                parts = re.findall(r"\d+", r["date"])
                year, month = (int(parts[0]), int(parts[1])) if len(parts[0]) == 4 else (int(parts[2]), int(parts[0]))
            if year < 2015: continue
            found.setdefault(r["areaname"], {}).setdefault(r["industrytitle"], {})[f"{year}-{month:02d}"] = round(jobs)
    if not found: raise RuntimeError("No rows read from the EDD industry files")
    months = sorted({m for a in found.values() for s in a.values() for m in s})
    save("ces.json", {"months": months, "areas": {
        a: {i: [s.get(m) for m in months] for i, s in sorted(v.items())} for a, v in sorted(found.items())}})
    print(f"EDD industry jobs: {len(found)} areas through {months[-1]}")

def main():
    for part in (labor, wages, industries):
        try: part()
        except Exception as e: print(f"::warning::EDD {part.__name__} failed: {e!r}")

if __name__ == "__main__":
    main()
