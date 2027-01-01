"""Governmental-fund revenue and spending for California cities and counties, from the State Controller's open data."""
import json, re, time, urllib.parse, urllib.request, urllib.error
from datetime import date, datetime, timezone

BASE = "https://bythenumbers.sco.ca.gov/resource/"
SETS = {"cityfunds": {"revenue": "rrtv-rsj9", "spending": "ju3w-4gxp"},
        "countyfunds": {"revenue": "emxv-k8xv", "spending": "uctr-c2j8"}}
COUNTIES = ("Santa Clara", "Alameda", "San Mateo")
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

def number(v):  # some cells hold the word NULL
    try: return float(str(v).replace(",", "").replace("$", ""))
    except ValueError: return None

def columns(resource):
    """The amount and population columns are not named the same in every file, so look."""
    keys = sorted({k for row in fetch(resource, {"$limit": 50}) for k in row})
    def pick(*words):
        for word in words:
            for k in sorted(keys, key=len):
                if word in k: return k
        raise RuntimeError(f"no {words[0]} column; columns are {keys}")
    return pick("value", "amount", "total", "revenue", "expenditure"), pick("population")

def grouped(resource):
    """Totals by place, year and fund. One year per request, because all years at once is a very big question."""
    # the columns may be stored as numbers or as text, so try each way of asking
    amount, population = columns(resource)
    ways, out = [(w + extra, v) for w in ("fiscal_year={}", "fiscal_year='{}'")
                 for v, extra in ((amount, ""), (amount + "::number", ""), (amount + "::number", f" AND {amount} != 'NULL'"))], []
    for year in range(2003, date.today().year + 1):
        for i, (where, value) in enumerate(ways):
            try:
                page = fetch(resource, {
                    "$select": f"entity_name,fiscal_year,category,sum({value}) AS total,max({population}) AS people",
                    "$where": where.format(year), "$group": "entity_name,fiscal_year,category", "$limit": 50000})
                break
            except RuntimeError as e:
                if "400" not in str(e) or i == len(ways) - 1: raise
        if page: ways = [(where, value)]
        if len(page) == 50000: raise RuntimeError(f"{resource}: too many rows for {year}")
        out += page
    return out

def build(rows, watch):
    money, people, categories = {}, {}, {}
    for r in rows:
        name, year, cat = re.sub(r"\s+County$", "", r["entity_name"].strip()), str(r["fiscal_year"])[:4], r.get("category") or ""
        amount = number(r.get("total")) or 0
        kept = not NOT_GOVERNMENTAL.search(cat)
        if year == "2023" and name in watch: categories.setdefault(name, {})[cat] = round(amount)
        if number(r.get("people")): people[(name, year)] = number(r["people"])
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

def update(file, datasets, watch):
    try: old = json.load(open(file + ".json"))
    except (OSError, ValueError): old = {}
    new = {k: old[k] for k in datasets if k in old}
    problems = {}
    for key, resource in datasets.items():
        try: new[key] = build(grouped(resource), watch)
        except Exception as e:
            problems[key] = repr(e)[:600]  # saved too, so the reason can be read from the file
            print(f"::warning::State Controller {file} {key} failed: {e!r}")
    if problems: new["problems"] = problems
    rev = new.get("revenue")
    if file == "cityfunds" and rev and "2023" in rev["labels"]:
        i = rev["labels"].index("2023")
        for city, published in PUBLISHED.items():
            ours = (rev["cities"].get(city) or {i: None})[i]
            if not ours or abs(ours / published - 1) > 0.01:
                print(f"::warning::City funds check: {city} 2022-23 adds to {ours}, the Controller published {published}")
    if any(new.get(k) != old.get(k) for k in new):
        json.dump({"changed": datetime.now(timezone.utc).isoformat(), **new}, open(file + ".json", "w"))
        print(f"{file}: saved " + ", ".join(f"{k} to {new[k]['labels'][-1]}" for k in datasets if k in new))
    else:
        print(f"{file}: no new data")

def main():
    for file, datasets in SETS.items():
        update(file, datasets, PUBLISHED if file == "cityfunds" else COUNTIES)
