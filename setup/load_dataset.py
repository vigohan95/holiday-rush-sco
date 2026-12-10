"""Load the CrunchCo contest CSVs into SCO's own SC_Data tables.

The shipped headers are not SC_Data column names (LocationId vs siteLocationId,
UoM vs quantityUom, DeliveryDate vs actualTimeOfArrival), so every file gets an
explicit column map. Each CSV is rewritten with target column names in a host temp
dir, copied into the container with `docker cp` (the host user may not be able to
write the /external mount, which belongs to IRIS's uid), then IRIS `LOAD DATA` reads it. Files load in
foreign-key order, and the script prints a source-vs-table row count per table
so a silent reject (LOAD DATA reports Complete even when it drops rows) shows up.

Everything that writes runs in one call to HolidayRush.Loader.Load (compiled from the stage
dir, so one error stops it), inside one IRIS session holding LOCK ^HolidayRush("loadLock"):
the optional reset, the empty-tables check, the 17 loads and the completed-load marker.
Killing this script doesn't stop a LOAD DATA already running in IRIS, but that session
keeps the lock until it ends, so a second run or a reset in the meantime is refused
instead of writing next to it. The staged CSVs stay until that session removes them:
the script only deletes them when the session never got the lock or reported its result.
install_api.sh takes the same lock while it compiles and builds cubes.

A load only starts when all 17 tables are empty. Rows already in some of them mean an
earlier load stopped halfway (or someone else's data), and the script lists the tables
and stops rather than load on top. A table passes only if LOAD DATA returns SQLCODE 0
and the row count equals the CSV's. When all 17 pass, a fingerprint of what was loaded
(loader format, target table, the staged CSV with its target column header) goes into
^HolidayRush("load"), and later runs that would load exactly the same thing skip it.
A reset deletes the 17 tables and the marker in one transaction and rolls back on the
first failure. SCO's own tables (MfgOrder, ProductSupplier, ...) have foreign keys into the
17 that a DELETE does not enforce, so a reset is refused while any of those tables has rows,
and refused outright if one of those keys would cascade or set null.

    python3 load_dataset.py --dataset ../dataset --container ce-sco-1
    python3 load_dataset.py --dataset ../dataset --container ce-sco-1 --reset   # empty the 17 tables, then load
"""
import argparse
import csv
import hashlib
import json
import os
import re
import secrets
import shutil
import subprocess
import sys
import tempfile

