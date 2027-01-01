"""Reported crime from the FBI Crime Data Explorer, for California and big Bay Area cities."""
import json, os, time, urllib.request, urllib.error
from datetime import date

BASE = "https://api.usa.gov/crime/fbi/cde"
CITIES = ["San Jose", "San Francisco", "Oakland", "Fremont", "Santa Rosa", "Hayward",
          "Sunnyvale", "Concord", "Santa Clara", "Vallejo"]
OFFENSES = {"V": "Violent crime", "P": "Property crime", "HOM": "Homicide", "RPE": "Rape",
            "ROB": "Robbery", "ASS": "Aggravated assault", "BUR": "Burglary",
            "LAR": "Larceny theft", "MVT": "Motor vehicle theft"}
START = 2015

def get(path):
    req = urllib.request.Request(BASE + path, headers={  # key goes in a header, never the address
        "X-Api-Key": os.environ["FBI_KEY"], "User-Agent": "stats-dashboard"})
    for wait in (5, 15, 30, 60, None):  # the FBI's server is often briefly unavailable
        try:
            with urllib.request.urlopen(req, timeout=120) as r:
                return json.load(r)
        except (urllib.error.URLError, TimeoutError) as e:
            code = getattr(e, "code", None)
            if wait is None or (code and code < 500 and code != 429):
                raise RuntimeError(f"{e} at {path.split('?')[0]}") from None
            time.sleep(wait)

def agencies():
    """Police department codes, looked up by name."""
    reply = get("/agency/byStateAbbr/CA")
    everyone = [a for group in reply.values() for a in group] if isinstance(reply, dict) else reply
    by_name = {a["agency_name"]: a["ori"] for a in everyone}
    found = {c: by_name[c + " Police Department"] for c in CITIES if c + " Police Department" in by_name}
    if not found: raise RuntimeError("No Bay Area police departments in the FBI list")
    return found

def months(block):
    """{'01-2024': 5} becomes {'2024-01': 5}."""
    return {f"{k[3:]}-{k[:2]}": v for k, v in (block or {}).items() if v is not None}

def series(reply, kind, ending):
    for name, values in reply["offenses"].get(kind, {}).items():
        if name.endswith(ending): return name, months(values)
    return None, {}

def main():
    if not os.environ.get("FBI_KEY"):
        print("::warning::Crime skipped: add the FBI_KEY secret and its line in update.yml"); return
    today = date.today()
    last = today.year - (1 if today.month >= 9 else 2)  # the FBI publishes a full year by autumn
    span = f"?from=01-{START}&to=12-{last}"
    places = agencies()
    raw = {}  # offense -> area -> {"rate": {month: v}, "count": {month: v}}
    for code in OFFENSES:
        area_data = raw[code] = {}
        state = get(f"/summarized/state/CA/{code}{span}")
        for label, name in (("California", "California Offenses"), ("United States", "United States Offenses")):
            area_data[label] = {"rate": series(state, "rates", name)[1],
                                "count": series(state, "actuals", name)[1]}
        for city, ori in places.items():
            reply = get(f"/summarized/agency/{ori}/{code}{span}")
            label, rate = series(reply, "rates", "Police Department Offenses")
            count = months(reply["offenses"].get("actuals", {}).get(label))
            area_data[city] = {"rate": rate, "count": count}
    # A big city with no violent or no property crime in a month did not report that month.
    silent = {city: {m for code in ("V", "P") for m, v in raw[code][city]["count"].items() if not v}
              for city in places}
    years = [str(y) for y in range(START, last + 1)]
    out = {"years": years, "offenses": OFFENSES, "data": {}}
    for code, areas in raw.items():
        out["data"][code] = {}
        for area, kinds in areas.items():
            entry = out["data"][code][area] = {}
            for kind, values in kinds.items():
                good = {m: v for m, v in values.items() if m not in silent.get(area, ())}
                totals = []
                for y in years:  # only whole years are added up
                    got = [good[k] for k in (f"{y}-{n:02d}" for n in range(1, 13)) if k in good]
                    totals.append(round(sum(got), 1) if len(got) == 12 else None)
                entry[kind] = totals
    for areas in out["data"].values():  # many agencies missed 2021, so the state count is partial
        if "2021" in years: areas["California"]["count"][years.index("2021")] = None
    if not any(v is not None for a in out["data"]["V"].values() for v in a["rate"]):
        raise RuntimeError("The FBI replies held no complete years")
    try: old = json.load(open("crime.json"))
    except (OSError, ValueError): old = None
    if out != old:
        json.dump(out, open("crime.json", "w"), separators=(",", ":"))
    print(f"Crime: {len(places)} cities saved")
