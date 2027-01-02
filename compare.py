"""State and national figures, so California can be compared with other states and the United States.
Sources: BLS (jobs, unemployment), FHFA (home prices), Census ACS and Building Permits Survey, FBI (crime).
Each source is saved separately; one that fails keeps its last good figures and is named in compare_debug.json."""
import csv, json, os, urllib.request, urllib.error
from datetime import date, datetime, timezone

STATES = dict(s.split(":") for s in """01:Alabama 02:Alaska 04:Arizona 05:Arkansas 06:California 08:Colorado 09:Connecticut
10:Delaware 11:District_of_Columbia 12:Florida 13:Georgia 15:Hawaii 16:Idaho 17:Illinois 18:Indiana 19:Iowa 20:Kansas 21:Kentucky
22:Louisiana 23:Maine 24:Maryland 25:Massachusetts 26:Michigan 27:Minnesota 28:Mississippi 29:Missouri 30:Montana 31:Nebraska
32:Nevada 33:New_Hampshire 34:New_Jersey 35:New_Mexico 36:New_York 37:North_Carolina 38:North_Dakota 39:Ohio 40:Oklahoma 41:Oregon
42:Pennsylvania 44:Rhode_Island 45:South_Carolina 46:South_Dakota 47:Tennessee 48:Texas 49:Utah 50:Vermont 51:Virginia 53:Washington
54:West_Virginia 55:Wisconsin 56:Wyoming""".split())
STATES = {k: v.replace("_", " ") for k, v in STATES.items()}
NAMES = set(STATES.values())
US = "United States"
ABBR = dict(zip(STATES, "AL AK AZ AR CA CO CT DE DC FL GA HI ID IL IN IA KS KY LA ME MD MA MI MN MS MO MT NE NV NH NJ NM NY NC ND OH OK OR PA RI SC SD TN TX UT VT VA WA WV WI WY".split()))