# (csv file, SC_Data table, {csv header: [target columns]})
PLAN = [
    ("locations", "Location", {
        "ID": ["uid"], "Name": ["name"], "Type": ["type"], "Status": ["status"],
        "Street": ["street"], "City": ["city"], "State": ["stateProvince"],
        "Country": ["country"], "Zip": ["postalCode"], "Coordinates": ["coordinates"]}),
    ("carriers", "Carrier", {
        "ID": ["uid"], "Name": ["name"], "Type": ["type"], "Status": ["status"]}),
    ("customers", "Customer", {
        "ID": ["uid"], "Name": ["name"], "Type": ["type"], "Status": ["status"],
        "PrimaryLocation": ["primaryLocationId"]}),
    ("suppliers", "Supplier", {
        "ID": ["uid"], "Name": ["name"], "Type": ["type"], "Status": ["status"],
        "PrimaryLocation": ["primaryLocationId"]}),
    ("products", "Product", {
        "ID": ["uid"], "Name": ["name"], "Type": ["type"], "Brand": ["productBrand"],
        "Category": ["productCategory"], "Family": ["productFamily"]}),
    ("BOM", "BOM", {
        "bomid": ["uid"], "ProductId": ["productId"], "ItemId": ["itemId"],
        "Parent Item Id": ["parentItemId"], "Quantity": ["quantity"],
        "Unit of Measure": ["unitOfMeasure"], "Is Alternate": ["isAlternate"],
        "SubstituteFor": ["substituteFor"]}),
    ("productInventory", "ProductInventory", {
        "id": ["uid"], "LocationId": ["siteLocationId"], "ProductId": ["productId"],
        "Quantity": ["quantity"], "UoM": ["quantityUom"], "ExpirationDate": ["expirationDate"]}),
    ("inventoryThresholds", "InventoryThreshold", {
        "id": ["uid"], "LocationId": ["siteLocationId"], "ProductId": ["productId"],
        "UpperThreshold": ["quantityUpperThreshold"], "LowerThreshold": ["quantityLowerThreshold"]}),
    ("demandPlan", "DemandPlan", {
        "ID": ["uid"], "Product": ["productId"], "Location": ["locationId"],
        "StartDate": ["startDate"], "PeriodLength": ["timeFrameDays"],
        "Quantity": ["quantity"], "QuantityUOM": ["quantityUom"]}),
    ("purchaseOrders", "PurchaseOrder", {
        "ID": ["uid"], "SupplierId": ["supplierId"], "Status": ["orderStatus"],
        "PlacedDate": ["orderPlacedDate"], "ShipTo": ["shipToLocationId"],
        "OrderValue": ["orderValue"], "ValueCurrency": ["orderCurrency"],
        "RequestShipDate": ["requestedShipDate"], "RequestedDeliveryDate": ["requestedDeliveryDate"]}),
    ("purchaseOrderLines", "PurchaseOrderLine", {
        "ID": ["uid"], "OrderId": ["purchaseOrderId"], "lineNumber": ["lineNumber"],
        "ProductId": ["productId"], "Quantity": ["quantity"], "UoM": ["unitOfMeasure"],
        "Status": ["status"], "Value": ["value"], "Currency": ["valueCurrency"]}),
    ("supplyShipments", "SupplyShipment", {
        "ID": ["uid"], "SupplierId": ["supplierId"], "Status": ["status"],
        "CarrierID": ["carrierId"], "OriginId": ["originLocationId"],
        "DestinationId": ["destinationLocationId"], "ShipDate": ["actualShipDate"],
        "ETA": ["estimatedTimeOfArrival"],
        "DeliveryDate": ["actualTimeOfArrival", "deliveredDateTime"],
        "RequestedDeliveryDate": ["requestedTimeOfArrival"],
        "CommittedDeliveryDate": ["committedTimeOfArrival"],
        "TransportMode": ["transportMode"], "LatestCoordinate": ["latestCoordinate"]}),
    ("supplyShipmentLines", "SupplyShipmentLine", {
        "ID": ["uid"], "ShipmentId": ["supplyShipmentId"], "lineNumber": ["lineNumber"],
        "OrderLineId": ["purchaseOrderLineId"], "OrderId": ["purchaseOrderId"],
        "OrderLineNumber": ["purchaseOrderLineNumber"], "ProductId": ["productId"],
        "Quantity": ["quantityShipped"], "UoM": ["unitOfMeasure"]}),
    ("salesOrders", "SalesOrder", {
        "ID": ["uid"], "CustomerId": ["customerId"], "Status": ["orderStatus"],
        "PlacedDate": ["orderPlacedDate"], "ShipTo": ["shipToLocationId"],
        "OrderValue": ["orderValue"], "ValueCurrency": ["orderCurrency"],
        "RequestShipDate": ["requestedShipDate"], "RequestedDeliveryDate": ["requestedDeliveryDate"],
        "CommittedShipDate": ["committedShipDate"], "CommittedDeliveryDate": ["committedDeliveryDate"]}),
    ("salesOrderLines", "SalesOrderLine", {
        "ID": ["uid"], "OrderId": ["salesOrderId"], "lineNumber": ["lineNumber"],
        "ProductId": ["productId"], "Quantity": ["quantity"], "UoM": ["unitOfMeasure"],
        "Status": ["status"], "Value": ["value"], "Currency": ["valueCurrency"]}),
    ("salesShipments", "SalesShipment", {
        "ID": ["uid"], "CustomerId": ["customerId"], "Status": ["status"],
        "CarrierID": ["carrierId"], "OriginId": ["originLocationId"],
        "DestinationId": ["destinationLocationId"], "ShipDate": ["actualShipDate"],
        "ETA": ["estimatedTimeOfArrival"],
        "DeliveryDate": ["actualTimeOfArrival", "deliveredDateTime"],
        "RequestedDeliveryDate": ["requestedTimeOfArrival"],
        "CommittedDeliveryDate": ["committedTimeOfArrival"],
        "TransportMode": ["transportMode"], "LatestCoordinate": ["latestCoordinate"]}),
    ("salesShipmentLines", "SalesShipmentLine", {
        "ID": ["uid"], "ShipmentId": ["salesShipmentId"], "lineNumber": ["lineNumber"],
        "OrderLineId": ["salesOrderLineId"], "OrderId": ["salesOrderId"],
        "OrderLineNumber": ["salesOrderLineNumber"], "ProductId": ["productId"],
        "Quantity": ["quantityShipped"], "UoM": ["unitOfMeasure"]}),
]

