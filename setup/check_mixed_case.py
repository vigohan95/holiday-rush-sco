"""IRIS regression for ids that are not all upper case.

The contest data has upper-case supplier and product ids and lower-case PO uuids, and
IRIS folds strings to upper case in DISTINCT and GROUP BY unless %EXACT is used. This adds
one mixed-case supplier with 7 POs and 6 shipments (two lines of one PO on one shipment,
one PO on two shipments arriving the same day) and two mixed-case products, all inside
one IRIS transaction, runs the scorecard, lead times, p90 risk, lot plan and the dashboard's
lot card on 5 dates, rolls back, and compares with supplier_kpi.py on the CSVs plus the
same rows. It also tries to insert an upper-case twin of three ids, to see whether SCO
would ever hold two ids that differ only in case (our `uid = ?` lookups assume it won't).

Not part of setup.sh: until the rollback, other sessions can read the rows (IRIS reads
uncommitted by default) and SCO's cube sync sees them. Run it on a scratch instance only.
A timeout only kills the docker exec client; the IRIS job inside keeps its transaction. So
the session writes its $JOB and StartTimeUTC to a file before TSTART (no file, no transaction),
and before any cleanup that job is terminated (only if pid, start time and namespace still match:
pids get reused) and waited out; the output files are
removed and the uids re-counted only once it is gone. --stall makes the session hang after
the inserts, to test exactly that path.

    python3 setup/check_mixed_case.py --dataset <csv dir> --container <sco container> --scratch-instance
"""
import argparse, csv, json, os, secrets, shutil, subprocess, sys, tempfile
from datetime import date

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.dirname(HERE))
from check_supplier import FIELDS, LEAD_FIELDS, RISK_FIELDS, num  # noqa: E402
from load_dataset import PLAN  # noqa: E402
from supplier_kpi import lead_times, po_risk, scorecard  # noqa: E402

DATES = ["2026-11-25", "2026-12-01", "2026-12-03", "2026-12-11", "2027-01-31"]
SUP = "Sup-Mixed-a"


def _po(i, placed, value, req_del):
    return {"ID": i, "SupplierId": SUP, "Status": "Open", "PlacedDate": placed, "ShipTo": "LOC-WARE-001",
            "OrderValue": value, "ValueCurrency": "USD", "RequestShipDate": placed, "RequestedDeliveryDate": req_del}


def _pol(po):
    return {"ID": f"{po}-10", "OrderId": po, "lineNumber": "10", "ProductId": "Prod-Mixed-1", "Quantity": "10",
            "UoM": "Each", "Status": "Active", "Value": "100.0", "Currency": "USD"}


def _shp(i, shipped, arrived, committed):
    return {"ID": i, "SupplierId": SUP, "Status": "Delivered" if arrived else "Shipped", "CarrierID": "CAR001",
            "OriginId": "SUP-0001", "DestinationId": "LOC-WARE-001", "ShipDate": shipped, "ETA": committed,
            "DeliveryDate": arrived, "RequestedDeliveryDate": committed, "CommittedDeliveryDate": committed,
            "TransportMode": "", "LatestCoordinate": ""}


def _line(shp, n, po):
    return {"ID": f"{shp}-{n}", "ShipmentId": shp, "lineNumber": str(n), "OrderLineId": f"{po}-10", "OrderId": po,
            "OrderLineNumber": "10", "ProductId": "Prod-Mixed-1", "Quantity": "5", "UoM": "Each"}


def _lot(i, prod, qty, expires):
    return {"id": i, "LocationId": "LOC-WARE-001", "ProductId": prod, "Quantity": qty, "UoM": "Each", "ExpirationDate": expires}


