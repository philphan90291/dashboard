"""HUD Fair Market Rents and income limits for California counties. Needs the HUD_KEY secret."""
import json, os, time, urllib.request, urllib.error
from datetime import date, datetime, timezone

BASE = "https://www.huduser.gov/hudapi/public/"
SIZES = {"Efficiency": "Studio", "One-Bedroom": "1 bedroom", "Two-Bedroom": "2 bedrooms",
         "Three-Bedroom": "3 bedrooms", "Four-Bedroom": "4 bedrooms"}
BAY = ["Alameda", "Contra Costa", "Marin", "Napa", "San Francisco", "San Mateo", "Santa Clara", "Solano", "Sonoma"]

def get(path):
    req = urllib.request.Request(BASE + path, headers={
        "Authorization": "Bearer " + os.environ["HUD_KEY"].strip(), "User-Agent": "stats-dashboard"})
    for wait in (10, 30, None):
        time.sleep(1.2)  # HUD allows 60 requests a minute
        try:
            with urllib.request.urlopen(req, timeout=120) as r:
                return json.load(r)["data"]
        except (urllib.error.URLError, TimeoutError) as e:
            code = getattr(e, "code", None)
            if wait is None or (code and code < 500 and code != 429):
                raise RuntimeError(f"{e} at {path}") from None
            time.sleep(wait)

def main():
    if not os.getenv("HUD_KEY"):
        print("::warning::HUD skipped: add the HUD_KEY secret and the HUD_KEY line in update.yml")
        return
    try: old = json.load(open("hud.json"))
    except (OSError, ValueError): old = {}
    rents, codes, problem = dict(old.get("rents", {})), {}, None
    # HUD's year runs October to September, so next year's figures can already be out.
    for year in range(2018, date.today().year + 2):
        try:
            data = get(f"fmr/statedata/CA?year={year}")
            rows = {}
            for c in data["counties"]:
                name = c["county_name"]
                rows[name] = {label: float(c[k]) for k, label in SIZES.items()}
                codes[name] = str(c["fips_code"])
            if rows: rents[str(year)] = rows
        except Exception as e:
            problem = e
    if not rents: raise problem or RuntimeError("HUD returned no rents")
    if problem: print(f"::warning::HUD: one year did not load: {problem}")

    limits = dict(old.get("limits", {}))
    for county in BAY:
        name = county + " County"
        if name not in codes: continue
        try:
            d = get(f"il/data/{codes[name]}")
            limits[name] = {"year": str(d["year"]), "median": float(d["median_income"]),
                            "low80": float(d["low"]["il80_p4"]), "very50": float(d["very_low"]["il50_p4"]),
                            "extreme30": float(d["extremely_low"]["il30_p4"])}
        except Exception as e:
            print(f"::warning::HUD income limits failed for {name}: {e!r}")

    new = {"rents": rents, "limits": limits}
    if any(new[k] != old.get(k) for k in new):
        json.dump({"changed": datetime.now(timezone.utc).isoformat(), **new}, open("hud.json", "w"))
        print(f"HUD: rents for {len(rents)} years, income limits for {len(limits)} counties")
    else:
        print("No new HUD data")
