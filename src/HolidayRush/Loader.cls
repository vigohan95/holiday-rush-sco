/// The locked part of setup/load_dataset.py: optional reset, empty check, 17 LOAD DATA, marker.
/// It used to be terminal lines, and a terminal skips a line that errors and runs the next
/// one, so a failed rollback or a line that didn't parse could still end in a marker.
/// Here any error lands in one catch, and the marker is written only after every table
/// is counted again and no transaction is open.
/// load_dataset.py copies this file in and compiles it before calling Load, because the
/// load runs before install_api.sh compiles the rest of the package.
Class HolidayRush.Loader
{

/// Return codes load_dataset.py acts on.
Parameter MARKED = 0;

Parameter FAILED = 1;

Parameter PARTIAL = 2;

Parameter BUSY = 3;

Parameter REFUSED = 4;

Parameter ROLLEDBACK = 5;

Parameter LOADED = 10;

/// The 17 contest tables in load order (parents first). A plan must list exactly these, in this
/// order: a plan one table short would load, recount and compare against the marker on a subset.
Parameter TABLES = "Location,Carrier,Customer,Supplier,Product,BOM,ProductInventory,InventoryThreshold,DemandPlan,PurchaseOrder,PurchaseOrderLine,SupplyShipment,SupplyShipmentLine,SalesOrder,SalesOrderLine,SalesShipment,SalesShipmentLine";

/// fp: fingerprint of what gets loaded. plan: JSON file, [{name, table, cols, rows}] in load order.
/// box: dir with the staged CSVs. reset: empty the 17 first. outside: tables (Schema.Table, comma
/// separated) with foreign keys into the 17 that a DELETE leaves dangling; any rows there refuse the reset.
/// Load removes box when it is done, still holding the lock: the caller can't tell whether a
/// session it lost touch with is still reading from it. Load never removes it without the lock.
ClassMethod Load(fp As %String, plan As %String, box As %String, reset As %Boolean = 0, outside As %String = "", format As %String = "") As %Integer
{
    set rc = ..#FAILED, locked = 0, opened = 0, phase = "start"
    // refuse before anything else: the cleanup below rolls back, and it must only ever roll back our own work
    if $tlevel {
        write "LOADERR caller has a transaction open ($TLEVEL=",$tlevel,"), not loading",!
        write "LOADEND TLEVEL=",$tlevel," RC=",rc,!
        quit rc
    }
    try {
        // the caller already holds it; taking it again keeps Load safe to call on its own
        lock +^HolidayRush("loadLock"):5
        if '$test { write "LOCK busy",! set rc = ..#BUSY quit }
        set locked = 1
        if ($length(fp) '= 64) || ($translate(fp, "0123456789abcdef") '= "") || (box '? 1"/tmp/hr-load-"1.(1AN,1"-",1"_")) {
            write "LOADERR bad fingerprint or box",! quit
        }
        set tables = ..ReadPlan(plan)
        set n = tables.%Size()

        if reset {
            set phase = "check outside"
            set used = ""
            for i = 1:1:$length(outside, ",") {
                set t = $piece(outside, ",", i)
                continue:t=""
                set c = ..Count(t)
                set:c used = used_" "_t_"="_c
            }
            if used '= "" { write "RESET refused, rows in tables that point at the 17:",used,! set rc = ..#REFUSED quit }
            set phase = "reset"
            tstart
            set opened = 1
            kill ^HolidayRush("load")
            for i = n-1:-1:0 {  // children before parents
                set t = tables.%Get(i).table
                set r = ##class(%SQL.Statement).%ExecDirect(, "DELETE FROM SC_Data."_t)
                if (r.%SQLCODE '= 0) && (r.%SQLCODE '= 100) {
                    throw ##class(%Exception.General).%New("DELETE", r.%SQLCODE, , t_" SQLCODE="_r.%SQLCODE_" "_r.%Message)
                }
                write "RESET deleted ",t," ",+r.%ROWCOUNT,!
            }
            tcommit
            set opened = 0
            if $tlevel { write "LOADERR $TLEVEL=",$tlevel," after commit",! quit }
            write "RESET emptied ",n," tables",!
        }

        set phase = "state"
        set total = 0, same = 1
        for i = 0:1:n-1 {
            set p = tables.%Get(i), have = ..Count("SC_Data."_p.table)
            set total = total + have
            write "HAVE ",p.table," ",have,!
            set:have'=p.rows same = 0
        }
        set mark = $get(^HolidayRush("load","sha")), fmt = $get(^HolidayRush("load","format"))
        write "MARK=",mark," FORMAT=",fmt,!
        if total {
            if same && (mark = fp) && (fmt = format) { write "STATE loaded",! set rc = ..#LOADED }
            else { write "STATE partial",! set rc = ..#PARTIAL }
            quit
        }

        // empty tables: whatever marker is left belongs to data that is gone; drop it before the
        // first LOAD DATA commits, so a load that stops halfway can't sit next to an old marker
        set phase = "load", bad = ""
        kill ^HolidayRush("load")
        for i = 0:1:n-1 {
            set p = tables.%Get(i)
            set sql = "LOAD DATA FROM FILE '"_box_"/"_p.name_".csv' INTO SC_Data."_p.table_
                " ("_p.cols_") USING {""from"":{""file"":{""header"":true}}}"
            set r = ##class(%SQL.Statement).%ExecDirect(, sql)
            set code = r.%SQLCODE, msg = r.%Message
            set got = $select(code=0:..Count("SC_Data."_p.table), 1:"")
            write "LOAD ",p.table," SQLCODE=",code," ROWS=",got," WANT=",p.rows," ",msg,!
            if (code '= 0) || (got '= p.rows) { set bad = p.table quit }
        }
        if bad '= "" { write "LOADERR stopped at ",bad,! quit }

        // every table again, from here, right before the marker
        set phase = "verify"
        for i = 0:1:n-1 {
            set p = tables.%Get(i), have = ..Count("SC_Data."_p.table)
            if have '= p.rows { set bad = p.table_" "_have_"/"_p.rows quit }
        }
        if bad '= "" { write "LOADERR recount differs at ",bad,! quit }
        if $tlevel { write "LOADERR $TLEVEL=",$tlevel," before marker",! quit }
        // the three nodes land together or not at all
        tstart
        set opened = 1
        set ^HolidayRush("load","sha") = fp, ^HolidayRush("load","format") = format
        set ^HolidayRush("load","at") = $zdatetime($ztimestamp, 3)
        tcommit
        set opened = 0
        write "MARKED ",^HolidayRush("load","sha"),!
        set rc = ..#MARKED
    } catch e {
        set rc = ..#FAILED
        write "LOADERR ",phase,": ",e.DisplayString(),!
    }
    // $TLEVEL was 0 on entry, so anything open now is ours
    if opened || $tlevel {
        try {
            trollback
            if phase = "reset" { write "RESET rolled back",! set rc = ..#ROLLEDBACK }
        } catch e2 {
            write "LOADERR rollback failed: ",e2.DisplayString(),!
        }
        // a transaction still open here would keep row locks and hide the deletes from others
        if $tlevel { write "LOADERR $TLEVEL=",$tlevel," after rollback",! set rc = ..#FAILED }
    }
    // only the session that held the lock knows nobody else is reading the box; a refusal
    // before the lock leaves it to load_dataset.py, which removes it on this run's result line
    do:locked ..DropBox(box)
    lock:locked -^HolidayRush("loadLock")
    // the level as this session sees it, printed by the session that did the work
    write "LOADEND TLEVEL=",$tlevel," RC=",rc,!
    quit rc
}

/// Only a per-run box under /tmp; anything else is left alone.
ClassMethod DropBox(box As %String)
{
    quit:box'?1"/tmp/hr-load-"1.(1AN,1"-",1"_")
    quit:'##class(%File).DirectoryExists(box)
    set ok = ##class(%File).RemoveDirectoryTree(box)
    write "BOX ",$select(ok:"removed",1:"NOT removed")," ",box,!
}

/// COUNT(*) that fails loudly: SQL error, no row, or a non-number all throw.
ClassMethod Count(table As %String) As %Integer
{
    if table '? 1.(1AN,1"_")1"."1.AN throw ##class(%Exception.General).%New("COUNT", 0, , "bad table name "_table)
    set r = ##class(%SQL.Statement).%ExecDirect(, "SELECT COUNT(*) AS n FROM "_table)
    if r.%SQLCODE < 0 throw ##class(%Exception.General).%New("COUNT", r.%SQLCODE, , table_" SQLCODE="_r.%SQLCODE_" "_r.%Message)
    set sc = 1
    if 'r.%Next(.sc) throw ##class(%Exception.General).%New("COUNT", 0, , table_" returned no row "_$system.Status.GetErrorText(sc))
    if $system.Status.IsError(sc) throw ##class(%Exception.StatusException).CreateFromStatus(sc)
    set c = r.%Get("n")
    if c '? 1.N throw ##class(%Exception.General).%New("COUNT", 0, , table_" count "_c)
    quit +c
}

/// Plan entries are checked against plain-name patterns, since they end up inside SQL.
ClassMethod ReadPlan(file As %String) As %DynamicArray
{
    set s = ##class(%Stream.FileCharacter).%New()
    set sc = s.LinkToFile(file)
    if $system.Status.IsError(sc) throw ##class(%Exception.StatusException).CreateFromStatus(sc)
    set a = ##class(%DynamicAbstractObject).%FromJSON(s)
    if 'a.%IsA("%DynamicArray") throw ##class(%Exception.General).%New("PLAN", 0, , "plan is not a list")
    set want = ..#TABLES, n = $length(want, ",")
    if a.%Size() '= n throw ##class(%Exception.General).%New("PLAN", 0, , "plan has "_a.%Size()_" tables, want "_n)
    for i = 0:1:n-1 {
        set p = a.%Get(i)
        if '$isobject(p) || (p.name '? 1.AN) || (p.table '? 1.AN) || (p.cols '? 1.AN.(1","1.AN)) || (p.rows '? 1.N) {
            throw ##class(%Exception.General).%New("PLAN", 0, , "bad plan entry "_i)
        }
        // same table at the same place: covers a missing, extra, repeated or reordered table
        if p.table '= $piece(want, ",", i+1) throw ##class(%Exception.General).%New("PLAN", 0, , "plan entry "_i_" is "_p.table_", want "_$piece(want, ",", i+1))
        if $data(seen(p.name)) throw ##class(%Exception.General).%New("PLAN", 0, , "file "_p.name_" listed twice")
        set seen(p.name) = ""
    }
    quit a
}

}
