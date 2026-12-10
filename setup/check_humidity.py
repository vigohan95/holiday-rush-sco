"""Check /holidayrush/api/humidity: the IRIS alert agrees with humidity.py, and issues don't pile up.

  1. load the replay CSV through POST /humidity/readings; loading it again adds nothing;
  2. for many as-of hours (every 3 h from Nov 20 to Jan 28, plus the hours on each side of
     every episode's start, end and horizon edge) run the alert in IRIS and recompute it
     from the CSV here: same episode (start, end, hours, peak, ongoing, lead time) or both none,
     for the zone basis and the outdoor basis;
  3. the issue follows along: at most one open humidity issue for the warehouse at any time,
     a second run at the same hour only refreshes it, a quiet hour closes it;
  4. soft-goods units on the issue match products.csv + productInventory.csv;
  5. bad parameters are a 400.
Removes its humidity issues at the end unless --keep.

    python3 setup/check_humidity.py --dataset <contest csv dir> --base http://localhost:52773
"""
import argparse, base64, json, os, sys, urllib.error, urllib.parse, urllib.request
from datetime import datetime, timedelta

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import humidity  # noqa: E402

KPI = "HolidayRushHumidityReplay"   # replay-feed issues; the live hourly task uses HolidayRushHumidity
LOC = "LOC-WARE-001"
CSV = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "dataset", "humidity_LOC-WARE-001.csv")
F = "%Y-%m-%d %H:%M:%S"


class Api:
    def __init__(self, base, auth):
        self.base = base.rstrip("/")
        self.auth = "Basic " + base64.b64encode(auth.encode()).decode()

    def call(self, method, path, body=None, ctype="application/json"):
        req = urllib.request.Request(self.base + path, data=body, method=method,
                                     headers={"Authorization": self.auth, "Content-Type": ctype})
        with urllib.request.urlopen(req) as r:
            t = r.read().decode()
        return json.loads(t) if t else None

    def status(self, method, path):
        try:
            self.call(method, path)
            return 200
        except urllib.error.HTTPError as e:
            return e.code

    def run(self, at, **kw):
        q = {"asOf": at.strftime(F), "feed": "replay", **{k: str(v) for k, v in kw.items()}}
        return self.call("POST", "/holidayrush/api/humidity/alerts?" + urllib.parse.urlencode(q))

    def ours(self):
        rows = self.call("GET", "/api/SC/scdata/v1/issues?pageSize=5000") or []
        return [r for r in rows if r.get("triggerObjectId") == KPI]

    def wipe(self):
        for r in self.ours():
            self.call("DELETE", "/api/SC/scdata/v1/issues/" + r["uid"])


def as_of_hours(eps, horizon):
    hrs = set()
    t = datetime(2026, 11, 20)
    while t < datetime(2027, 1, 28):
        hrs.add(t)
        t += timedelta(hours=3)
    for e in eps:
        for edge in (e["start"], e["end"], e["start"] - timedelta(hours=horizon)):
            for d in (-1, 0, 1):
                hrs.add(edge + timedelta(hours=d))
    return sorted(h for h in hrs if datetime(2026, 11, 20) <= h < datetime(2027, 1, 28))


def same(py, iris):
    if py is None or iris is None:
        return py is None and iris is None
    return (py["start"].strftime(F) == iris["start"] and py["end"].strftime(F) == iris["end"]
            and py["hours"] == iris["hours"] and abs(py["peak"] - iris["peak"]) < 1e-9
            and py["ongoing"] == iris["ongoing"] and py["startsInHours"] == iris["startsInHours"])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default="http://localhost:52773")
    ap.add_argument("--auth", default="superuser:SYS")
    ap.add_argument("--dataset", required=True, help="contest CSV folder (products.csv, productInventory.csv)")
    ap.add_argument("--keep", action="store_true")
    a = ap.parse_args()
    api, bad = Api(a.base, a.auth), []

    def check(ok, msg):
        print(("ok   " if ok else "FAIL ") + msg)
        if not ok:
            bad.append(msg)

    api.wipe()
    body = open(CSV, "rb").read()
    first = api.call("POST", "/holidayrush/api/humidity/readings", body, "text/csv")
    again = api.call("POST", "/holidayrush/api/humidity/readings", body, "text/csv")
    check(first["rows"] == again["rows"] == len(humidity.load_csv(CSV)) and again["new"] == 0,
          f"CSV load: {first['rows']} rows, reload adds {again['new']}")

    readings = humidity.load_csv(CSV)
    h = humidity.HORIZON_HOURS
    for basis, limit in (("zone", humidity.LIMIT), ("outdoor", 85)):
        series = humidity.hourly(readings, basis)
        eps = humidity.episodes(series, limit)
        hours = as_of_hours(eps, h)
        miss, alerts, max_open = [], 0, 0
        for t in hours:
            py = humidity.alert(series, t, limit, humidity.MIN_HOURS, h)
            out = api.run(t, basis=basis, limit=limit)
            if not same(py, out.get("episode")):
                miss.append((t.strftime(F), py, out.get("episode")))
            alerts += py is not None
            max_open = max(max_open, len(out["open"]))
            if (py is None) != (len(out["open"]) == 0):
                miss.append((t.strftime(F), "open issues", out["open"]))
        check(not miss, f"{basis}: {len(hours)} as-of hours, {len(eps)} episodes, alert at {alerts}, mismatches {len(miss)}")
        for m in miss[:5]:
            print("     ", m)
        check(max_open <= 1, f"{basis}: never more than one open issue (max {max_open})")

    storm = next(e for e in humidity.episodes(humidity.hourly(readings)) if e["start"].date() == datetime(2026, 12, 18).date())
    t = storm["start"] - timedelta(hours=40)
    one, two = api.run(t), api.run(t)
    check(one["opened"] + one["refreshed"] == 1 and two["opened"] == 0 and two["refreshed"] == 1,
          f"same hour twice: opened {one['opened']}+{two['opened']}, refreshed {two['refreshed']}")
    want = humidity.soft_goods(a.dataset, LOC, t.date())
    got = two["episode"]["softGoods"]["units"]
    check(abs(want - got) < 1e-6 and want > 0, f"soft goods on {t.date()}: IRIS {got} vs CSV {want}")
    print("      " + two["open"][0]["description"])
    quiet = api.run(storm["end"] + timedelta(hours=1))
    closed = [r for r in api.ours() if r["uid"] == two["open"][0]["uid"]]
    check(quiet["closed"] == 1 and closed and closed[0]["status"].lower() == "closed"
          and "No damp spell" in (closed[0].get("resolutionNote") or ""), "quiet hour closes the issue with a note")

    for q in ("feed=csv", "basis=wet", "limit=120", "minHours=0", "horizon=999", "asOf=yesterday"):
        check(api.status("POST", "/holidayrush/api/humidity/alerts?" + q) == 400, f"bad {q} -> 400")

    if not a.keep:
        api.wipe()
    print("\nall passed" if not bad else f"\n{len(bad)} failed")
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()
