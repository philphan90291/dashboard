"""EDD WARN layoff notices, from the spreadsheet EDD refreshes on Tuesdays and Thursdays."""
import io, json, re, urllib.request, zipfile
import xml.etree.ElementTree as ET
from datetime import date, datetime, timedelta, timezone

URL = "https://edd.ca.gov/siteassets/files/jobs_and_training/warn/warn_report1.xlsx"
NS = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
REL = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id"

def sheets(blob):
    """Each worksheet as (name, rows of cell text), using only the standard library."""
    z = zipfile.ZipFile(io.BytesIO(blob))
    read = lambda name: ET.fromstring(z.read(name))
    text = []
    if "xl/sharedStrings.xml" in z.namelist():
        text = ["".join(t.text or "" for t in si.iter(NS + "t")) for si in read("xl/sharedStrings.xml")]
    targets = {r.get("Id"): r.get("Target") for r in read("xl/_rels/workbook.xml.rels")}
    for sheet in read("xl/workbook.xml").iter(NS + "sheet"):
        path = targets[sheet.get(REL)].lstrip("/")
        rows = []
        for row in read(path if path.startswith("xl/") else "xl/" + path).iter(NS + "row"):
            cells = {}
            for c in row.iter(NS + "c"):
                col = 0
                for ch in re.match(r"[A-Z]+", c.get("r")).group():
                    col = col * 26 + ord(ch) - 64
                v = c.find(NS + "v")
                if c.get("t") == "s": value = text[int(v.text)]
                elif c.get("t") == "inlineStr": value = "".join(t.text or "" for t in c.iter(NS + "t"))
                else: value = v.text if v is not None else ""
                cells[col] = value or ""
            rows.append([cells.get(i, "") for i in range(1, max(cells, default=0) + 1)])
        yield sheet.get("name"), rows

def day(v):
    v = str(v).strip()
    if re.fullmatch(r"\d{5}(\.\d+)?", v):  # Excel stores dates as day numbers
        return (date(1899, 12, 30) + timedelta(days=int(float(v)))).isoformat()
    try: return datetime.strptime(v, "%m/%d/%Y").date().isoformat()
    except ValueError: return None

def city_of(address):
    last = re.split(r"\s{2,}|\n|,", re.sub(r"\s+(CA\s+\d{5}(-\d{4})?)\s*$", r" \1", address.strip()))[-1]
    m = re.match(r"(.+?)\s+CA\s+\d{5}", last.strip())
    city = m.group(1).strip() if m else ""
    return "" if any(c.isdigit() for c in city) else city  # a street, not a city

def parse(blob):
    wanted = {"county": "county", "notice": "notice date", "received": "received", "effective": "effective",
              "company": "company", "kind": "closure", "workers": "employees", "address": "address"}
    for name, rows in sorted(sheets(blob), key=lambda s: "detail" not in s[0].lower()):
        for top, row in enumerate(rows[:30]):
            head = [" ".join(c.lower().split()) for c in row]
            col = {k: next((i for i, h in enumerate(head) if word in h), None) for k, word in wanted.items()}
            if None in (col["company"], col["workers"], col["received"]): continue
            out = []
            for r in rows[top + 1:]:
                get = lambda k: str(r[col[k]]).strip() if col[k] is not None and col[k] < len(r) else ""
                received = day(get("received"))
                if not get("company") or not received: continue
                try: workers = int(float(get("workers").replace(",", "")))
                except ValueError: workers = None
                out.append({"company": " ".join(get("company").split()),
                            "county": re.sub(r"\s+(County|Parish)$", "", get("county")),
                            "city": city_of(get("address")), "address": " ".join(get("address").split()),
                            "notice": day(get("notice")), "received": received, "effective": day(get("effective")),
                            "kind": " ".join(get("kind").split()), "workers": workers})
            if out: return out
    raise RuntimeError("No notices found in the EDD spreadsheet; its layout may have changed")

def main():
    try: old = json.load(open("warn.json"))["notices"]
    except (OSError, ValueError, KeyError): old = []
    req = urllib.request.Request(URL, headers={"User-Agent": "Mozilla/5.0 stats-dashboard"})
    with urllib.request.urlopen(req, timeout=180) as r:
        new = parse(r.read())
    # The spreadsheet covers only the current period. Keep older notices after it rolls over.
    start = min(n["received"] for n in new)
    notices = [n for n in old if n["received"] < start] + new
    notices.sort(key=lambda n: (n["received"], n["company"]), reverse=True)
    if notices != old:
        json.dump({"changed": datetime.now(timezone.utc).isoformat(), "notices": notices},
                  open("warn.json", "w"), separators=(",", ":"))
        print(f"WARN: {len(notices)} notices from {notices[-1]['received']} to {notices[0]['received']}")
    else:
        print("No new WARN notices")
