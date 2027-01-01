"""Election results (Secretary of State), state legislators (Assembly, Senate) and federal campaign money (FEC)."""
import csv, io, json, re, urllib.request, zipfile
from datetime import datetime, timezone
from html.parser import HTMLParser
from more import sheets

debug = {}

def download(url):
    req = urllib.request.Request(url, headers={"User-Agent": "stats-dashboard"})
    with urllib.request.urlopen(req, timeout=180) as r:
        return r.read()

def number(s):
    try: return int(float(str(s).replace(",", "")))
    except ValueError: return 0

# ---- elections
def parse_votes(books, contests, fallback):
    for rows in books:
        for i, row in enumerate(rows[:15]):
            head = [re.sub(r"[^a-z]", "", c.lower()) for c in row]
            def col(*words, skip=("flag", "id", "code", "percent")):
                for k, h in enumerate(head):
                    if any(w in h for w in words) and not any(s in h.replace("candidate", "cand") for s in skip): return k
            county, name, votes = col("county"), col("candidatename", "candidate"), col("votetotal", "votes")
            contest, party = col("contestname", "contest", "measure"), col("party")
            yes, no = col("yesvote", "yescount", "votesyes"), col("novote", "nocount", "votesno")
            if county is None or not (yes is not None and no is not None or name is not None and votes is not None): continue
            for r in rows[i + 1:]:
                r = r + [""] * (len(head) - len(r))
                place = re.sub(r"\s+county$", "", r[county].strip(), flags=re.I)
                if not place or re.search(r"total|percent", place, re.I): continue
                title = r[contest].strip() if contest is not None else fallback
                if not title: continue
                if yes is not None and no is not None: pairs = [("Yes", "", r[yes]), ("No", "", r[no])]
                else: pairs = [(r[name].strip(), r[party].strip() if party is not None else "", r[votes])]
                for who, p, v in pairs:
                    if who: contests.setdefault(title, {}).setdefault((who, p), {})[place] = number(v)
            break

def elections():
    year = datetime.now().year
    year -= year % 2
    for y in (year, year - 2):
        base = f"https://elections.cdn.sos.ca.gov/statewide-elections/{y}-general/sov/"
        contests = {}
        for file, label in (("csv-voter-nominated.xlsx", "Candidate races"), ("csv-ballot-measures.xlsx", "Ballot measures")):
            try:
                books = sheets(download(base + file))
                debug[file] = [rows[:6] for rows in books[:3]]
                parse_votes(books, contests, label)
            except Exception as e:
                debug[file + " error"] = repr(e)
        if contests:
            counties = sorted({c for cands in contests.values() for v in cands.values() for c in v})
            out = {t: sorted(([who, p, {counties.index(c): n for c, n in v.items()}] for (who, p), v in cands.items()),
                             key=lambda x: -sum(x[2].values())) for t, cands in contests.items()}
            return {"year": y, "counties": counties, "contests": out}
    raise RuntimeError("no election results could be read")

# ---- state legislators
class Page(HTMLParser):
    """Visible text lines and table rows of a web page."""
    def __init__(self):
        super().__init__()
        self.lines, self.rows, self.row, self.cell, self.skip = [], [], None, None, 0
    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style"): self.skip += 1
        elif tag == "tr": self.row = []
        elif tag in ("td", "th") and self.row is not None: self.cell = []
    def handle_endtag(self, tag):
        if tag in ("script", "style"): self.skip -= 1
        elif tag in ("td", "th") and self.cell is not None:
            self.row.append(" ".join(self.cell)); self.cell = None
        elif tag == "tr" and self.row is not None:
            self.rows.append(self.row); self.row = None
    def handle_data(self, data):
        text = " ".join(data.split())
        if text and not self.skip:
            self.lines.append(text)
            if self.cell is not None: self.cell.append(text)

PARTIES = {"d": "Democrat", "r": "Republican", "democrat": "Democrat", "republican": "Republican", "democratic": "Democrat",
           "independent": "Independent", "i": "Independent"}

def clean_name(s):
    s = re.sub(r"^(picture of\s+)?(senator|assembly ?member)\s+", "", s.strip(), flags=re.I)
    if "," in s and not re.search(r",\s*(Jr|Sr|II|III)\b", s):
        last, first = s.split(",", 1)
        s = f"{first.strip()} {last.strip()}"
    return s