POS = ["po-Mix-01", "po-Mix-02", "po-Mix-03", "po-Mix-04", "po-Mix-05", "po-Mix-06", "Po-Mix-07"]
# FK order. Lead times as of 12-11: 11, 10, 11, 11 (po-Mix-03 twice), 16, 27 -> n=6, p90 27
FIXTURE = [
    ("suppliers", [{"ID": SUP, "Name": 'Mixed "Case" Test Supplier', "Type": "operational", "Status": "Active",
                    "PrimaryLocation": "SUP-0001"}]),
    ("products", [{"ID": p, "Name": f"Test item {p}", "Type": "Product", "Brand": "CrunchCo", "Category": "Test",
                   "Family": "Test"} for p in ("Prod-Mixed-1", "prod-mixed-2")]),
    ("purchaseOrders", [_po("po-Mix-01", "2026-11-01", "1001.25", "2026-11-10"),
                        _po("po-Mix-02", "2026-11-02", "1002.5", "2026-11-10"),
                        _po("po-Mix-03", "2026-11-03", "1003.75", "2026-11-14"),
                        _po("po-Mix-04", "2026-11-04", "1004.0", "2026-11-25"),
                        _po("po-Mix-05", "2026-11-05", "1005.0", "2026-11-28"),
                        _po("po-Mix-06", "2026-12-05", "1006.0", "2026-12-12"),
                        _po("Po-Mix-07", "2026-12-01", "1007.0", "2026-12-09")]),
    ("purchaseOrderLines", [_pol(p) for p in POS]),
    ("supplyShipments", [_shp("Shp-Mix-01", "2026-11-06 09:00:00", "2026-11-12 09:00:00", "2026-11-10 09:00:00"),
                         _shp("Shp-Mix-02", "2026-11-08 09:00:00", "2026-11-14 09:00:00", "2026-11-14 09:00:00"),
                         _shp("Shp-Mix-03", "2026-11-08 09:00:00", "2026-11-14 15:00:00", "2026-11-14 09:00:00"),
                         _shp("Shp-Mix-04", "2026-11-15 09:00:00", "2026-11-20 09:00:00", "2026-11-25 09:00:00"),
                         _shp("Shp-Mix-05", "2026-11-25 09:00:00", "2026-12-02 09:00:00", "2026-11-28 09:00:00"),
                         _shp("SHP-mix-06", "2026-12-03 09:00:00", "", "2026-12-09 09:00:00")]),
    ("supplyShipmentLines", [_line("Shp-Mix-01", 10, "po-Mix-01"), _line("Shp-Mix-01", 20, "po-Mix-01"),
                             _line("Shp-Mix-01", 30, "po-Mix-02"), _line("Shp-Mix-02", 10, "po-Mix-03"),
                             _line("Shp-Mix-03", 10, "po-Mix-03"), _line("Shp-Mix-04", 10, "po-Mix-04"),
                             _line("Shp-Mix-05", 10, "po-Mix-05"), _line("SHP-mix-06", 10, "Po-Mix-07")]),
    ("productInventory", [_lot("inv-Mix-1", "Prod-Mixed-1", "5", "2027-03-01 00:00:00"),
                          _lot("inv-Mix-2", "Prod-Mixed-1", "3", "2026-12-20 00:00:00"),
                          _lot("inv-Mix-3", "prod-mixed-2", "4", "2026-12-01 00:00:00")]),
]
# the same ids in upper case: does SCO's unique index on uid let them in next to the originals?
TWINS = [("Supplier", {"uid": SUP.upper(), "name": "twin", "type": "operational", "status": "Active", "primaryLocationId": "SUP-0001"}),
         ("Product", {"uid": "PROD-MIXED-1", "name": "twin", "type": "Product"}),
         ("PurchaseOrder", {"uid": "PO-MIX-01", "supplierId": "SUP-0001", "orderStatus": "Open", "orderPlacedDate": "2026-11-01",
                            "orderValue": "1", "requestedDeliveryDate": "2026-11-10"})]
TABLES = {name: (table, mapping) for name, table, mapping in PLAN}


def augment(src, dst):
    """Copy of the CSVs with the fixture rows appended; returns dst."""
    shutil.copytree(src, dst)
    for name, rows in FIXTURE:
        path = os.path.join(dst, f"{name}.csv")
        with open(path, newline="", encoding="utf-8-sig") as f:
            header = next(csv.reader(f))
        with open(path, "a", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=header, restval="", extrasaction="ignore")
            w.writerows(rows)
    return dst


def q(v):
    return '"' + str(v).replace('"', '""') + '"'


def insert(table, cols):
    names, vals = list(cols), [q(v) for v in cols.values()]
    sql = f"INSERT INTO SC_Data.{table} ({','.join(names)}) VALUES ({','.join('?' * len(names))})"
    return (f'set st=##class(%SQL.Statement).%New(1),sc=st.%Prepare({q(sql)}) set rs=$select(sc=1:st.%Execute({",".join(vals)}),1:"") '
            f'w "INS {table} ",{q(cols["uid"])}," ",$select(sc\'=1:"PREPARE "_$system.Status.GetOneErrorText(sc),1:rs.%SQLCODE_" "_rs.%Message),!')


