"""Check /holidayrush/api/supplier/alerts: one issue per supplier, re-runs don't pile up.

Starts from no HolidayRush issues, then:
  1. run on 12-11 at the default target -> one open issue for each supplier the
     scorecard says is under target or has overdue loads (recomputed here from the
     scorecard, not trusted from the alert run);
  2. run again -> nothing new, every issue just refreshed;
  3. run with a lower target and overdue check off -> suppliers now above it get
     their issue closed with a note, the rest stay open.
Removes its issues at the end unless --keep.

    python3 setup/check_alerts.py --base http://localhost:52773
"""
import argparse, base64, json, sys, urllib.error, urllib.request

KPI = "HolidayRushSupplierOnTime"


class Api:
    def __init__(self, base, auth):
        self.base = base.rstrip("/")
        self.h = {"Authorization": "Basic " + base64.b64encode(auth.encode()).decode(),
                  "Content-Type": "application/json"}

    def call(self, method, path):
        req = urllib.request.Request(self.base + path, headers=self.h, method=method)
        with urllib.request.urlopen(req) as r:
            body = r.read().decode()
        return json.loads(body) if body else None

    def ours(self):
        """Every issue this app wrote, open or closed, straight from SCO's data API."""
        rows = self.call("GET", "/api/SC/scdata/v1/issues?pageSize=1000") or []
        return [r for r in rows if r.get("triggerObjectId") == KPI]

    def wipe(self):
        for r in self.ours():
            self.call("DELETE", "/api/SC/scdata/v1/issues/" + r["uid"])


def expected(card, threshold, overdue_min, risk=None, risk_min=1, unshipped=None):
    out = set()
    for s in card:
        pct = s["onTimePct"]
        if ((pct != "" and pct < threshold) or s["overdueInTransit"] >= overdue_min
                or (unshipped or {}).get(s["supplier"], 0) >= overdue_min or (risk or {}).get(s["supplier"], 0) >= risk_min):
            out.add(s["supplier"])
    return out