def parse_members(html, seats):
    page = Page(); page.feed(html)
    found, table = {}, {}
    for row in page.rows:  # laid out as a table
        cells = [c.strip() for c in row]
        district = next((int(c) for c in cells if re.fullmatch(r"\d{1,2}", c) and 1 <= int(c) <= seats), None)
        party = next((PARTIES[c.lower().strip("()")] for c in cells if c.lower().strip("()") in PARTIES), None)
        if district and party and cells[0]: table[district] = [district, clean_name(cells[0]), party]
    lines = page.lines
    for i, line in enumerate(lines[:-2]):  # label, number and party on separate lines
        if line == "District:" and i and re.fullmatch(r"\d{1,2}", lines[i + 1]) and lines[i + 2].lower() in PARTIES:
            d = int(lines[i + 1])
            if 1 <= d <= seats: found[d] = [d, clean_name(lines[i - 1]), PARTIES[lines[i + 2].lower()]]
    for i, line in enumerate(lines):  # laid out as cards
        m = re.fullmatch(r"District:?\s*0*(\d{1,2})\b.{0,30}", line)
        if not m or not 1 <= int(m.group(1)) <= seats: continue
        district = int(m.group(1))
        before = lines[max(0, i - 3):i]
        tag = next((k for k, x in enumerate(before) if re.fullmatch(r"\([DRI]\)", x)), None)
        if tag is not None:
            j = max(0, i - 3) + tag
            if j: found[district] = [district, clean_name(lines[j - 1]), PARTIES[lines[j][1].lower()]]
            continue
        after = " ".join(lines[i + 1:i + 4])
        p = re.search(r"Party:\s*(Democrat\w*|Republican|Independent)", after)
        if p and before: found[district] = [district, clean_name(before[-1]), PARTIES[p.group(1).lower()]]
    best = max(found, table, key=len)
    if len(best) < seats * .9:
        raise RuntimeError(f"only {len(best)} of {seats} seats read")
    return [best[d] for d in sorted(best)]

def legislature():
    out = {}
    for key, url, seats in (("assembly", "https://www.assembly.ca.gov/assemblymembers", 80),
                            ("senate", "https://www.senate.ca.gov/senators", 40)):
        html = download(url).decode("utf-8", "replace")
        try: out[key] = parse_members(html, seats)
        except RuntimeError:
            page = Page(); page.feed(html)
            debug[key] = {"lines": page.lines[:250], "rows": page.rows[:15]}
            raise
    return out

# ---- federal campaign money
def parse_money(text):
    rows = []
    for f in (line.split("|") for line in text.splitlines()):
        if len(f) < 28 or f[18] != "CA" or f[0][:1] not in "HS" or not f[0]: continue
        amount = lambda i: round(float(f[i] or 0))
        rows.append({"office": "House" if f[0][0] == "H" else "Senate", "district": number(f[19]) if f[0][0] == "H" else 0,
                     "name": f[1], "party": f[4], "status": {"I": "Incumbent", "C": "Challenger", "O": "Open seat"}.get(f[2], ""),
                     "raised": amount(5), "spent": amount(7), "cash": amount(10), "people": amount(17), "pacs": amount(25),
                     "self": amount(11) + amount(12), "through": f[27]})
    return rows

def money():
    year = datetime.now().year
    year += year % 2
    for y in (year, year - 2):
        try:
            z = zipfile.ZipFile(io.BytesIO(download(f"https://www.fec.gov/files/bulk-downloads/{y}/weball{y % 100:02d}.zip")))
            rows = parse_money(z.read(z.namelist()[0]).decode("latin-1"))
            if sum(r["office"] == "House" for r in rows) >= 40: return {"cycle": y, "candidates": rows}
            debug["fec %d" % y] = f"only {len(rows)} California rows"
        except Exception as e:
            debug["fec %d" % y] = repr(e)
    raise RuntimeError("no FEC file could be read")

def main():
    for file, fn in (("elections.json", elections), ("legislature.json", legislature), ("money.json", money)):
        try:
            new = fn()
            try: old = json.load(open(file))
            except (OSError, ValueError): old = {}
            old.pop("changed", None)
            # compare after a round trip, since JSON turns number keys into text
            if json.loads(json.dumps(new)) != old:
                json.dump({"changed": datetime.now(timezone.utc).isoformat(), **new}, open(file, "w"), separators=(",", ":"))
                print(f"{file} saved")
        except Exception as e:
            debug[file] = repr(e)
            print(f"::warning::{file} failed: {e!r}")
    try: same = json.load(open("politics_debug.json")) == json.loads(json.dumps(debug))
    except (OSError, ValueError): same = False
    if not same: json.dump(debug, open("politics_debug.json", "w"), indent=1)
