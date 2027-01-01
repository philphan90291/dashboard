import json, os, time, urllib.request, urllib.parse, urllib.error
from datetime import datetime, timezone

# Places: id -> (name, county FIPS or None, city code or None)
COUNTIES = {"001":"Alameda","013":"Contra Costa","041":"Marin","055":"Napa","075":"San Francisco",
            "081":"San Mateo","085":"Santa Clara","095":"Solano","097":"Sonoma"}
CITIES = {"67000":"San Francisco","53000":"Oakland","68000":"San Jose"}
places = {**{"c"+k: v+" County" for k,v in COUNTIES.items()},
          **{"p"+k: v+" (city)" for k,v in CITIES.items()},
          "ca":"California", "us":"United States"}

def get(url, body=None):
    req = urllib.request.Request(url, data=json.dumps(body).encode() if body else None,
          headers={"Content-Type":"application/json", "User-Agent":"stats-dashboard"})
    for attempt in range(4):  # agency servers are sometimes slow or briefly down
        try:
            with urllib.request.urlopen(req, timeout=120) as r:
                return json.load(r)
        except OSError as e:
            if getattr(e, "code", 500) < 500 or attempt == 3: raise
            time.sleep(15 * (attempt + 1))

def metric(label, unit, source, url):
    return {"label":label, "unit":unit, "source":source, "url":url, "values":{}}

def bls():
    jobs = {f"LAUCN06{k}0000000003": "c"+k for k in COUNTIES}
    jobs.update({f"LAUCT06{k}00000003": "p"+k for k in CITIES})
    jobs.update({"LAUST060000000000003":"ca", "LNU04000000":"us"})
    cpi = {"CUURS49BSA0":"local", "CUUR0000SA0":"us"}
    year = datetime.now().year
    body = {"seriesid": list(jobs)+list(cpi), "startyear": str(year-9), "endyear": str(year)}
    if os.getenv("BLS_KEY"): body["registrationkey"] = os.environ["BLS_KEY"]
    res = get("https://api.bls.gov/publicAPI/v2/timeseries/data/", body)
    if res["status"] != "REQUEST_SUCCEEDED": raise RuntimeError(res.get("message"))
    u = metric("Unemployment rate (not seasonally adjusted)", "%", "BLS / CA EDD (LAUS)", "https://www.bls.gov/lau/")
    p = metric("Inflation, 12 months (metro figure for local places)", "%", "BLS CPI-U", "https://www.bls.gov/cpi/")
    for s in res["Results"]["series"]:
        data = {}
        for d in s["data"]:
            if d["period"].startswith("M") and d["period"] != "M13":
                try: data[(int(d["year"]), d["period"])] = (float(d["value"]), d["periodName"])
                except ValueError: pass
        if not data: continue
        sid = s["seriesID"]
        month_of = lambda k: f"{k[0]}-{k[1][1:]}"
        if sid in jobs:
            u.setdefault("history", {})[jobs[sid]] = [[month_of(k), data[k][0]] for k in sorted(data)]
        else:
            h = [[month_of(k), round((data[k][0]/data[(k[0]-1,k[1])][0]-1)*100,1)]
                 for k in sorted(data) if (k[0]-1,k[1]) in data]
            for pid in (["us"] if cpi[sid]=="us" else [x for x in places if x[0] in "cp" and x!="ca"]):
                p.setdefault("history", {})[pid] = h
                if h:  # latest month that has a year-earlier figure to compare with
                    y, m = h[-1][0].split("-")
                    p["values"][pid] = {"v":h[-1][1], "when":f"{data[(int(y),'M'+m)][1]} {y}"}
        key = max(data); val, month = data[key]; prior = data.get((key[0]-1, key[1]))
        when, sid = f"{month} {key[0]}", s["seriesID"]
        if sid in jobs:
            u["values"][jobs[sid]] = {"v":val, "when":when, "chg": round(val-prior[0],1) if prior else None}
    return {"unemp":u, "cpi":p}

def census():
    key = os.getenv("CENSUS_KEY")
    if not key: raise RuntimeError("CENSUS_KEY is not set")
    cols = {"B01003_001E":("pop","Population",""), "B19013_001E":("income","Median household income","$"),
            "B25064_001E":("rent","Median gross rent, monthly","$")}
    geos = [("us","us:1",""), ("ca","state:06",""),
            ("c","county:"+",".join(COUNTIES),"state:06"), ("p","place:"+",".join(CITIES),"state:06")]
    for year in range(datetime.now().year-1, datetime.now().year-4, -1):
        out = {k: metric(l,u,f"Census ACS 5-year","https://data.census.gov/") for k,l,u in cols.values()}
        try:
            for kind, geo, within in geos:
                q = {"get":",".join(cols), "for":geo, "key":key}
                if within: q["in"] = within
                rows = get(f"https://api.census.gov/data/{year}/acs/acs5?"+urllib.parse.urlencode(q))
                for r in rows[1:]:
                    rec = dict(zip(rows[0], r))
                    pid = kind if kind in ("us","ca") else kind+rec["county" if kind=="c" else "place"]
                    for col,(k,_,_) in cols.items():
                        v = float(rec[col] or -1)
                        if v >= 0: out[k]["values"][pid] = {"v":v, "when":f"{year-4}–{year}"}
            return out
        except urllib.error.HTTPError as e:
            if e.code != 404: raise
    raise RuntimeError("No ACS release found")