def text(url, body=None):
    req = urllib.request.Request(url, data=json.dumps(body).encode() if body else None,
                                 headers={"User-Agent": "stats-dashboard", "Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=300) as r:
        return r.read().decode("latin-1")

def pack(found):
    """{place: {period: value}} -> {"labels": [...], "places": {place: [...]}}"""
    labels = sorted({k for s in found.values() for k in s})
    return {"labels": labels, "places": {n: [s.get(k) for k in labels] for n, s in sorted(found.items())}}

def bls():
    ids = {}  # series id -> (measure, place, multiplier)
    for f, name in STATES.items():
        ids[f"LAUST{f}0000000000003"] = ("unemp", name, 1)
        ids[f"LAUST{f}0000000000005"] = ("employed", name, 1)
        ids[f"SMU{f}000000000000001"] = ("jobs", name, 1000)
    ids.update({"LNU04000000": ("unemp", US, 1), "LNU02000000": ("employed", US, 1000), "CEU0000000001": ("jobs", US, 1000)})
    key, year = os.getenv("BLS_KEY"), date.today().year
    size, span = (50, 19) if key else (25, 9)
    found, every = {}, list(ids)
    for i in range(0, len(every), size):
        body = {"seriesid": every[i:i + size], "startyear": str(year - span), "endyear": str(year)}
        if key: body["registrationkey"] = key
        reply = json.loads(text("https://api.bls.gov/publicAPI/v2/timeseries/data/", body))
        if reply.get("status") != "REQUEST_SUCCEEDED": raise RuntimeError(f"BLS: {reply.get('message')}")
        for s in reply["Results"]["series"]:
            measure, place, times = ids[s["seriesID"]]
            for d in s["data"]:
                if not d["period"].startswith("M") or d["period"] == "M13": continue
                try: v = float(d["value"])
                except ValueError: continue
                found.setdefault(measure, {}).setdefault(place, {})[f"{d['year']}-{d['period'][1:]}"] = round(v * times, 1)
    if len(found) < 3 or any(len(v) < 50 for v in found.values()): raise RuntimeError("BLS replies are missing states")
    return {k: pack(v) for k, v in found.items()}

def fhfa():
    wanted = {a: STATES[f] for f, a in ABBR.items()}
    found = {}
    for r in csv.DictReader(text("https://www.fhfa.gov/hpi/download/monthly/hpi_master.csv").lstrip("\xef\xbb\xbf").splitlines()):
        if r["frequency"] != "quarterly" or r["hpi_flavor"] != "all-transactions" or r["hpi_type"] != "traditional": continue
        if int(r["yr"]) < 2000 or not r["index_nsa"]: continue
        place = wanted.get(r["place_id"]) if r["level"] == "State" else (US if r["place_id"] == "USA" else None)
        if place: found.setdefault(place, {})[f"{r['yr']} Q{r['period']}"] = float(r["index_nsa"])
    if len(found) < 50: raise RuntimeError("FHFA file is missing states")
    return {"hpi": pack(found)}

def bps_file(name):
    """Homes permitted by state from one Census file, plus the U.S. total; None if not posted."""
    try: body = text("https://www2.census.gov/econ/bps/State/" + name)
    except urllib.error.HTTPError as e:
        if e.code == 404: return None
        raise
    out = {}
    for row in csv.reader(body.splitlines()):
        row = [c.strip() for c in row]
        if len(row) >= 17 and row[4] in NAMES and row[1].zfill(2) in STATES:
            out[row[4]] = sum(int(row[i] or 0) for i in (6, 9, 12, 15))
    if len(out) < 50: raise RuntimeError(f"{name}: expected 51 states, found {len(out)}. File begins: {body[:500]!r}")
    out[US] = sum(out.values())
    return out

def permits():
    today = date.today()
    annual, monthly = {}, {}
    for year in range(2010, today.year + 1):
        for place, v in (bps_file(f"st{year}a.txt") or {}).items():
            annual.setdefault(place, {})[str(year)] = v
    for back in range(72, 0, -1):
        y, m = divmod(today.year * 12 + today.month - 1 - back, 12)
        for place, v in (bps_file(f"st{y % 100:02d}{m + 1:02d}c.txt") or {}).items():
            monthly.setdefault(place, {})[f"{y}-{m + 1:02d}"] = v
    if not monthly: raise RuntimeError("No Census state permit files found")
    return {"permits_monthly": pack(monthly), "permits_annual": pack(annual)}

def census():
    import people, rent
    if not os.getenv("CENSUS_KEY"): raise RuntimeError("CENSUS_KEY is not set")
    found, errors = {}, {}
    def put(measure, place, year, value, moe):
        if value is None: return
        found.setdefault(measure, {}).setdefault(place, {})[year] = value
        errors.setdefault(measure, {}).setdefault(place, {})[year] = moe
    def label(r, nation): return US if nation else r["NAME"]
    for year in range(2011, date.today().year + 1):
        for geo, nation in (({"for": "us:1"}, True), ({"for": "state:*"}, False)):
            for r in (rent.get(year, geo) or []):
                name = label(r, nation)
                if name not in NAMES and name != US: continue
                v, e = rent.share(r, rent.OVER30); put("burden", name, str(year), v, e)
                put("rent", name, str(year), rent.value(r, rent.RENT + "E"), rent.value(r, rent.RENT + "M"))
            if year < 2013: continue
            for r in (people.get(year, geo) or []):
                name = label(r, nation)
                if name not in NAMES and name != US: continue
                for key, (_, _, parts, base) in people.MEASURES.items():
                    v, e = people.figure(r, parts, base); put(key, name, str(year), v, e)
    if "income" not in found: raise RuntimeError("The Census returned no state figures")
    out = {}
    for measure, places in found.items():
        packed = pack(places)
        packed["moe"] = {n: [errors[measure][n].get(k) for k in packed["labels"]] for n in packed["places"]}
        out[measure] = packed
    return out

def population():
    import urllib.parse
    found = {}
    for year in range(2011, date.today().year + 1):
        for geo, nation in (("us:1", True), ("state:*", False)):
            q = urllib.parse.urlencode({"get": "NAME,B01003_001E", "for": geo, "key": os.environ["CENSUS_KEY"].strip()}, safe=":*,")
            try: table = json.loads(text(f"https://api.census.gov/data/{year}/acs/acs5?{q}"))
            except urllib.error.HTTPError as e:
                if e.code == 404: continue
                raise RuntimeError(f"Census population {year}: {e.code}") from None
            for name, value, *_ in table[1:]:
                name = US if nation else name
                if name in NAMES or name == US: found.setdefault(name, {})[str(year)] = int(value)
    if not found: raise RuntimeError("No population figures")
    return {"pop": pack(found)}

def state_crime(old):
    """One request per state and offense, so this is refreshed only every 30 days."""
    import crime
    checked = old.get("crime_checked", "")
    if checked and (date.today() - date.fromisoformat(checked)).days < 30: return {}
    if not os.getenv("FBI_KEY"): raise RuntimeError("FBI_KEY is not set")
    today = date.today()
    last = today.year - (1 if today.month >= 9 else 2)
    years = [str(y) for y in range(2011, last + 1)]
    out, failed = {}, []
    for code, measure in (("V", "violent"), ("P", "property")):
        found = {}
        for f, name in STATES.items():
            try: reply = crime.get(f"/summarized/state/{ABBR[f]}/{code}?from=01-2011&to=12-{last}")
            except RuntimeError as e:
                failed.append(f"{ABBR[f]} {code}: {e}")
                if len(failed) > 5: raise RuntimeError("; ".join(failed)) from None
                continue
            for place in (name, US):
                months = crime.series(reply, "rates", place + " Offenses")[1]
                for y in years:
                    got = [months[k] for k in (f"{y}-{n:02d}" for n in range(1, 13)) if k in months]
                    if len(got) == 12 and all(got): found.setdefault(place, {})[y] = round(sum(got), 1)
        if len(found) < 45: raise RuntimeError(f"FBI: only {len(found)} states had complete years")
        out[measure] = pack(found)
    return out

def main():
    try: old = json.load(open("compare.json"))
    except (OSError, ValueError): old = {}
    series, problems = dict(old.get("series", {})), {}
    extra = {k: old[k] for k in ("crime_checked",) if k in old}
    for source in (bls, fhfa, permits, census, population, state_crime):
        try:
            got = source(old) if source is state_crime else source()
            series.update(got)
            if source is state_crime and got: extra["crime_checked"] = date.today().isoformat()
        except Exception as e:
            message = repr(e)
            for name in ("BLS_KEY", "CENSUS_KEY", "FBI_KEY"):
                if os.getenv(name): message = message.replace(os.environ[name].strip(), "***")
            problems[source.__name__] = message[:600]
            print(f"::warning::State comparison {source.__name__} failed: {message}")
    json.dump(problems, open("compare_debug.json", "w"), indent=1)
    if series != old.get("series") or extra.get("crime_checked") != old.get("crime_checked"):
        json.dump({"changed": datetime.now(timezone.utc).isoformat(), **extra, "series": series},
                  open("compare.json", "w"), separators=(",", ":"))
    print("State comparison:", ", ".join(series) or "nothing saved")

if __name__ == "__main__":
    main()