BOOL_COLUMNS = {"isAlternate"}  # BIT: LOAD DATA rejects Yes/No


def cell(col, value):
    if col in BOOL_COLUMNS:
        return {"yes": "1", "true": "1", "no": "0", "false": "0"}.get(value.strip().lower(), value)
    return value


def stage(src, dst, mapping):
    with open(src, newline="", encoding="utf-8-sig") as f:
        rows = list(csv.DictReader(f))
    missing = [h for h in mapping if rows and h not in rows[0]]
    if missing:
        sys.exit(f"{src}: header(s) not in file: {missing}")
    cols = [(h, c) for h, targets in mapping.items() for c in targets]
    with open(dst, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow([c for _, c in cols])
        for r in rows:
            w.writerow([cell(c, r[h]) for h, c in cols])
    return [c for _, c in cols], len(rows)


# Bump when PLAN, cell() or staging changes, so a database loaded by an older loader
# is not mistaken for this one.
FORMAT = "hr-load/2"
LOCK = '^HolidayRush("loadLock")'
LOCK_WAIT = 5  # seconds
LOADER_CLS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src", "HolidayRush", "Loader.cls")


def iris(container, script, stream=False, check=True):
    """Run an ObjectScript session; with stream, echo our lines as they come and return them all.
    check=False returns (output, docker exit code) instead of exiting on a failed docker exec."""
    p = subprocess.Popen(["docker", "exec", "-i", container, "iris", "session", "IRIS", "-U", "SC"],
                         stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    p.stdin.write(script + "\nh\n")
    p.stdin.close()
    out = []
    for line in p.stdout:
        out.append(line)
        if stream:
            show(line)
    err = p.stderr.read()
    code = p.wait()
    if not check:
        return "".join(out) + err, code
    if code:
        sys.exit(f"docker exec into {container} failed (exit {code}): {(err or ''.join(out)).strip()[-300:]}")
    return "".join(out)


def show(line):
    # the session echoes a "SC>" prompt in front of written lines
    m = re.search(r"LOAD (\w+) SQLCODE=(-?\d+) ROWS=(\d*) WANT=(\d+) ?(.*)", line)
    if m:
        t, code, got, want, msg = m.groups()
        ok = code == "0" and got == want
        print(f"{'ok ' if ok else 'BAD'} {t:20s} csv={int(want):6d} table={got or '?':>6s} SQLCODE={code} {msg.strip()}", flush=True)
    for tag in ("LOADERR", "RESET", "LOCK ", "LOADEND", "BOX ", "HRRESULT"):
        if tag in line:
            print("   " + line[line.index(tag):].strip(), flush=True)


def esc(sql):
    return sql.replace(chr(34), chr(34) * 2)


def table_counts(container):
    """{table: rows} for the 17 tables, read in one session (no lock: for reports and tests)."""
    script = "\n".join(
        f'set c=##class(%SQL.Statement).%ExecDirect(,"SELECT COUNT(*) AS n FROM SC_Data.{t}") '
        f'if c.%SQLCODE {{ w "COUNT {t} ERR ",c.%SQLCODE,! }} else {{ d c.%Next() w "COUNT {t} ",c.%Get("n"),! }}'
        for _, t, _ in PLAN)
    out = iris(container, script)
    got = dict(re.findall(r"COUNT (\w+) (\d+)", out))
    missing = [t for _, t, _ in PLAN if t not in got]
    if missing:
        sys.exit(f"could not count {missing}: {out.strip()[-300:]}")
    return {t: int(n) for t, n in got.items()}


def marker(container):
    out = iris(container, 'w "MARK=",$get(^HolidayRush("load","sha")),!')
    m = re.search(r"MARK=(\w*)", out)
    return m.group(1) if m else ""


def fingerprint(stage_dir):
    """What gets loaded, not what the source files are: format, target table, staged bytes."""
    h = hashlib.sha256(FORMAT.encode() + b"\0")
    for name, table, _ in PLAN:
        h.update(f"{name}\0SC_Data.{table}\0".encode())
        with open(os.path.join(stage_dir, name + ".csv"), "rb") as f:
            h.update(f.read())  # header row = target columns, in load order
    return h.hexdigest()


FK_SQL = ("SELECT CONSTRAINT_SCHEMA,CONSTRAINT_TABLE_NAME,CONSTRAINT_NAME,UNIQUE_CONSTRAINT_TABLE,DELETE_RULE "
          "FROM INFORMATION_SCHEMA.REFERENTIAL_CONSTRAINTS WHERE UNIQUE_CONSTRAINT_SCHEMA='SC_Data'")


def fk_script(sql=FK_SQL):
    """FKEND only after the cursor ran out cleanly: a fetch that fails halfway ends %Next() the same
    way the last row does, so the status from %Next and the final SQLCODE (100) both get checked."""
    return (f'set r=##class(%SQL.Statement).%ExecDirect(,"{esc(sql)}") '
            'if r.%SQLCODE<0 { w "FKERR ",r.%SQLCODE," ",r.%Message,! } '
            'else { set sc=1 while r.%Next(.sc) { w "FK ",r.%GetData(1),"|",r.%GetData(2),"|",r.%GetData(3),"|",r.%GetData(4),"|",r.%GetData(5),! } '
            'if $system.Status.IsError(sc) { w "FKERR fetch ",$system.Status.GetErrorText(sc),! } '
            'elseif r.%SQLCODE\'=100 { w "FKERR fetch SQLCODE=",r.%SQLCODE," ",r.%Message,! } '
            'else { w !,"FKEND",! } }')


def parse_fks(out):
    if not re.search(r"^FKEND\s*$", out, re.M) or "FKERR" in out:
        return None
    return [l.strip().split("|") for l in re.findall(r"^(?:\S*>)?FK (\S.*)", out, re.M)]


def inbound_fks(container, sql=FK_SQL):
    """Foreign keys from tables outside the 17 into them (SCO 1.7.3 has dozens: MfgOrder, ProductSupplier, ...)."""
    ours = {t for _, t, _ in PLAN}
    out = iris(container, fk_script(sql))
    fks = parse_fks(out)
    if fks is None:
        sys.exit("could not read foreign keys before reset: " + out.strip()[-300:])
    return [f for f in fks if f[3] in ours and not (f[0] == "SC_Data" and f[1] in ours)]


def session_script(fp, box, reset, outside=(), nonce=""):
    """Take the lock, compile HolidayRush.Loader from the box, call Load once, release, then one
    result line. All the decisions are in Load (src/HolidayRush/Loader.cls): a terminal runs each
    line on its own and carries on past one that errors, a compiled method stops at the first error.
    The lock is taken here first so a run never recompiles the class under a running load.
    The lock and result lines carry this run's nonce and fingerprint and are matched as whole
    lines, so nothing Load or IRIS prints (an error text ending in "RC=10") can pass for them."""
    call = (f'set rc=##class(HolidayRush.Loader).Load("{fp}","{box}/plan.json","{box}",{int(bool(reset))},'
            f'"{",".join(outside)}","{FORMAT}")')
    return (f'set rc=1 lock +{LOCK}:{LOCK_WAIT} if \'$test {{ set rc=3 w !,"HRLOCK {nonce} busy",! }} '
            f'else {{ w !,"HRLOCK {nonce} held",! '
            f'set sc=$system.OBJ.Load("{box}/Loader.cls","ck-d") '
            f'if sc\'=1 {{ w "LOADERR compile ",$system.Status.GetErrorText(sc),! }} else {{ {call} }} '
            f'lock -{LOCK} }} '
            f'w !,"HRRESULT {nonce} {fp} RC=",rc,!')


def parse_session(out, nonce, fp):
    """(lock 'held' / 'busy' / None, rc or None) from this run's own whole lines only."""
    locks = re.findall(rf"^HRLOCK {re.escape(nonce)} (held|busy)\r?$", out, re.M)
    rcs = re.findall(rf"^HRRESULT {re.escape(nonce)} {re.escape(fp)} RC=(\d+)\r?$", out, re.M)
    lock = locks[0] if len(locks) == 1 else None
    rc = int(rcs[0]) if len(rcs) == 1 else None
    return lock, rc


def box_done(lock, rc):
    """Safe to delete the box only on this run's own word that no session reads it: its result
    line (Load is done, or never started), or a single busy line (the lock was never taken).
    No lock line, two of them, or a held lock with no result can mean a session still loading
    from it, and an early rm -rf would cut that load off mid-table."""
    return rc is not None or lock == "busy"


def write_plan(stage_dir, want, cols):
    with open(os.path.join(stage_dir, "plan.json"), "w", encoding="utf-8") as f:
        json.dump([{"name": name, "table": t, "cols": ",".join(cols[name]), "rows": want[t]}
                   for name, t, _ in PLAN], f)
    shutil.copy(LOADER_CLS, os.path.join(stage_dir, "Loader.cls"))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dataset", required=True)
    ap.add_argument("--container", default="ce-sco-1")
    ap.add_argument("--reset", action="store_true",
                    help="delete every row of the 17 tables first (demo instance only)")
    a = ap.parse_args()

    stage_dir = tempfile.mkdtemp(prefix="hr-load-")
    counts = {}
    for name, _, mapping in PLAN:
        counts[name] = stage(os.path.join(a.dataset, name + ".csv"), os.path.join(stage_dir, name + ".csv"), mapping)
    want = {t: counts[name][1] for name, t, _ in PLAN}
    cols = {name: counts[name][0] for name, _, _ in PLAN}
    fp = fingerprint(stage_dir)  # before plan.json and Loader.cls join the stage dir
    write_plan(stage_dir, want, cols)

    if a.reset:
        # NO ACTION: a row out there that points at ours makes the DELETE fail, and the
        # transaction rolls everything back. CASCADE / SET NULL would change those tables quietly.
        fks = inbound_fks(a.container)
        quiet = [f for f in fks if f[4].upper() not in ("NO ACTION", "RESTRICT")]
        if quiet:
            shutil.rmtree(stage_dir, ignore_errors=True)
            print("   not resetting: a delete here would also change tables outside the 17:")
            for s, t, name, target, rule in quiet:
                print(f"     {s}.{t} -> SC_Data.{target} ({name}, on delete {rule})")
            sys.exit(2)
        print(f"   {len(fks)} foreign keys from other tables into the 17, all NO ACTION/RESTRICT")
        # measured on SCO 1.7.3: a DELETE here does NOT fail when such a row exists (the
        # reference is left dangling), so the session refuses the reset if those tables have rows
        # cube fact tables are derived; setup.sh rebuilds every cube right after the load
        outside = sorted({f"{f[0]}.{f[1]}" for f in fks if f[1] != "Fact"})
    else:
        outside = []

    # a box per run, so a session still loading from an older one never reads half-copied files
    box = "/tmp/hr-load-" + fp[:8] + "-" + os.path.basename(stage_dir).split("-")[-1]
    for cmd in (["docker", "cp", stage_dir, f"{a.container}:{box}"],
                ["docker", "exec", "-u", "root", a.container, "chown", "-R", "51773:51773", box]):
        p = subprocess.run(cmd, capture_output=True, text=True)
        if p.returncode:
            shutil.rmtree(stage_dir, ignore_errors=True)
            sys.exit(f"{' '.join(cmd[:2])} failed: {(p.stderr or p.stdout).strip()[-300:]}")
    shutil.rmtree(stage_dir, ignore_errors=True)
    nonce = secrets.token_hex(8)
    # no finally: if this script dies, the box stays for whichever IRIS session may still be reading it
    out, code = iris(a.container, session_script(fp, box, a.reset, outside, nonce), stream=True, check=False)
    lock, rc = parse_session(out, nonce, fp)
    if box_done(lock, rc):
        subprocess.run(["docker", "exec", "-u", "root", a.container, "rm", "-rf", box], capture_output=True)
    else:
        print(f"   lost track of the IRIS session; it may still be loading from {box} and removes it\n"
              "   itself when done. A plain run that does not say busy (exit 3) only shows the lock was free at that\n"
              f"   moment: first check `docker exec {a.container} ps -ef` shows no iris session of yours\n"
              f"   still running, and only then: docker exec -u root {a.container} rm -rf {box}")
    if code:
        sys.exit(f"docker exec into {a.container} failed (exit {code}): {out.strip()[-300:]}")

    # Load's return code decides; the printed lines are only for people and for the details below
    if lock == "busy" and rc == 3:
        print(f"   another load holds {LOCK} in IRIS (a run still going, or one whose script was killed);\n"
              "   nothing was written. Wait for it to finish and run again.")
        sys.exit(3)
    if lock != "held":
        sys.exit("the IRIS session did not start the load: " + out.strip()[-300:])
    if rc is None:
        sys.exit("the load ended without a result from HolidayRush.Loader (see the lines above): " + out.strip()[-300:])
    if rc == 4:
        sys.exit("not resetting: deleting would leave those rows pointing at nothing; use a fresh instance")
    if rc == 5:
        sys.exit("reset failed and was rolled back; the 17 tables are as they were")
    if rc == 10:
        print(f"   already loaded: 17 tables, {sum(want.values())} rows, fingerprint {fp[:12]}")
        return
    if rc == 2:
        have = {t: int(n) for t, n in re.findall(r"HAVE (\w+) (\d+)", out)}
        m = re.search(r"MARK=(\w*) FORMAT=(\S*)", out)
        mark, fmt = (m.group(1), m.group(2)) if m else ("", "")
        print("   SC_Data already has rows, but not a complete load of this dataset:")
        for t in want:
            if have.get(t) != want[t]:
                print(f"     {t:20s} table={have.get(t, '?'):>6} csv={want[t]:6d}")
        if mark and fmt != FORMAT:
            print(f"     marker was written by an older loader ({fmt or 'hr-load/1'}); its fingerprint can't be compared")
        elif mark and mark != fp:
            print(f"     marker is for {mark[:12]}, this load would be {fp[:12]} (different CSVs or column map)")
        elif not mark:
            print("     no completed-load marker (a load stopped halfway, or one by an older version of this loader)")
        print("   Not loading on top of it. On a demo instance, empty the 17 tables and load again:\n"
              f"     python3 setup/load_dataset.py --dataset \"{a.dataset}\" --container {a.container} --reset\n"
              "   or from the top: RESET_DATA=1 sh setup/setup.sh")
        sys.exit(2)
    if rc != 0 or f"MARKED {fp}" not in out:
        sys.exit(1)
    print(f"   marked complete: fingerprint {fp[:12]}")


if __name__ == "__main__":
    main()
