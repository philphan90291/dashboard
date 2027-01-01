"""Santa Clara County Sheriff's Office incidents (county open data, n9u6-aijz). Dispatch records, not confirmed crimes."""
import json, urllib.parse
from sjpd import NOW, fetch, save

def parse(rows):
    months = {}
    for r in rows:
        m, n = r["month"][:7], int(r["n"])
        t = months.setdefault(m, {})
        kind = " ".join((r.get("parent_incident_type") or "Not stated").split())
        for k in ("All incidents", kind): t[k] = t.get(k, 0) + n
    labels = sorted(m for m in months if "2019-01" <= m <= NOW.strftime("%Y-%m"))
    if not labels: raise RuntimeError("no rows matched")
    if (NOW.year - int(labels[-1][:4])) * 12 + NOW.month - int(labels[-1][5:]) > 3:
        raise RuntimeError(f"source looks stale: latest month {labels[-1]}")
    totals = {}
    for m in labels:
        for k, v in months[m].items(): totals[k] = totals.get(k, 0) + v
    return {"labels": labels, "offenses": {k: [months[m].get(k, 0) for m in labels] for k in sorted(totals, key=lambda k: -totals[k])}}

def main():
    q = urllib.parse.urlencode({"$select": "date_trunc_ym(incident_datetime) as month, parent_incident_type, count(*) as n",
                                "$where": "incident_datetime >= '2019-01-01'", "$group": "month, parent_incident_type", "$limit": 50000})
    save("sheriff.json", parse(json.loads(fetch("https://data.sccgov.org/resource/n9u6-aijz.json?" + q))))
