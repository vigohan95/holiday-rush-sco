"""Register the HolidayRush KPIs in SCO's own KPI list and check their numbers.

SCO's Business KPI API (/api/SC/scbi/v1/kpi) can point at any cube, so the supplier
on-time rate, the damp-hours share and the expiring-lots share show up where SCO users
already look (check_overview.py checks the expiring-lots numbers), and
?expandDimension=supplier breaks the rate down per supplier.

    python3 setup/kpis.py install                 # create or replace setup/kpis/*.json
    python3 setup/kpis.py check --dataset <csv>   # KPI values == supplier_kpi.py / humidity.py

The check needs the replay humidity readings loaded (check_humidity.py does that).
"""
import argparse, base64, glob, json, os, sys, urllib.error, urllib.parse, urllib.request
from datetime import date

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
import humidity  # noqa: E402
from supplier_kpi import scorecard  # noqa: E402

SNAPSHOT = date(2026, 12, 11)


class Api:
    def __init__(self, base, auth):
        self.base = base.rstrip("/") + "/api/SC/scbi/v1/kpi"
        self.auth = "Basic " + base64.b64encode(auth.encode()).decode()

    def call(self, method, path, body=None):
        req = urllib.request.Request(self.base + path, method=method,
                                     data=None if body is None else json.dumps(body).encode(),
                                     headers={"Authorization": self.auth, "Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req) as r:
                t = r.read().decode()
        except urllib.error.HTTPError as e:
            t = e.read().decode()
        return json.loads(t) if t else {}

    def values(self, name, **q):
        return self.call("GET", f"/values/{urllib.parse.quote(name)}" + ("?" + urllib.parse.urlencode(q) if q else ""))


def install(api):
    for path in sorted(glob.glob(os.path.join(HERE, "kpis", "*.json"))):
        with open(path, encoding="utf-8") as f:
            kpi = json.load(f)
        api.call("DELETE", "/definitions/" + kpi["name"])   # 404-ish when new; replace keeps it idempotent
        r = api.call("POST", "/definitions", kpi)
        if r.get("name") != kpi["name"]:
            sys.exit(f"could not register {kpi['name']}: {r}")
        print(f"   KPI {kpi['name']} registered")


def check(api, dataset):
    bad = 0

    def same(what, got, want):
        nonlocal bad
        ok = got == want
        bad += not ok
        print(f"   {'ok ' if ok else 'BAD'} {what}: KPI {got}  reference {want}")

    names = {k["name"] for k in (api.call("GET", "/definitions") or []) if isinstance(k, dict)}
    for n in ("HolidayRushSupplierOnTime", "HolidayRushDampHours", "HolidayRushExpiringLots"):
        same(f"{n} listed in SCO", n in names, True)

    ref = scorecard(dataset, SNAPSHOT)
    tot = api.values("HolidayRushSupplierOnTime")["values"][0]["details"]
    same("all suppliers on time / delivered", (tot["rawValue"], tot["baseValue"]),
         (sum(r["onTime"] for r in ref), sum(r["delivered"] for r in ref)))
    per = {v["label"]: v["details"] for v in api.values("HolidayRushSupplierOnTime", expandDimension="supplier")["values"]}
    for r in ref:
        d = per.get(r["name"], {})
        same(r["name"], (d.get("rawValue"), d.get("baseValue")), (r["onTime"], r["delivered"]))

    rows = humidity.load_csv(os.path.join(HERE, "..", "dataset", "humidity_LOC-WARE-001.csv"))
    damp = sum(humidity.zone_rh(r["dew"]) >= humidity.LIMIT for r in rows)
    feeds = {v["label"]: v["details"] for v in api.values("HolidayRushDampHours", expandDimension="feed")["values"]}
    d = feeds.get("replay", {})
    same("replay damp hours / hours", (d.get("rawValue"), d.get("baseValue")), (damp, len(rows)))
    print(f"   live feed: {feeds.get('live', 'no live readings yet')}")
    if bad:
        sys.exit(f"{bad} KPI checks failed")
    print("   KPI checks all passed")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["install", "check"])
    ap.add_argument("--dataset")
    ap.add_argument("--base", default="http://localhost:52773")
    ap.add_argument("--auth", default="superuser:SYS")
    a = ap.parse_args()
    api = Api(a.base, a.auth)
    if a.cmd == "install":
        install(api)
    else:
        if not a.dataset:
            ap.error("check needs --dataset")
        check(api, a.dataset)


if __name__ == "__main__":
    main()
