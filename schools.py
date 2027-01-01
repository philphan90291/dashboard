"""Graduation and chronic absenteeism rates by school district, from California School Dashboard data files."""
import csv, io, json, urllib.error, urllib.request
from datetime import date, datetime, timezone

BASE = "https://www3.cde.ca.gov/researchfiles/cadashboard/"
# 2020 and 2021 are left out: the state did not publish a normal Dashboard in those years.
MEASURES = {"grad": "graddownload{}.txt", "absent": "chronicdownload{}.txt"}

def rows(url):
    req = urllib.request.Request(url, headers={"User-Agent": "stats-dashboard"})
    with urllib.request.urlopen(req, timeout=300) as r:
        text = r.read().decode("utf-8-sig", errors="replace")
    table = csv.DictReader(io.StringIO(text), delimiter="\t", quoting=csv.QUOTE_NONE)
    table.fieldnames = [f.strip().lower() for f in table.fieldnames or []]
    if not {"rtype", "studentgroup", "currstatus", "districtname", "countyname"} <= set(table.fieldnames):
        raise RuntimeError(f"unexpected columns in {url}")
    return table

def number(s):
    try: return float(s)
    except (TypeError, ValueError): return None

def build(get=rows):
    years = [y for y in range(2018, date.today().year + 1) if y not in (2020, 2021)]
    found, places = set(), {}
    for key, pattern in MEASURES.items():
        for year in years:
            try:
                table = get(BASE + pattern.format(year))
            except urllib.error.HTTPError as e:
                if e.code == 404: continue  # not published yet
                raise
            for row in table:
                if row["studentgroup"] != "ALL" or row["rtype"] not in ("D", "X"): continue
                value = number(row["currstatus"])
                if value is None: continue
                name = "California" if row["rtype"] == "X" else f"{row['districtname'].strip()} ({row['countyname'].strip()} County)"
                places.setdefault(name, {}).setdefault(key, {})[year] = value
                found.add(year)
    if "California" not in places: raise RuntimeError("no statewide figures found")
    labels = list(range(2018, max(found) + 1))
    return {"labels": [str(y) for y in labels],
            "places": {n: {k: [v.get(k, {}).get(y) for y in labels] for k in MEASURES} for n, v in sorted(places.items())}}

def main():
    try: old = json.load(open("schools.json"))
    except (OSError, ValueError): old = {}
    new = build()
    if any(new[k] != old.get(k) for k in new):
        json.dump({"changed": datetime.now(timezone.utc).isoformat(), **new}, open("schools.json", "w"))
        print(f"Schools: {len(new['places'])} places through {new['labels'][-1]}")
    else:
        print("No new school data")
