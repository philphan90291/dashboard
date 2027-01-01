"""California's members of the U.S. House and their committees, from the Clerk of the House."""
import json, urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timezone

URL = "https://clerk.house.gov/xml/lists/MemberData.xml"

def parse(blob):
    root = ET.fromstring(blob)
    text = lambda node, tag: (node.findtext(".//" + tag) or "").strip()
    committees = {c.get("comcode"): text(c, "committee-fullname")
                  for c in root.iter("committee") if c.find("committee-fullname") is not None}
    members = []
    for m in root.iter("member"):
        code = text(m, "statedistrict")
        if not code.startswith("CA"): continue
        seats = [committees.get(c.get("comcode"), c.get("comcode")) for c in m.iter("committee")]
        members.append({"district": int(code[2:]), "name": text(m, "official-name"), "party": text(m, "party"),
                        "town": text(m, "townname") or text(m, "town"), "phone": text(m, "phone"),
                        "id": text(m, "bioguideID"), "committees": sorted(filter(None, seats))})
    if len(members) < 40: raise RuntimeError(f"only {len(members)} California seats found")
    return {"congress": text(root, "congress-num"), "published": root.get("publish-date", ""),
            "members": sorted(members, key=lambda x: x["district"])}

def main():
    try: old = json.load(open("congress.json"))
    except (OSError, ValueError): old = {}
    req = urllib.request.Request(URL, headers={"User-Agent": "stats-dashboard"})
    with urllib.request.urlopen(req, timeout=180) as r:
        new = parse(r.read())
    if any(new[k] != old.get(k) for k in ("congress", "members")):
        json.dump({"changed": datetime.now(timezone.utc).isoformat(), **new}, open("congress.json", "w"))
        print(f"Congress {new['congress']}: {len(new['members'])} California seats")
    else:
        print("No new Congress data")