def risk_on(api, as_of, unshipped=False):
    """Per supplier: open POs due today or later whose p90 benchmark is past the promise,
    or with unshipped=True, open POs past their promise that no truck carries yet."""
    out = {}
    for p in api.call("GET", f"/holidayrush/api/supplier/porisk?asOf={as_of}")["pos"]:
        if (p["alreadyLate"] and p["promiseFrom"] == "requested") if unshipped else not p["alreadyLate"]:
            out[p["supplier"]] = out.get(p["supplier"], 0) + 1
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default="http://localhost:52773")
    ap.add_argument("--auth", default="superuser:SYS")
    ap.add_argument("--as-of", default="2026-12-11")
    ap.add_argument("--keep", action="store_true", help="leave the issues from step 2 in SCO")
    a = ap.parse_args()
    api = Api(a.base, a.auth)
    fails = []

    def check(name, ok, detail):
        print(("ok   " if ok else "FAIL ") + name + ": " + detail)
        if not ok:
            fails.append(name)

    api.wipe()
    card = api.call("GET", f"/holidayrush/api/supplier/scorecard?asOf={a.as_of}")["suppliers"]
    late_loads = sum(s["delivered"] - s["onTime"] for s in card)

    risk, unshipped = risk_on(api, a.as_of), risk_on(api, a.as_of, True)
    want = expected(card, 80, 1, risk, 1, unshipped)
    r1 = api.call("POST", f"/holidayrush/api/supplier/alerts?asOf={a.as_of}")
    got = {i["supplier"] for i in r1["open"]}
    check("first run opens one per breaching supplier", r1["opened"] == len(want) and got == want,
          f"opened {r1['opened']}, expected {sorted(want)}, got {sorted(got)}")
    check("one issue per supplier, not per late load", len(api.ours()) == len(want),
          f"{len(api.ours())} issues for {late_loads} late loads (SCO's stock KPI issues: one per load)")

    # each issue names how many of its POs due today or later are at p90 risk (same count as /supplier/porisk)
    desc = {r["impactedObjectId"]: r.get("description", "") for r in api.ours()}
    miss = [s for s in want if risk.get(s) and f"{risk[s]} POs at p90 risk" not in desc.get(s, "")]
    check("issues carry the p90 risk count", not miss, f"{sum(risk.values())} POs flagged across {len(risk)} suppliers; missing in {miss}")

    r2 = api.call("POST", f"/holidayrush/api/supplier/alerts?asOf={a.as_of}")
    check("second run only refreshes", r2["opened"] == 0 and r2["refreshed"] == len(want) and len(api.ours()) == len(want),
          f"opened {r2['opened']}, refreshed {r2['refreshed']}, issues {len(api.ours())}")
    if a.keep:
        print("kept", len(api.ours()), "open issues")
        return 1 if fails else 0

    low = 58
    still = expected(card, low, 10**6)
    r3 = api.call("POST", f"/holidayrush/api/supplier/alerts?asOf={a.as_of}&threshold={low}&overdueMin=1000000&riskMin=1000000")
    got3 = {i["supplier"] for i in r3["open"]}
    closed = [r for r in api.ours() if str(r.get("status", "")).lower() == "closed"]
    check("suppliers back over target get closed", got3 == still and r3["closed"] == len(want - still),
          f"target {low}%: open {sorted(got3)}, closed {r3['closed']}, expected open {sorted(still)}")
    check("closed issues carry a note", all(r.get("resolutionNote") and r.get("closeTime") for r in closed),
          f"{len(closed)} closed, e.g. {closed[0]['resolutionNote'] if closed else '-'}")

    # history is a dry run: an earlier date reports what it would do and writes nothing
    api.wipe()
    off = "/holidayrush/api/supplier/alerts?threshold=0&overdueMin=1000000"
    early = "2026-12-03"
    re_ = risk_on(api, early)
    d1 = api.call("POST", f"{off}&riskMin=16&asOf={early}")
    check(f"{early} is a dry run", d1["dryRun"] and d1["opened"] == sum(n >= 16 for n in re_.values()) and not api.ours(),
          f"dryRun {d1['dryRun']}, would open {d1['opened']} (p90 counts {dict(sorted(re_.items()))}), issues written {len(api.ours())}")
    old = "2026-11-25"
    un = risk_on(api, old, True)
    d2 = api.call("POST", f"/holidayrush/api/supplier/alerts?threshold=0&overdueMin=1&riskMin=1000000&asOf={old}")
    named = {i["supplier"] for i in d2["open"] if "unshipped POs past promise" in i["description"]}
    check(f"unshipped POs past promise are a reason ({old}, dry run)", named == {s for s, n in un.items() if n >= 1} and named and not api.ours(),
          f"unshipped past promise {un}; named in {sorted(named)}")

    # p90 alone on the snapshot day, the count around the line: riskMin = top count opens the
    # suppliers at it, top+1 puts them one under. One dip only holds the issue; two in a row close it.
    rl = risk_on(api, a.as_of)
    m = max(rl.values())
    top = {s for s, n in rl.items() if n == m}
    seq = [(m + 1, "none"), (m, "open"), (m + 1, "hold"), (m, "refresh"), (m + 1, "hold"), (m + 1, "close")]
    uids = set()
    for k, (t, act) in enumerate(seq):
        r = api.call("POST", f"{off}&riskMin={t}&asOf={a.as_of}")
        cnt = {"none": (0, 0, 0, 0), "open": (len(top), 0, 0, 0), "hold": (0, 0, len(top), 0),
               "refresh": (0, len(top), 0, 0), "close": (0, 0, 0, len(top))}[act]
        mine = api.ours()
        uids |= {x["uid"] for x in mine}
        still = {x["impactedObjectId"] for x in mine if str(x.get("status", "")).lower() != "closed"}
        ok = ((r["opened"], r["refreshed"], r["held"], r["closed"]) == cnt and not r["dryRun"]
              and still == (set() if act in ("none", "close") else top) and len(uids) == (len(top) if k else 0))
        check(f"step {k + 1}: {m} at riskMin {t} -> {act}", ok,
              f"opened {r['opened']} refreshed {r['refreshed']} held {r['held']} closed {r['closed']}, open {sorted(still)}, issues ever {len(uids)}")
        if act == "open":
            check("p90-only issue gives p90 as the only reason",
                  all(x["description"].endswith(f": {m} POs at p90 risk, " + x["description"].rsplit(", ", 1)[-1]) for x in r["open"]),
                  r["open"][0]["description"] if r["open"] else "-")
    shut = [x for x in api.ours() if str(x.get("status", "")).lower() == "closed"]
    check("close note names the p90 count", all(f"{m} POs at p90 risk" in (x.get("resolutionNote") or "") for x in shut) and shut,
          shut[0].get("resolutionNote", "-") if shut else "-")

    try:
        api.call("POST", "/holidayrush/api/supplier/alerts?threshold=abc")
        check("bad threshold is a 400", False, "accepted")
    except urllib.error.HTTPError as e:
        check("bad threshold is a 400", e.code == 400, str(e.code))

    api.wipe()
    print(f"{len(fails)} failed" if fails else "all passed")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