def files(nonce):
    return f"/tmp/hr-mixcase-{nonce}.txt", f"/tmp/hr-mixcase-{nonce}.job"


def session_script(nonce, dates, stall=0, fault=None):
    """fault (test hooks): "jobfile" points the identity file at a path that cannot be written,
    "stdout" leaves the identity off stdout so cleanup has only the file, "diag" is "jobfile" with
    a NOTSTART line that throws."""
    out, jobf = files(nonce)
    if fault in ("jobfile", "diag"):
        jobf = f"/proc/hr-mixcase-{nonce}.job"
    ident = f'"MIXJOB {nonce} ",$job," ",start," MIXJOBOK",!'
    # no TSTART unless the identity is on disk: without it a timed-out job could not be told apart
    s = ['set $namespace="SC"',
         'set p=##class(%SYS.ProcessQuery).%OpenId($job),start=$select($isobject(p):$translate(p.StartTimeUTC," ","T"),1:""),ok=0',
         f'try {{ throw:start="" ##class(%Exception.General).%New("no StartTimeUTC") '
         f'open {q(jobf)}:("WNS"):5 throw:\'$test ##class(%Exception.General).%New("cannot open") '
         f'use {q(jobf)} w {ident} close {q(jobf)} set ok=1 }} catch e {{ close {q(jobf)} use 0 w "NOJOBFILE ",e.DisplayString(),! }}']
    if fault != "stdout":
        s.append(f'if ok w {ident}')
    # a WRITE that throws skips the rest of its line, so the halt gets a line of its own
    s += ["if ok tstart",
          'if \'$tlevel w "NOTSTART"' + (",1/0" if fault == "diag" else "") + ",!",
          "if '$tlevel halt"]
    for name, rows in FIXTURE:
        table, mapping = TABLES[name]
        for r in rows:
            cols = {}
            for h, targets in mapping.items():
                for t in targets:
                    cols[t] = r.get(h, "")
            s.append(insert(table, cols))
    if stall:
        s.append(f"hang {int(stall)}")
    s.append(f'open {q(out)}:("WNS"):5 else  w "NOFILE",!')
    for d in dates:
        for kind, expr in [("scorecard", f'##class(HolidayRush.SupplierKpi).Scorecard({q(d)}).%ToJSON()'),
                           ("leadtimes", f'##class(HolidayRush.LeadTime).BySupplierJSON({q(d)})'),
                           ("porisk", f'##class(HolidayRush.LeadTime).AtRiskJSON({q(d)})'),
                           ("lots", f'##class(HolidayRush.Overview).Lots({q(d)}).%ToJSON()')]:
            s.append(f'try {{ set j={expr} use {q(out)} w "OUT {nonce} {kind} {d} ",j,! use 0 }} catch e {{ use 0 w "ERR {kind} {d} ",e.DisplayString(),! }}')
        s.append(f'try {{ set %request=##class(%CSP.Request).%New(),%request.Data("asOf",1)={q(d)} use {q(out)} w "OUT {nonce} plan {d} " '
                 f'do ##class(HolidayRush.LotApi).Plan() w ! use 0 }} catch e {{ use 0 w "ERR plan {d} ",e.DisplayString(),! }}')
    s.append(f"close {q(out)}")
    for table, cols in TWINS:
        s.append(insert(table, cols).replace('w "INS ', 'w "TWIN '))
    s.append('trollback  w "TLEVEL ",$tlevel,!')
    for name, _rows in FIXTURE:
        table = TABLES[name][0]
        s.append(f'set rs=##class(%SQL.Statement).%ExecDirect(,"SELECT COUNT(*) AS n FROM SC_Data.{table} WHERE UPPER(uid) LIKE \'%MIX%\'") '
                 f'do rs.%Next() w "LEFT {table} ",rs.n,!')
    s.append(f'w "MIXEND {nonce}",!')
    s.append("h")
    return "\n".join(s) + "\n"


def compare(label, ref, api, key, fields, bad):
    if [r[key] for r in ref] != [r[key] for r in api]:
        print("  ", label, "lists differ:", [r[key] for r in ref][:8], [r[key] for r in api][:8])
        return bad + 1
    for x, y in zip(ref, api):
        for f in fields:
            same = num(x[f]) == num(y[f]) if f in ("value", "p90Days", "n", "daysOver", "daysPastPromise") or f in FIELDS or f in LEAD_FIELDS else x[f] == y[f]
            if not same:
                print("  ", label, x[key], f, "python", x[f], "iris", y[f]); bad += 1
    return bad


