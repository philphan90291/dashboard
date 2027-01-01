"""Money raised and spent by local campaign committees, from the Oakland and San Francisco open data portals."""
import json, time, urllib.request, urllib.parse
from datetime import datetime, timezone

CITIES = {"Oakland": "https://data.oaklandca.gov/resource/rsxe-vvuw.json",
          "San Francisco": "https://data.sfgov.org/resource/9ggq-m8hp.json"}
NAMES = {"name": ("filer_naml", "filer_name"), "thru": ("thru_date", "end_date", "period_end_date", "filing_end_date"),
         "form": ("form_type",), "line": ("line_item", "line_number", "line"),
         "ytd": ("amount_b", "column_b", "calendar_year_total", "amountb")}
FIRST_YEAR = 2018
debug = {}

def get(url):
    req = urllib.request.Request(url, headers={"User-Agent": "stats-dashboard"})
    for attempt in range(5):
        try:
            with urllib.request.urlopen(req, timeout=180) as r:
                return json.load(r)
        except OSError as e:
            if getattr(e, "code", 500) < 500 or attempt == 4: raise
            time.sleep(20 * (attempt + 1))

def city(name, url):
    size = 10000
    if name == "Oakland":  # column names confirmed, so ask only for the two summary lines
        url += "?" + urllib.parse.urlencode({"$where": "form_type='F460' AND line_item in('5','11')"}) + "&"
    else:
        url += "?"
    rows, page = [], get(f"{url}$limit={size}&$order=:id")
    debug[name] = page[:5]
    rows += page
    while len(page) == size and len(rows) < 2_000_000:
        page = get(f"{url}$limit={size}&$order=:id&$offset={len(rows)}")
        rows += page
    keys = set().union(*(r.keys() for r in rows[:2000])) if rows else set()
    col = {k: next((n for n in names if n in keys), None) for k, names in NAMES.items()}
    missing = [k for k, v in col.items() if v is None]
    if missing: raise RuntimeError(f"columns not found: {missing}; portal has {sorted(keys)}")
    latest = {}  # (committee, year) -> {line: (period end, calendar-year total)}
    for r in rows:
        form = str(r.get(col["form"], "")).upper().replace("FORM", "").strip().lstrip("F")
        line = str(r.get(col["line"], "")).strip().removesuffix(".0")
        end, who = str(r.get(col["thru"], ""))[:10], str(r.get(col["name"], "")).strip()
        if form != "460" or line not in ("5", "11") or not who or not end[:4].isdigit(): continue
        if not FIRST_YEAR <= int(end[:4]) <= datetime.now().year: continue
        try: amount = round(float(r.get(col["ytd"])))
        except (TypeError, ValueError): continue
        slot = latest.setdefault((who, end[:4]), {})
        if line not in slot or end >= slot[line][0]: slot[line] = (end, amount)
    years = {}
    for (who, year), slot in latest.items():
        years.setdefault(year, []).append([who, slot.get("5", ("", None))[1], slot.get("11", ("", None))[1],
                                           max(v[0] for v in slot.values())])
    if not years: raise RuntimeError("no Form 460 totals matched")
    return {y: sorted(v, key=lambda x: -(x[1] or 0)) for y, v in sorted(years.items())}

def main():
    try: old = json.load(open("citymoney.json"))
    except (OSError, ValueError): old = {}
    cities = dict(old.get("cities", {}))  # keep the last good figures if a portal fails
    for name, url in CITIES.items():
        try: cities[name] = city(name, url)
        except Exception as e:
            debug[name + " error"] = repr(e)
            print(f"::warning::Campaign money, {name} failed: {e!r}")
    if cities and cities != old.get("cities"):
        json.dump({"changed": datetime.now(timezone.utc).isoformat(), "cities": cities}, open("citymoney.json", "w"), separators=(",", ":"))
        print("citymoney.json saved")
    try: same = json.load(open("citymoney_debug.json")) == debug
    except (OSError, ValueError): same = False
    if not same: json.dump(debug, open("citymoney_debug.json", "w"), indent=1)
