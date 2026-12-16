"""Who can do what on /holidayrush/api, checked with the demo accounts setup creates.

    python3 setup/check_roles.py --base http://localhost:52773

sam (HolidayRush_Viewer) reads everything the dashboard needs and gets 403 on every
write; ops (HolidayRush_Operator) can run the alerts and post readings; no login is 401;
nobody (a valid account with no HolidayRush role) is turned away by the web app's
HolidayRush_Access resource. sam also can't use SCO's own data API, so the web app
hands out HolidayRush access and nothing wider. The overview sam reads has the
snapshot numbers in its body, not just a 200.
"""
import argparse, base64, json, os, sys, urllib.error, urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
REPLAY = os.path.join(HERE, "..", "dataset", "humidity_LOC-WARE-001.csv")

READS = ["lot/next?item=PART006&asOf=2026-12-11", "lot/plan?asOf=2026-12-11",
         "supplier/scorecard?asOf=2026-12-11", "supplier/leadtimes?asOf=2026-12-11", "supplier/porisk?asOf=2026-12-11", "supplier/alerts", "humidity/readings?feed=replay",
         "humidity/alerts", "sales/late?asOf=2026-12-11", "sales/groups?asOf=2026-12-11&limitKm=50", "overview"]
WRITES = ["supplier/alerts?asOf=2026-12-11", "humidity/alerts?feed=replay", "humidity/fetch", "humidity/readings"]


def fetch(base, path, user=None, method="GET"):
    body = None
    if method == "POST":  # the one route that takes a body: the replay CSV, already loaded, so a reload adds 0
        body = open(REPLAY, "rb").read() if path.startswith("humidity/readings") else b""
    req = urllib.request.Request(base + path, method=method, data=body)
    if body:
        req.add_header("Content-Type", "text/csv")
    if user:
        req.add_header("Authorization", "Basic " + base64.b64encode(user.encode()).decode())
    try:
        with urllib.request.urlopen(req, timeout=120) as r:
            return r.status, r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read()


def call(base, path, user=None, method="GET"):
    return fetch(base, path, user, method)[0]


def replay_rows(api, user):
    code, body = fetch(api, "humidity/readings?feed=replay", user)
    return json.loads(body)["count"] if code == 200 else f"HTTP {code}"


def damp_ok(tile):
    """A real number and no error, or exactly the no-live-value state. JSON true is not a number
    (Python counts bool as int), and "no value for replay" or a <PROTECT> text is not a pass."""
    raw, err = tile.get("raw"), tile.get("error")
    if isinstance(raw, (int, float)) and not isinstance(raw, bool):
        return not err
    return err == "no value for live"


def pulls(w):
    return tuple((w.get(k) or {}).get("header") for k in ("lastPull", "lastGoodPull"))


def weather_same(mine, admins):
    """sam's last pull and last good pull are the ones superuser saw just before or just after."""
    return any(pulls(mine) == pulls(w) for w in admins)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default="http://localhost:52773")
    a = ap.parse_args()
    api = a.base + "/holidayrush/api/"
    want = []
    want += [("sam", "GET", p, 200) for p in READS]
    want += [("sam", "POST", p, 403) for p in WRITES]
    want += [(None, "GET", p, 401) for p in READS[:2]]
    # IRIS refuses the login itself when the user lacks the app's resource, so this is a 401,
    # not a 403; sam's 200 with the same password shows the password isn't what fails
    want += [("nobody", "GET", p, 401) for p in READS[:2]]
    want += [("nobody", "POST", WRITES[0], 401)]
    want += [("ops", "POST", WRITES[0], 200), ("ops", "GET", "overview", 200)]
    want += [("sam", "GET", "overview?asOf=2026-12-10", 400)]
    users = {"sam": "sam:holiday", "ops": "ops:holiday", "nobody": "nobody:holiday", None: None}
    bad = 0
    before = replay_rows(api, users["sam"])
    for who, method, path, code in want:
        got = call(api, path, users[who], method)
        bad += got != code
        print(f"{'ok ' if got == code else 'BAD'} {who or '-':6s} {method:4s} {path:40s} want {code} got {got}")
    # ops posts the replay CSV for real; sam's identical post above changed nothing
    code, body = fetch(api, "humidity/readings", users["ops"], "POST")
    after = replay_rows(api, users["sam"])
    ok = code == 200 and before == after == 1776
    bad += not ok
    print(f"{'ok ' if ok else 'BAD'} ops  POST humidity/readings (replay CSV)          want 200, 1776 rows before and after"
          f" got {code}, {before} -> {after} {body[:120].decode(errors='replace')}")

    # what sam actually sees, not only that it is a 200
    code, body = fetch(api, "overview", users["sam"])
    d = json.loads(body) if code == 200 else {}
    k = {x["name"]: (x.get("raw"), x.get("base")) for x in d.get("kpis", [])}
    got = (k.get("HolidayRushSupplierOnTime"), k.get("HolidayRushExpiringLots"),
           (d.get("sales") or {}).get("lateOrders"), (d.get("sales") or {}).get("lateValue"),
           sorted(i["on"] for i in d.get("issues", []) if i["kpi"] == "HolidayRushSupplierOnTime"))
    want_body = ((994, 1667), (62, 119), 93, 8673.27, [f"Supplier SUP-000{n}" for n in range(1, 7)])
    bad += got != want_body
    print(f"{'ok ' if got == want_body else 'BAD'} sam  GET  overview body: on-time, expiring lots, late orders, value,"
          f" supplier issues {got}")
    # third tile: live damp hours. A number when the weather pull has run, or the explicit
    # "no value" state when it hasn't; a <PROTECT> or any other error is a fail.
    damp = next((x for x in d.get("kpis", []) if x["name"] == "HolidayRushDampHours"), {})
    ok = damp_ok(damp)
    bad += not ok
    print(f"{'ok ' if ok else 'BAD'} sam  GET  overview body: damp-hours tile raw={damp.get('raw')} base={damp.get('base')}"
          f" error={damp.get('error')}")

    # the weather card: sam has no SQL rights on Ens.MessageHeader, so it must still see the pulls superuser sees.
    # A pull can land between two requests, so superuser is read before and after; no pull yet on either side passes.
    weather = lambda user: json.loads(fetch(api, "overview", user)[1]).get("weather") or {}
    before, mine, after = weather("superuser:SYS"), weather(users["sam"]), weather("superuser:SYS")
    ok = weather_same(mine, [before, after])
    bad += not ok
    print(f"{'ok ' if ok else 'BAD'} sam  GET  overview body: last weather pull {pulls(mine)}, superuser sees {pulls(before)} / {pulls(after)}")

    # measured 403; a 404 or 500 would mean the route broke, not that sam was kept out
    got = call(a.base, "/api/SC/scdata/v1/suppliers", users["sam"])
    bad += got != 403
    print(f"{'ok ' if got == 403 else 'BAD'} sam  GET  /api/SC/scdata/v1/suppliers (SCO's API)  want 403 got {got}")
    print("roles:", "all passed" if not bad else f"{bad} failed")
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()