def expected_lot(prod, d):
    """Earliest expiry with more than 21 days left, the task 2 rule, over the fixture lots."""
    day = date.fromisoformat(d)
    ok = [(r["ExpirationDate"], r["id"]) for r in dict(FIXTURE)["productInventory"]
          if r["ProductId"] == prod and float(r["Quantity"]) > 0 and (date.fromisoformat(r["ExpirationDate"][:10]) - day).days > 21]
    return min(ok)[1] if ok else None


def uids():
    return [(TABLES[name][0], r["ID"] if "ID" in r else r["id"]) for name, rows in FIXTURE for r in rows]


def recheck_script(nonce):
    s = ['set $namespace="SC"']
    for table, uid in uids():
        s.append(f'set rs=##class(%SQL.Statement).%ExecDirect(,"SELECT COUNT(*) AS n FROM SC_Data.{table} WHERE %EXACT(uid) = ?",{q(uid)}) '
                 f'w "EXACT {table} {uid} ",$select(rs.%SQLCODE<0:"SQLCODE"_rs.%SQLCODE,rs.%Next():rs.n,1:"?"),!')
    s += [f'w "RECHECKEND {nonce}",!', "h"]
    return "\n".join(s) + "\n"


def lock_count(query="%SYS.LockQuery:List"):
    """Sets alive, locks and lq for pid. lq=ok only if the filtered query ran and every Next() came back
    with a good status; a bad one stops the loop before its row is read. query is a test hook."""
    return ('set alive=$data(^$JOB(pid))#2,locks=0,lq="err",rs=##class(%ResultSet).%New(' + q(query) + '),sc=rs.Execute("P"_pid) '
            "if sc { for { set more=rs.Next(.sc) quit:'sc  quit:'more  "
            "set:(\",\"_rs.Get(\"Owner\")_\",\")[(\",\"_pid_\",\") locks=locks+1 } set:sc lq=\"ok\" }")


def job_script(pid, start, kill):
    """Is IRIS job pid still there, holding locks? With kill, terminate it and wait, but only if pid is
    still the job the session recorded (StartTimeUTC and namespace): the pid may have been reused."""
    if kill and not start:
        raise ValueError("no StartTimeUTC for the job: will not terminate by pid alone")
    # %OpenId of an id this process still holds returns the old object, so p is dropped after each read
    ident = ('set cur="" kill p set p=##class(%SYS.ProcessQuery).%OpenId(pid) '
             'set:$isobject(p) cur=$translate(p.StartTimeUTC," ","T")_"|"_p.NameSpace kill p')
    count = lock_count()
    s = ['set $namespace="%SYS"', f"set pid={int(pid)},want={q(str(start) + '|SC')}", count, ident,
         'w "JOB ",pid," alive=",alive," match=",$select(cur="":"?",cur=want:1,1:0)," locks=",locks," lq=",lq,!']
    if kill:
        s += [f'if alive {{ {ident} if cur=want {{ set rc=$system.Process.Terminate(pid) w "TERM ",pid," rc=",rc,! '
              "for i=1:1:60 { quit:'$data(^$JOB(pid))  hang 0.5 } } "
              'else { w "SKIP ",pid," is ",$select(cur="":"unknown",1:cur),", recorded ",want,", not terminated",! } }']
    s += [count, 'w "AFTER ",pid," alive=",alive," locks=",locks," lq=",lq,!', 'w "JOBEND ",pid,!', "h"]
    return "\n".join(s) + "\n"


def parse_ident(text, nonce):
    """(pid, StartTimeUTC) from a complete MIXJOB line, else None; a cut-off line is not trusted."""
    for l in text.split("\n"):
        t = l.split(" ")
        if len(t) == 5 and t[:2] == ["MIXJOB", nonce] and t[2].isdigit() and t[3] and t[4] == "MIXJOBOK":
            return t[2], t[3]
    return None


def job_gone(rc, text, pid):
    """True only if the probe session exited 0, printed its exact JOBEND line, and its AFTER line, read
    alone, says the job is gone with zero locks from a lock query that succeeded."""
    lines = text.split("\n")
    if rc != 0 or f"JOBEND {pid}" not in lines:
        return False
    after = [l.split(" ") for l in lines if l.startswith(f"AFTER {pid} ")]
    if len(after) != 1 or len(after[0]) != 5:
        return False
    got = dict(kv.split("=", 1) for kv in after[0][2:] if "=" in kv)
    return got == {"alive": "0", "locks": "0", "lq": "ok"}


