"""San Jose building permits from the city's open data portal. The city's files are snapshots, so every permit seen is saved."""
import csv, io, json, re, urllib.error, urllib.request, urllib.robotparser
from datetime import datetime, timedelta, timezone

csv.field_size_limit(10**9)
BASE = "https://data.sanjoseca.gov/dataset/"
FILES = {  # read in this order, so that "expired" has the last word
    "active": "fd9ceb0c-75e0-402e-9fe3-3f6e04f2c23f/resource/761b7ae8-3be1-4ad6-923d-c7af6404a904/download/buildingpermitsactive.csv",
    "inspection": "ca355e55-c651-4e00-9bde-2c014f229486/resource/89ccdad9-7309-4826-a5f3-2fcf1fcb20fa/download/buildingpermitsunderinspection.csv",
    "last30": "2723cdec-a639-4b63-bded-175338c45473/resource/045b3678-e923-4002-b696-300955bc6d06/download/buildingpermits30.csv",
    "expired": "3b40d486-bd19-44c5-b854-5f0638c2afc3/resource/df4b8461-0c7a-4d16-b85d-ff7f71c5fed5/download/buildingpermitsexpired.csv",
}
BIG = 5_000_000  # only projects this large are listed one by one

def download(url):
    with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "stats-dashboard"}), timeout=600) as r:
        return r.read()

def allowed(url):
    """Respect the city's robots.txt. A missing file means no restrictions."""
    try: text = download("https://data.sanjoseca.gov/robots.txt").decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        if e.code == 404: return True
        raise
    rules = urllib.robotparser.RobotFileParser(); rules.parse(text.splitlines())
    return rules.can_fetch("stats-dashboard", url)

def amount(s):
    try: return float(re.sub(r"[^0-9.\-]", "", s or ""))
    except ValueError: return 0

def day(s):
    s = (s or "").strip()
    if m := re.match(r"(\d{4})-(\d\d)-(\d\d)", s): return f"{m[1]}-{m[2]}-{m[3]}"
    if m := re.match(r"(\d\d?)/(\d\d?)/(\d{4})", s): return f"{m[3]}-{int(m[1]):02d}-{int(m[2]):02d}"

def load(path):
    try: return json.load(open(path))
    except (OSError, ValueError): return {}

def collect(saved):
    columns = {}
    for name, path in FILES.items():
        url = BASE + path
        if not allowed(url): raise RuntimeError("the city's robots.txt does not allow this download")
        reader = csv.DictReader(io.StringIO(download(url).decode("utf-8-sig", "replace")))
        columns[name] = reader.fieldnames
        for raw in reader:
            r = {re.sub(r"[^A-Z]", "", (k or "").upper()): (v or "") for k, v in raw.items()}
            key, issued = r.get("FOLDERRSN") or r.get("FOLDERNUMBER"), day(r.get("ISSUEDATE"))
            if not key or not issued or issued < "2019": continue
            value = round(amount(r.get("PERMITVALUATION")))
            row = [issued, int(amount(r.get("DWELLINGUNITS"))), value, round(amount(r.get("SQUAREFOOTAGE"))), int(name == "expired")]
            if value >= BIG:
                row += [" ".join(r.get("FOLDERNAME", "").split())[:90], " ".join(r.get("WORKDESCRIPTION", "").split())[:90]]
            saved[key] = row
    return columns

def summarize(saved, since, today):
    months = {}
    for issued, units, value, sqft, expired, *_ in saved.values():
        if expired: continue
        t = months.setdefault(issued[:7], [0, 0, 0, 0])
        for i, v in enumerate((1, units, value, sqft)): t[i] += max(v, 0)  # a negative unit count is a data-entry correction, not homes
    labels = sorted(m for m in months if m <= today[:7])
    cutoff = (datetime.fromisoformat(today) - timedelta(days=365)).strftime("%Y-%m-%d")
    big = sorted((r for r in saved.values() if len(r) > 5 and not r[4] and r[0] >= cutoff), key=lambda r: -r[2])[:30]
    return {"since": since, "labels": labels,
            "measures": ["Permits issued", "Dwelling units listed", "Construction value", "Square feet"],
            "values": [[months[m][i] for m in labels] for i in range(4)],
            "big": [[r[0], r[5], r[6], r[1], r[2]] for r in big]}

def main():
    now = datetime.now(timezone.utc); today = now.strftime("%Y-%m-%d")
    store = load("permits_store.json")
    saved, since = store.get("permits", {}), store.get("since", today[:7])
    before = json.dumps(saved, sort_keys=True)
    columns = collect(saved)
    newest = max((r[0] for r in saved.values()), default="")
    if newest < (now - timedelta(days=60)).strftime("%Y-%m-%d"):
        raise RuntimeError(f"no recent permits (newest {newest or 'none'}); columns: {columns}")
    if json.dumps(saved, sort_keys=True) != before:
        json.dump({"since": since, "permits": saved}, open("permits_store.json", "w"), separators=(",", ":"))
    out, old = summarize(saved, since, today), load("permits.json")
    if any(out[k] != old.get(k) for k in out):
        json.dump({"changed": now.isoformat(), **out}, open("permits.json", "w"), separators=(",", ":"))
        print(f"permits.json: {len(saved)} permits saved, newest {newest}")
