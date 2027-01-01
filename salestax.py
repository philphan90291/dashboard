"""Taxable sales and local sales tax distributions by California city, from CDTFA open data."""
import json, re, time, urllib.request, urllib.error
from datetime import datetime, timezone

BASE = "https://cdtfa.ca.gov/dataportal/api/odata/"

def fetch(url):
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (stats-dashboard)", "Accept": "application/json"})
    for wait in (10, 30, None):
        try:
            with urllib.request.urlopen(req, timeout=180) as r:
                return json.load(r)
        except (urllib.error.URLError, TimeoutError) as e:
            if wait is None: raise RuntimeError(f"{e} at {url}") from None
            time.sleep(wait)

def norm(row):  # lower-case field names without spaces or punctuation
    return {re.sub(r"[^a-z0-9]", "", k.lower()): v for k, v in row.items()}

def rows(name):
    d = fetch(BASE + name + "?%24count=true")
    out, total = list(d["value"]), d.get("@odata.count")
    while d.get("@odata.nextLink"):
        d = fetch(d["@odata.nextLink"]); out += d["value"]
    while total and len(out) < total:  # the server capped the page without giving a next link
        page = fetch(f"{BASE}{name}?%24skip={len(out)}")["value"]
        if not page or page[0] == out[0]: raise RuntimeError(f"{name}: got only {len(out)} of {total} rows")
        out += page
    return [norm(r) for r in out]

def number(v):
    if isinstance(v, (int, float)): return float(v)
    s = re.sub(r"[$,\s]", "", str(v or ""))
    try: return float(s)
    except ValueError: return None

def city_name(s):
    s = re.sub(r"^(city and county of|city of|town of)\s+", "", str(s or "").strip(), flags=re.I)
    return s.title() if s.isupper() else s

def taxable(data):
    found = {}  # (name, year) -> {quarter: (total, retail, per capita)}
    for r in data:
        q = str(r.get("quarter", "")).upper().lstrip("Q").strip()
        name = str(r.get("city") or "").strip()
        if not name or not r.get("calendaryear"): continue
        found.setdefault((name, str(r["calendaryear"])[:4]), {})[q] = (
            number(r.get("totalalloutletstaxabletransactions")),
            number(r.get("retailandfoodservicestaxabletransactions")), number(r.get("percapita")))
    annual = {}
    for key, q in found.items():
        parts = [q["A"]] if "A" in q else [q[n] for n in "1234" if n in q]
        if "A" not in q and len(parts) < 4: continue  # never show part of a year
        annual[key] = [None if any(p[i] is None for p in parts) else round(sum(p[i] for p in parts), 2) for i in range(3)]
    if not annual: raise RuntimeError(f"no full years found; fields: {sorted(data[0]) if data else 'no rows'}")
    # CDTFA lists San Francisco, a city and county, only as a county
    for (n, y) in list(annual):
        if n.upper() == "SAN FRANCISCO COUNTY": annual.setdefault(("San Francisco", y), annual[(n, y)])
    years = sorted({y for _, y in annual})
    counties = {n for n, _ in annual if n.upper().endswith(" COUNTY")}
    names = sorted({n for n, _ in annual} - counties)
    def series(i):
        return {city_name(n): [annual.get((n, y), [None]*3)[i] for y in years] for n in names}
    # California = the sum of the county totals, plus San Francisco if it has only a city row
    state = []
    for y in years:
        keys = [n for n in counties if (n, y) in annual]
        if not any("SAN FRANCISCO" in n.upper() for n in keys):
            keys += [n for n in names if n.upper() == "SAN FRANCISCO" and (n, y) in annual]
        both = []
        for i in (0, 1):
            vals = [annual[(n, y)][i] for n in keys]
            both.append(None if len(keys) != 58 or None in vals else round(sum(vals)))
        state.append(both)
    return {"labels": years, "cities": series(0), "retail": series(1), "percapita": series(2),
            "state": [s[0] for s in state], "stateretail": [s[1] for s in state]}

def distributions(data):
    city, state = {}, {}
    for r in data:
        year, amount = str(r.get("fiscalyearto") or "")[:4], number(r.get("revenuedistributed"))
        name, kind = str(r.get("jurisdiction") or "").strip(), str(r.get("jurisdictiontype") or "").lower()
        if not year or amount is None or not name or "total" in (name + kind).lower(): continue
        state[year] = state.get(year, 0) + amount
        short = city_name(name)
        if short.lower() == "san francisco" or ("city" in kind and "county" not in kind):
            city[(short, year)] = city.get((short, year), 0) + amount
    if not city: raise RuntimeError(f"no city rows found; fields: {sorted(data[0]) if data else 'no rows'}")
    years = sorted(state)
    return {"labels": years, "state": [round(state[y]) for y in years],
            "cities": {n: [city.get((n, y)) for y in years] for n in sorted({n for n, _ in city})}}

def main():
    try: old = json.load(open("salestax.json"))
    except (OSError, ValueError): old = {}
    new = {k: old[k] for k in ("sales", "dist") if k in old}
    for key, table, build in (("sales", "Taxable_Sales_by_City", taxable),
                              ("dist", "Local_Tax_Distributions_by_City_County", distributions)):
        try: new[key] = build(rows(table))
        except Exception as e:
            print(f"::warning::CDTFA {table} failed: {e!r}")
    if any(new.get(k) != old.get(k) for k in new):
        json.dump({"changed": datetime.now(timezone.utc).isoformat(), **new}, open("salestax.json", "w"))
        print("Sales tax: saved " + ", ".join(f"{k} to {v['labels'][-1]}" for k, v in new.items()))
    else:
        print("No new sales tax data")
