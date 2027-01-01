"""San Jose police: the department's monthly crime table, and the city's calls-for-service files. Calls are not crimes."""
import csv, io, json, re, urllib.error, urllib.parse, urllib.request, urllib.robotparser
from datetime import datetime, timezone
from html.parser import HTMLParser

csv.field_size_limit(10**9)
NOW = datetime.now(timezone.utc)
SAMPLES = {}
TABLE_PAGE = "https://www.sjpd.org/records/crime-stats-maps/crime-statistics"
PORTAL = "https://data.sanjoseca.gov"
PACKAGE = PORTAL + "/dataset/c5929f1b-7dbe-445e-83ed-35cca0d3ca8b/resource/"
KNOWN = {2017: "80093bd5-386a-4345-b7c0-5877ffd6a6c4", 2019: "22e37864-017c-4be4-b29a-1ffa0d93f26d",
         2021: "9ca4f4d5-2a86-4a26-9a63-5956e68571f2", 2024: "df207219-ba82-407d-8190-5b31edaded79",
         2025: "0bc5ea69-fcc7-4998-ab6c-70c3a0df778b", 2026: "dc0ec99c-0c6b-45fb-b1ec-faf072fe4833"}
MONTHS = "JAN FEB MAR APR MAY JUN JUL AUG SEP OCT NOV DEC".split()

def download(url):
    with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "stats-dashboard"}), timeout=600) as r:
        return r.read()

def allowed(url):
    """Respect the site's robots.txt. A missing file means no restrictions."""
    parts = urllib.parse.urlsplit(url)
    try: text = download(f"{parts.scheme}://{parts.netloc}/robots.txt").decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        if e.code == 404: return True
        raise
    rules = urllib.robotparser.RobotFileParser(); rules.parse(text.splitlines())
    return rules.can_fetch("stats-dashboard", url)

def fetch(url):
    if not allowed(url): raise RuntimeError(f"robots.txt does not allow {url}")
    return download(url)

def load(path):
    try: return json.load(open(path))
    except (OSError, ValueError): return {}

def save(path, out):
    old = load(path)
    if any(out[k] != old.get(k) for k in out):
        json.dump({"changed": NOW.isoformat(), **out}, open(path, "w"), separators=(",", ":"))
        print(f"{path}: through {out['labels'][-1]}")

# ---- the department's crime table: one year at a time, so every month read is saved
class Tables(HTMLParser):
    def __init__(self):
        super().__init__(); self.tables, self.cell, self.text = [], None, []
    def handle_starttag(self, tag, attrs):
        if tag == "table": self.tables.append([])
        elif tag == "tr" and self.tables: self.tables[-1].append([])
        elif tag in ("td", "th"): self.cell = []
    def handle_endtag(self, tag):
        if tag in ("td", "th") and self.cell is not None and self.tables and self.tables[-1]:
            self.tables[-1][-1].append(" ".join("".join(self.cell).split())); self.cell = None
    def handle_data(self, data):
        self.text.append(data)
        if self.cell is not None: self.cell.append(data)

def parse_crime(page):
    p = Tables(); p.feed(page)
    year = re.search(r"JAN\s*[-\u2013]\s*DEC\s+(20\d\d)", " ".join(p.text), re.I)
    for rows in p.tables:
        head = next((r for r in rows if [c.upper()[:3] for c in r[1:13]] == MONTHS), None)
        if not head or not year: continue
        found = {}
        for r in rows[rows.index(head) + 1:]:
            if len(r) < 13 or not r[0] or "total" in r[0].lower(): continue
            for m, cell in enumerate(r[1:13], 1):
                cell = cell.replace(",", "")
                if cell.isdigit(): found.setdefault(r[0], {})[f"{year[1]}-{m:02d}"] = int(cell)
        if found: return found
    SAMPLES["crime table"] = [t[:4] for t in p.tables[:3]]
    raise RuntimeError("crime table not found")

def crime():
    store = load("sjpd_crime.json")
    saved = {o: {l: v for l, v in zip(store["labels"], s) if v is not None} for o, s in store.get("offenses", {}).items()}
    for offense, months in parse_crime(fetch(TABLE_PAGE).decode("utf-8", "replace")).items():
        saved.setdefault(offense, {}).update(months)
    labels = sorted({l for m in saved.values() for l in m})
    if (NOW.year - int(labels[-1][:4])) * 12 + NOW.month - int(labels[-1][5:]) > 9:
        raise RuntimeError(f"crime table looks stale: latest month {labels[-1]}")
    save("sjpd_crime.json", {"labels": labels, "offenses": {o: [m.get(l) for l in labels] for o, m in saved.items()}})

