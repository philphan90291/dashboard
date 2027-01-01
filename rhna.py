"""Homes permitted against state housing targets (6th cycle), from HCD on data.ca.gov."""
import json, urllib.parse, urllib.request
from datetime import datetime, timezone

API = "https://data.ca.gov/api/3/action/"
LEVELS = ("VLI", "LI", "MOD", "ABOVE MOD")  # very low, low, moderate, above moderate income

def call(action, **params):
    req = urllib.request.Request(API + action + "?" + urllib.parse.urlencode(params), headers={"User-Agent": "stats-dashboard"})
    with urllib.request.urlopen(req, timeout=180) as r:
        return json.load(r)["result"]

def number(s):
    try: return float(str(s).replace(",", ""))
    except ValueError: return None

def build(get=call):
    files = [r for r in get("package_show", id="rhna-progress-report")["resources"]
             if "6th" in r["name"] and "dictionary" not in r["name"].lower()]
    if not files: raise RuntimeError("no 6th cycle file listed")
    rows = get("datastore_search", resource_id=files[0]["id"], limit=5000)["records"]
    places = {}
    for row in rows:
        row = {" ".join(str(k).split()).upper(): v for k, v in row.items()}
        name = str(row.get("JURISDICTION") or "").strip()
        pairs = [[number(row.get(f"{l} UNITS")), number(row.get(f"RHNA {l}"))] for l in LEVELS]
        if not name or any(t is None for _, t in pairs): continue
        places[name.title()] = {"period": str(row.get("PLANNING PERIOD") or ""), "levels": [[u or 0, t] for u, t in pairs]}
    if len(places) < 300: raise RuntimeError(f"only {len(places)} places read; columns: {list(rows[0]) if rows else 'none'}")
    return {"places": dict(sorted(places.items()))}

def main():
    try: old = json.load(open("rhna.json"))
    except (OSError, ValueError): old = {}
    new = build()
    if new["places"] != old.get("places"):
        json.dump({"changed": datetime.now(timezone.utc).isoformat(), **new}, open("rhna.json", "w"))
        print(f"Housing targets: {len(new['places'])} places")
    else:
        print("No new housing target data")
