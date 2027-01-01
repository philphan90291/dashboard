"""Santa Clara County Medical Examiner-Coroner records (county open data, s3fb-yrjp).
Only monthly totals are saved or published: no individual records, places or personal details."""
import json
from sjpd import NOW, fetch, save, day

URL = "https://data.sccgov.org/resource/s3fb-yrjp.json?$limit=50000&$order=:id&$offset="

def find(keys, *parts):
    return next((k for k in sorted(keys, key=len) if all(p in k.lower() for p in parts)), None)

def parse(rows):
    keys = set().union(*rows) if rows else set()
    date = find(keys, "death", "date") or find(keys, "date")
    manner, cause = find(keys, "manner"), find(keys, "cause")
    if not (date and manner and cause): raise RuntimeError(f"columns not found among {sorted(keys)}")
    months = {}
    for r in rows:
        m = day(r.get(date))
        if not m or not "2018-01" <= m <= NOW.strftime("%Y-%m"): continue
        kind = " ".join((r.get(manner) or "").split()).capitalize() or "Not yet determined"
        names = ["All records", f"Manner: {kind}"]
        text = (r.get(cause) or "").lower()
        names += [f"Cause of death mentions {drug}" for drug in ("fentanyl", "methamphetamine") if drug in text]
        t = months.setdefault(m, {})
        for n in names: t[n] = t.get(n, 0) + 1
    labels = sorted(months)
    if not labels: raise RuntimeError(f"no rows matched; columns {sorted(keys)}")
    if (NOW.year - int(labels[-1][:4])) * 12 + NOW.month - int(labels[-1][5:]) > 3:
        raise RuntimeError(f"source looks stale: latest month {labels[-1]}")
    totals = {}
    for m in labels:
        for k, v in months[m].items(): totals[k] = totals.get(k, 0) + v
    return {"labels": labels, "offenses": {k: [months[m].get(k, 0) for m in labels] for k in sorted(totals, key=lambda k: -totals[k])}}

SETS = {"mec.json": "s3fb-yrjp", "unhoused.json": "kemd-3zbq"}  # all records, then unhoused people

def read(dataset):
    rows = []
    while True:
        page = json.loads(fetch(URL.replace("s3fb-yrjp", dataset) + str(len(rows))))
        rows += page
        if len(page) < 50000: return rows

def main():
    for path, dataset in SETS.items():
        try: save(path, parse(read(dataset)))
        except Exception as e: print(f"::warning::{path} failed: {e!r}")