# ---- calls for service
def links():
    found = {y: f"{PACKAGE}{rid}/download/policecalls{y}.csv" for y, rid in KNOWN.items()}
    try:
        res = json.loads(fetch(PORTAL + "/api/3/action/package_show?id=police-calls-for-service"))["result"]["resources"]
        for f in res:
            if m := re.search(r"policecalls(20\d\d)\.csv$", f.get("url", "")): found[int(m[1])] = f["url"]
    except Exception as e:
        SAMPLES["file list"] = repr(e)
    return found

def day(s):
    s = (s or "").strip()
    if m := re.match(r"(\d{4})-(\d\d)", s): return f"{m[1]}-{m[2]}"
    if m := re.match(r"(\d\d?)/\d\d?/(\d{4})", s): return f"{m[2]}-{int(m[1]):02d}"

def count_year(text, year):
    months, flags = {}, set()
    rows = csv.DictReader(io.StringIO(text))
    keys = {re.sub(r"[^A-Z]", "", k.upper()): k for k in rows.fieldnames or []}
    date = keys.get("OFFENSEDATE") or keys.get("REPORTDATE") or keys.get("STARTDATE")
    kind, homeless = keys.get("CALLTYPE"), keys.get("UNHOUSED")
    if not date or not kind:
        SAMPLES["calls columns"] = rows.fieldnames
        raise RuntimeError("calls columns not found")
    for r in rows:
        when = day(r[date])
        if not when or when[:4] != str(year): continue
        t = months.setdefault(when, {})
        names = ["All calls", " ".join((r[kind] or "Not stated").split()).capitalize()]
        flag = (r.get(homeless) or "").strip().lower()
        flags.add(flag)
        if flag.startswith(("y", "true", "unhoused")) or flag == "1": names.append("Flagged as involving an unhoused person")
        for n in names: t[n] = t.get(n, 0) + 1
    SAMPLES["unhoused values"] = sorted(flags)[:20]
    return months

def calls():
    store = load("calls_store.json")
    years = store.get("years", {}) if "flags" in store else {}  # re-read once to record the unhoused codes
    for year, url in sorted(links().items()):
        if year < 2019 or year > NOW.year: continue
        if str(year) in years and (year < NOW.year - 1 or (year == NOW.year - 1 and NOW.weekday() != 0)): continue
        try: text = fetch(url).decode("utf-8-sig", "replace")
        except urllib.error.HTTPError as e:
            if e.code != 404: raise
            SAMPLES[f"calls {year}"] = "not found"; continue
        if months := count_year(text, year): years[str(year)] = months
    if not years: raise RuntimeError("no calls read")
    flags = sorted(set(store.get("flags", [])) | set(SAMPLES.get("unhoused values", [])))
    if years != store.get("years") or flags != store.get("flags"): json.dump({"years": years, "flags": flags}, open("calls_store.json", "w"), separators=(",", ":"))
    keep = [max(map(int, years))]
    while str(keep[0] - 1) in years: keep.insert(0, keep[0] - 1)  # no silent gaps in a line
    months = {m: t for y in keep for m, t in years[str(y)].items() if m <= NOW.strftime("%Y-%m")}
    labels = sorted(months)
    if keep[-1] < NOW.year - 1: raise RuntimeError(f"calls look stale: latest month {labels[-1]}")
    totals = {}
    for m in labels[-12:]:
        for n, v in months[m].items(): totals[n] = totals.get(n, 0) + v
    fixed = [n for n in ("All calls", "Flagged as involving an unhoused person") if totals.get(n)]
    top = sorted((n for n in totals if n not in fixed and n != "Flagged as involving an unhoused person"), key=lambda n: -totals[n])[:40]
    save("calls.json", {"labels": labels, "offenses": {n: [months[l].get(n, 0) for l in labels] for n in fixed + top}})

def main():
    problems = {}
    for job in (calls,):  # sjpd.org refuses automated downloads, so the crime table is not requested
        try: job()
        except Exception as e:
            problems[job.__name__] = repr(e)
            print(f"::warning::San Jose police {job.__name__} failed: {e!r}")
    out = {"problems": problems, "samples": SAMPLES}
    if out != load("sjpd_debug.json"): json.dump(out, open("sjpd_debug.json", "w"), indent=1)