def run(cmd, stdin=None, timeout=60):
    """(exit code, stdout); exit code None on a timeout."""
    try:
        p = subprocess.run(cmd, input=stdin, capture_output=True, text=True, timeout=timeout)
        return p.returncode, p.stdout.replace("\r", "")
    except subprocess.TimeoutExpired as e:
        return None, (e.stdout or b"").decode(errors="replace") if isinstance(e.stdout, bytes) else (e.stdout or "")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dataset", required=True)
    ap.add_argument("--container", required=True)
    ap.add_argument("--timeout", type=int, default=600, help="seconds for the IRIS session")
    ap.add_argument("--scratch-instance", action="store_true", help="confirm this instance is disposable")
    ap.add_argument("--stall", type=int, default=0, help="test hook: hang this many seconds after the inserts")
    ap.add_argument("--fault", choices=["jobfile", "stdout", "diag"], help="test hook, see session_script")
    a = ap.parse_args()
    if not a.scratch_instance:
        sys.exit("writes fixture rows into SC_Data until it rolls back; run it on a scratch instance with --scratch-instance")
    nonce = secrets.token_hex(6)
    out, jobf = files(nonce)
    session = ["docker", "exec", "-i", a.container, "iris", "session", "IRIS", "-U", "SC"]
    bad, raw, lines, sess_rc = 0, "", [], None
    try:
        sess_rc, text = run(session, session_script(nonce, DATES, a.stall, a.fault), a.timeout)
        lines = text.split("\n")
        if sess_rc != 0:
            print(f"   iris session {'timed out' if sess_rc is None else 'exit ' + str(sess_rc)}"); bad += 1
        if sess_rc is not None:
            rc, raw = run(["docker", "exec", a.container, "cat", out])
            if rc != 0:
                print(f"   reading {out}: exit {rc}"); bad += 1
    finally:
        # the IRIS job outlives a killed client; nothing is cleaned or re-counted until it is gone
        ident = parse_ident("\n".join(lines), nonce)
        if ident is None:
            rc, t = run(["docker", "exec", a.container, "cat", jobf])
            ident = parse_ident(t, nonce) if rc == 0 else None
            if ident:
                print(f"   job identity from {jobf} (not on stdout)")
        pid, start = ident or (None, None)
        gone = False
        if any(l.startswith(("NOJOBFILE", "NOTSTART")) for l in lines):
            print("   identity file not written, session stopped before TSTART:",
                  next(l for l in lines if l.startswith(("NOJOBFILE", "NOTSTART")))); bad += 1
        if pid is None:
            print(f"   job identity unknown ({jobf} unreadable or incomplete): cannot confirm the session ended, files left in place"); bad += 1
        else:
            if sess_rc is None:
                _rc, t = run(session, recheck_script(nonce))
                seen = sum(1 for l in t.split("\n") if l.startswith("EXACT ") and l.split()[3] not in ("0", "?"))
                print(f"   before cleanup: {seen} of {len(uids())} fixture uids visible from a second session")
            # a session that halted by itself is not killed: its pid may already belong to another job
            rc, t = run(session, job_script(pid, start, kill=sess_rc != 0))
            for l in t.split("\n"):
                if l.startswith(("JOB ", "TERM ", "SKIP ", "AFTER ")):
                    print("  ", l)
            gone = job_gone(rc, t, pid)
            if not gone:
                print(f"   IRIS job {pid} still running or not checked: files left in place"); bad += 1
        if gone:
            rc, _ = run(["docker", "exec", a.container, "rm", "-f", out, jobf])
            if rc != 0:
                print(f"   could not remove {out} in {a.container}: exit {rc}"); bad += 1
            rc, t = run(["docker", "exec", a.container, "sh", "-c", f"ls {out} {jobf} 2>/dev/null | wc -l"])
            if rc != 0 or t.strip() != "0":
                print(f"   files still in {a.container}: {t.strip()}"); bad += 1
            # a second session: the rolled-back uids must be gone, compared exactly
            rc, text = run(session, recheck_script(nonce))
            exact = [l.split() for l in text.split("\n") if l.startswith("EXACT ")]
            left = [f"{t[1]} {t[2]}={t[3]}" for t in exact if t[3] != "0"]
            ok = rc == 0 and f"RECHECKEND {nonce}" in text and len(exact) == len(uids()) and not left
            print(f"   second session, {len(exact)} fixture uids by %EXACT: {'none left' if ok else 'FAILED ' + str(left or text[-300:])}")
            bad += not ok
    ins = [l for l in lines if l.startswith("INS ")]
    failed = [l for l in ins if l.split()[3] != "0"]
    want = sum(len(r) for _n, r in FIXTURE)
    print(f"   fixture rows inserted in one transaction: {len(ins) - len(failed)} of {want}")
    for l in failed + [l for l in lines if l.startswith(("ERR", "NOFILE")) or "<" in l and "ERROR" in l.upper()]:
        print("  ", l); bad += 1
    if len(ins) != want or f"MIXEND {nonce}" not in lines:
        print("   session did not finish:", "\n".join(lines[-15:])); sys.exit(1)
    got = {}
    for l in raw.split("\n"):
        parts = l.split(" ", 4)
        if len(parts) == 5 and parts[0] == "OUT" and parts[1] == nonce:
            got[(parts[2], parts[3])] = json.loads(parts[4])
    with tempfile.TemporaryDirectory() as tmp:
        data = augment(a.dataset, os.path.join(tmp, "dataset"))
        for d in DATES:
            day = date.fromisoformat(d)
            sc, lt, pr = got.get(("scorecard", d)), got.get(("leadtimes", d)), got.get(("porisk", d))
            plan, lots = got.get(("plan", d)), got.get(("lots", d))
            if None in (sc, lt, pr, plan, lots):
                print("  ", d, "missing output"); bad += 1; continue
            bad = compare(f"{d} scorecard", scorecard(data, day), sc, "supplier", FIELDS, bad)
            bad = compare(f"{d} lead times", lead_times(data, day), lt, "supplier", LEAD_FIELDS, bad)
            bad = compare(f"{d} p90 risk", po_risk(data, day), pr, "po", RISK_FIELDS, bad)
            mine = [r["po"] for r in pr if r["supplier"] == SUP]
            row = next((r for r in sc if r["supplier"] == SUP), {})
            # products: GET /lot/plan and the dashboard's lot card, exact-case ids and the 21-day rule
            items = {r["item"]: r for r in plan.get("plan", [])}
            blocked = {r["item"] for r in lots.get("itemsBlocked", [])}
            for prod in ("Prod-Mixed-1", "prod-mixed-2"):
                want_lot = expected_lot(prod, d)
                got_lot = (items.get(prod, {}).get("lot") or {}).get("lotId")
                ok = prod in items and got_lot == want_lot and (prod in blocked) == (want_lot is None) and (want_lot or items[prod].get("reason"))
                if not ok:
                    print("  ", d, prod, "lot", got_lot, "want", want_lot, "blocked", prod in blocked, items.get(prod, {}).get("reason")); bad += 1
            print(f"   {d}: {SUP} scorecard delivered {row.get('delivered')} posAffected {row.get('posAffected')} "
                  f"${row.get('poValueAffected')}; lead receipts {next((r['receipts'] for r in lt if r['supplier'] == SUP), 0)}; risk {mine}; "
                  f"lots Prod-Mixed-1 {expected_lot('Prod-Mixed-1', d)}, prod-mixed-2 blocked {'prod-mixed-2' in blocked}")
    ok = not any(x in raw for x in ("SUP-MIXED-A", "PO-MIX-0", "PROD-MIXED-", "SHP-MIX-0"))
    print("  ", "ok  " if ok else "FAIL", "no upper-cased fixture id in any output"); bad += not ok
    twins = {(t[1], t[2]): t[3] for t in (l.split() for l in lines if l.startswith("TWIN "))}
    for table, cols in TWINS:
        code = twins.get((table, cols["uid"]))
        ok = code == "-119"
        print("  ", "ok  " if ok else "FAIL", f"upper-case twin {table} {cols['uid']} refused by SCO's unique index: SQLCODE {code}")
        bad += not ok
    left = [l for l in lines if l.startswith("LEFT ")]
    tl = next((l for l in lines if l.startswith("TLEVEL")), "TLEVEL ?")
    print(f"   after rollback, same session: {tl}, fixture rows left {sum(int(l.split()[2]) for l in left)} in {len(left)} tables")
    if tl != "TLEVEL 0" or any(l.split()[2] != "0" for l in left) or len(left) != len(FIXTURE):
        bad += 1
    print("mismatches:", bad)
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()
