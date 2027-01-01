"""City and county employee pay, from the State Controller's raw export files (positions only, no names)."""
import csv, io, json, statistics, urllib.request, urllib.error, zipfile
from datetime import datetime, timezone

URLS = ["https://publicpay.ca.gov/Reports/RawExport.aspx?file={}", "https://gcc.sco.ca.gov/Reports/RawExport.aspx?file={}"]
FIRST_YEAR = 2019
debug = {}

def download(file):
    error = None
    for url in URLS:
        req = urllib.request.Request(url.format(file), headers={"User-Agent": "stats-dashboard"})
        try:
            with urllib.request.urlopen(req, timeout=300) as r:
                blob = r.read()
        except urllib.error.URLError as e:
            error = e; continue
        if blob[:2] == b"PK": return blob
        debug[file] = blob[:300].decode("latin-1")
        error = RuntimeError("not a zip file")
    raise error

def amount(v):
    try: return float((v or "0").replace(",", ""))
    except ValueError: return 0.0

def summarize(blob, suffix):
    """{employer: [positions, total wages, median wage, overtime, benefits, top ten positions]}"""
    z = zipfile.ZipFile(io.BytesIO(blob))
    with z.open(z.namelist()[0]) as f:
        lines = io.TextIOWrapper(f, encoding="latin-1", newline="")
        for _ in range(30):  # a few lines of disclaimer come before the column names
            head = next(csv.reader([next(lines)]), [])
            if "EmployerName" in head: break
        else: raise RuntimeError("column names not found")
        need = {"EmployerName", "Position", "DepartmentOrSubdivision", "TotalWages", "OvertimePay", "TotalRetirementAndHealthContribution"}
        if not need <= set(head): raise RuntimeError(f"unexpected columns: {head}")
        found = {}
        for r in csv.DictReader(lines, fieldnames=head):
            name, wage = (r["EmployerName"] or "").strip(), amount(r["TotalWages"])
            if not name or wage <= 0: continue
            e = found.setdefault(name, {"wages": [], "ot": 0, "ben": 0, "top": []})
            benefits = amount(r["TotalRetirementAndHealthContribution"])
            e["wages"].append(wage); e["ot"] += amount(r["OvertimePay"]); e["ben"] += benefits
            e["top"].append((round(wage), r["Position"], r["DepartmentOrSubdivision"], round(amount(r["OvertimePay"])), round(benefits)))
            if len(e["top"]) > 200: e["top"] = sorted(e["top"], reverse=True)[:10]
    if not found: raise RuntimeError("no wages found")
    return {name + (suffix if not name.endswith(suffix) else ""):
            [len(e["wages"]), round(sum(e["wages"])), round(statistics.median(e["wages"])), round(e["ot"]), round(e["ben"]), sorted(e["top"], reverse=True)[:10]]
            for name, e in found.items()}

def main():
    try: old = json.load(open("pay.json"))
    except (OSError, ValueError): old = {}
    years = json.loads(json.dumps(old.get("years", {})))
    top = dict(old.get("top", {}))
    now = datetime.now()
    for year in range(FIRST_YEAR, now.year):
        for kind, suffix in (("City", ""), ("County", " County")):
            key = f"{year} {kind}"
            # the last two years can still be revised, so they are read again on Mondays
            if key in old.get("read", []) and not (year >= now.year - 2 and now.weekday() == 0): continue
            try:
                rows = summarize(download(f"{year}_{kind}.zip"), suffix)
                for name, v in rows.items():
                    years.setdefault(str(year), {})[name] = v[:5]
                    if year >= int(top.get(name, [0])[0]): top[name] = [year, v[5]]
                old.setdefault("read", []).append(key)
            except Exception as e:
                debug[key] = repr(e)
                print(f"::warning::Pay {key} failed: {e!r}")
    new = {"years": years, "top": top, "read": sorted(set(old.get("read", [])))}
    if years and any(json.loads(json.dumps(new[k])) != old.get(k) for k in ("years", "top")):
        json.dump({"changed": datetime.now(timezone.utc).isoformat(), **new}, open("pay.json", "w"), separators=(",", ":"))
        print("pay.json saved")
    try: same = json.load(open("pay_debug.json")) == debug
    except (OSError, ValueError): same = False
    if not same: json.dump(debug, open("pay_debug.json", "w"), indent=1)
