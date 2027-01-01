"""Governmental-fund revenue and spending for California cities, from the State Controller's open data."""
import json, re, time, urllib.parse, urllib.request, urllib.error
from datetime import datetime, timezone

BASE = "https://bythenumbers.sco.ca.gov/resource/"
SETS = {"revenue": "rrtv-rsj9", "spending": "ju3w-4gxp"}
# Funds that run like businesses or hold other people's money are not governmental funds
NOT_GOVERNMENTAL = re.compile("enterprise|internal service|conduit|fiduciary", re.I)
# SCO's published governmental-fund revenues for 2022-23, used to check our adding up
PUBLISHED = {"San Jose": 2175774935, "Oakland": 1555896000, "San Francisco": 8673708432}

def fetch(resource, params):
    url = BASE + resource + ".json?" + urllib.parse.urlencode(params)
    req = urllib.request.Request(url, headers={"User-Agent": "stats-dashboard"})
    for wait in (10, 30, 60, None):
        try:
            with urllib.request.urlopen(req, timeout=300) as r:
                return json.load(r)
        except (urllib.error.URLError, TimeoutError) as e:
            code = getattr(e, "code", None)
            if wait is None or (code and code < 500 and code != 429):
                detail = e.read()[:300] if hasattr(e, "read") else ""
                raise RuntimeError(f"{e} {detail} at {resource}") from None
            time.sleep(wait)

def grouped(resource):
    def pages(value):
        out = []
        while True:
            page = fetch(resource, {
                "$select": f"entity_name,fiscal_year,category,sum({value}) AS total,max(estimated_population) AS people",
                "$group": "entity_name,fiscal_year,category", "$order": "entity_name,fiscal_year,category",
                "$limit": 50000, "$offset": len(out)})
            out += page
            if len(page) < 50000: return out
    try: return pages("value")
    except RuntimeError as e:
        if "400" not in str(e): raise
        return pages("value::number")  # in case the amounts are stored as text

def build(rows):
    money, people, categories = {}, {}, {}
    for r in rows:
        name, year, cat = r["entity_name"].strip(), str(r["fiscal_year"])[:4], r.get("category") or ""
        amount = float(r.get("total") or 0)
        kept = not NOT_GOVERNMENTAL.search(cat)
        if year == "2023" and name in PUBLISHED: categories.setdefault(name, {})[cat] = round(amount)
        if r.get("people"): people[(name, year)] = float(r["people"])
        if kept: money[(name, year)] = money.get((name, year), 0) + amount
    if not money: raise RuntimeError("no rows found")
    years = sorted({y for _, y in money})
    names = sorted({n for n, _ in money})
    def state(y):
        reported = [n for n in names if money.get((n, y)) and people.get((n, y))]
        return (round(sum(money[(n, y)] for n in reported)),
                round(sum(money[(n, y)] for n in reported) / sum(people[(n, y)] for n in reported)), len(reported))
    states = [state(y) for y in years]
    return {"labels": years,
            "cities": {n: [round(money[(n, y)]) if money.get((n, y)) else None for y in years] for n in names},
            "percapita": {n: [round(money[(n, y)] / people[(n, y)]) if money.get((n, y)) and people.get((n, y)) else None
                              for y in years] for n in names},
            "statepercapita": [s[1] for s in states], "reporting": [s[2] for s in states],
            "categories2023": categories}

def main():
    try: old = json.load(open("cityfunds.json"))
    except (OSError, ValueError): old = {}
    new = {k: old[k] for k in SETS if k in old}
    for key, resource in SETS.items():
        try: new[key] = build(grouped(resource))
        except Exception as e:
            print(f"::warning::State Controller city {key} failed: {e!r}")
    rev = new.get("revenue")
    if rev and "2023" in rev["labels"]:
        i = rev["labels"].index("2023")
        for city, published in PUBLISHED.items():
            ours = (rev["cities"].get(city) or {i: None})[i]
            if not ours or abs(ours / published - 1) > 0.01:
                print(f"::warning::City funds check: {city} 2022-23 adds to {ours}, the Controller published {published}")
    if any(new.get(k) != old.get(k) for k in new):
        json.dump({"changed": datetime.now(timezone.utc).isoformat(), **new}, open("cityfunds.json", "w"))
        print("City funds: saved " + ", ".join(f"{k} to {v['labels'][-1]}" for k, v in new.items()))
    else:
        print("No new city funds data")
