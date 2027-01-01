"""Homelessness measures by Continuum of Care from the California Interagency Council on Homelessness (data.ca.gov)."""
import json, re, urllib.parse, urllib.request
from datetime import datetime, timezone

API = "https://data.ca.gov/api/3/action/"
PACKAGE = "ca-system-performance-measures-statewide-and-by-coc"

def call(action, **params):
    req = urllib.request.Request(API + action + "?" + urllib.parse.urlencode(params), headers={"User-Agent": "stats-dashboard"})
    with urllib.request.urlopen(req, timeout=180) as r:
        return json.load(r)["result"]

def number(s):
    try: return float(str(s).replace(",", "").strip().rstrip("%"))
    except ValueError: return None

def build(get=call):
    files = [r for r in get("package_show", id=PACKAGE)["resources"] if "dictionary" not in r["name"].lower()]
    if not files: raise RuntimeError("no data file listed")
    rows = get("datastore_search", resource_id=files[0]["id"], limit=10000)["records"]
    years, data = set(), {}
    for row in rows:
        row = {str(k).strip(): v for k, v in row.items()}
        place, metric = str(row.get("Location") or "").strip(), str(row.get("Metric") or "").strip()
        if not place or not metric: continue
        for col, value in row.items():
            m = re.fullmatch(r"Jan (\d{4}) - Dec \1", col)
            if m and number(value) is not None:
                years.add(int(m[1]))
                data.setdefault(metric, {}).setdefault(place, {})[int(m[1])] = number(value)
    if not data: raise RuntimeError(f"unexpected columns: {list(rows[0]) if rows else 'no rows'}")
    labels = list(range(min(years), max(years) + 1))
    return {"labels": [str(y) for y in labels],
            "metrics": {m: {p: [v.get(y) for y in labels] for p, v in sorted(places.items())} for m, places in data.items()}}

def main():
    try: old = json.load(open("homeless.json"))
    except (OSError, ValueError): old = {}
    new = build()
    if any(new[k] != old.get(k) for k in new):
        json.dump({"changed": datetime.now(timezone.utc).isoformat(), **new}, open("homeless.json", "w"))
        print(f"Homelessness: {len(new['metrics'])} measures through {new['labels'][-1]}")
    else:
        print("No new homelessness data")