def cdc():
    names = {"OBESITY":"Adult obesity", "DIABETES":"Adults with diabetes",
             "CSMOKING":"Adults who smoke", "ACCESS2":"Adults 18–64 without health insurance"}
    where = ("stateabbr='CA' AND datavaluetypeid='CrdPrv' AND measureid in(%s)"
             % ",".join(f"'{m}'" for m in names))
    rows = get("https://data.cdc.gov/resource/swc5-untb.json?"+urllib.parse.urlencode({"$where":where,"$limit":5000}))
    out = {m: metric(l,"%","CDC PLACES (model estimate)","https://www.cdc.gov/places/") for m,l in names.items()}
    for r in rows:
        pid = "c"+r["locationid"][2:]
        if pid in places and "data_value" in r:
            out[r["measureid"]]["values"][pid] = {"v":float(r["data_value"]), "when":r["year"]}
    if not any(m["values"] for m in out.values()): raise RuntimeError("CDC returned no rows")
    return out

try: old = json.load(open("data.json"))
except (OSError, ValueError): old = {"metrics":{}}
metrics, errors = dict(old["metrics"]), []
for name, fn in [("BLS",bls), ("Census",census), ("CDC",cdc)]:
    try: metrics.update(fn())
    except Exception as e:
        errors.append(name); print(f"::warning::{name} failed: {e}")
# Save only when an agency's figures (or the list of failed sources) changed
if metrics != old["metrics"] or errors != old.get("errors"):
    json.dump({"changed": datetime.now(timezone.utc).isoformat(), "errors":errors,
               "places":places, "metrics":metrics}, open("data.json","w"), indent=1)
else:
    print("No new data")

try:  # city and county drill-down from EDD
    import jobs; jobs.main()
except Exception as e:
    print(f"::warning::EDD failed: {e}")

try:  # home prices, permits and mortgage rates
    import housing; housing.main()
except Exception as e:
    print(f"::warning::Housing failed: {e}")

try:  # reported crime from the FBI
    import crime; crime.main()
except Exception as e:
    print(f"::warning::Crime failed: {e!r}")

try:  # HUD fair market rents and income limits
    import hud; hud.main()
except Exception as e:
    print(f"::warning::HUD failed: {e!r}")

try:  # CDTFA taxable sales and local sales tax by city
    import salestax; salestax.main()
except Exception as e:
    print(f"::warning::Sales tax failed: {e!r}")

try:  # State Controller city revenue and spending, governmental funds
    import cityfunds; cityfunds.main()
except Exception as e:
    print(f"::warning::City funds failed: {e!r}")

try:  # EDD WARN layoff notices
    import warnnotices; warnnotices.main()
except Exception as e:
    print(f"::warning::WARN notices failed: {e!r}")

try:  # Census rent burden
    import rent; rent.main()
except Exception as e:
    print(f"::warning::Rent burden failed: {e!r}")

try:  # Census income, poverty, home values, education and more
    import people; people.main()
except Exception as e:
    print(f"::warning::Census profile failed: {e!r}")

try:  # California's House members from the Clerk of the House
    import congress; congress.main()
except Exception as e:
    print(f"::warning::Congress failed: {e!r}")

try:  # school district graduation and absenteeism rates from the Department of Education
    import schools; schools.main()
except Exception as e:
    print(f"::warning::Schools failed: {e!r}")

try:  # homelessness measures from data.ca.gov
    import homeless; homeless.main()
except Exception as e:
    print(f"::warning::Homelessness failed: {e!r}")

try:  # permits against state housing targets from data.ca.gov
    import rhna; rhna.main()
except Exception as e:
    print(f"::warning::Housing targets failed: {e!r}")

try:  # population, deaths, businesses, home price index, crimes solved
    import more; more.main()
except Exception as e:
    print(f"::warning::More sources failed: {e!r}")

try:  # demographics and air quality
    import extra; extra.main()
except Exception as e:
    print(f"::warning::Extra sources failed: {e!r}")

try:  # election results, state legislators, federal campaign money
    import politics; politics.main()
except Exception as e:
    print(f"::warning::Politics failed: {e!r}")

try:  # local campaign committees in Oakland and San Francisco
    import citymoney; citymoney.main()
except Exception as e:
    print(f"::warning::City campaign money failed: {e!r}")

try:  # private capital raised, from SEC Form D
    import vc; vc.main()
except Exception as e:
    print(f"::warning::Private capital failed: {e!r}")

try:  # city and county employee pay from the State Controller
    import pay; pay.main()
except Exception as e:
    print(f"::warning::Pay failed: {e!r}")

try:  # traffic, test scores, overdoses, CalFresh, water, BART, airports, county output
    import civic; civic.main()
except Exception as e:
    print(f"::warning::Civic sources failed: {e!r}")

try:  # San Jose building permits
    import permits; permits.main()
except Exception as e:
    print(f"::warning::San Jose permits failed: {e!r}")

try:  # San Jose police crime table and calls for service
    import sjpd; sjpd.main()
except Exception as e:
    print(f"::warning::San Jose police data failed: {e!r}")

try:  # Santa Clara County Sheriff incidents
    import sheriff; sheriff.main()
except Exception as e:
    print(f"::warning::Sheriff incidents failed: {e!r}")

try:  # Santa Clara County Medical Examiner-Coroner
    import mec; mec.main()
except Exception as e:
    print(f"::warning::Medical examiner data failed: {e!r}")

try:  # state and national figures for comparisons
    import compare; compare.main()
except Exception as e:
    print(f"::warning::State comparison failed: {e!r}")
