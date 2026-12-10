/// What setup/install_api.sh runs while it holds ^HolidayRush("loadLock"): compile the package,
/// copy the dashboard files, build the cubes, then roles, users, web apps, TLS, task and production.
/// It used to be terminal lines, each in its own try. A terminal skips a whole line that fails
/// to parse and runs the next one, and a bare zn that fails leaves the next line in the wrong
/// namespace. Here one catch takes any error, Run returns 1 only after the last step, and the
/// %SYS parts switch with new $namespace so the caller is back in SC however they end.
/// This file lives in setup/, not src/: Run's LoadDir recompiles src/, and recompiling the class
/// that is running it would be asking for trouble.
Class HolidayRush.Installer
{

/// src: the per-run dir install_api.sh copied src/ and web/ into. tag: that dir's name; the
/// SRCDONE line carries it so the host only acts on this run's lines.
ClassMethod Run(src As %String, tag As %String) As %Boolean
{
    set ok = 0, step = "lock", locked = 0
    try {
        // the caller already holds it; taking it again keeps Run safe to call on its own
        lock +^HolidayRush("loadLock"):5
        if '$test { write "INSTERR loadLock busy",! quit }
        set locked = 1

        set step = "WEBDIR"
        // setup.sh makes it once; IRIS can't (/usr/irissys/csp is 555)
        if '##class(%File).DirectoryExists("/usr/irissys/csp/holidayrush") {
            write "/usr/irissys/csp/holidayrush is missing: run setup/setup.sh, or create it owned by 51773",!
        }
        do ..Check("WEBDIR", ##class(%File).DirectoryExists("/usr/irissys/csp/holidayrush"))
        set step = "LOAD"
        do ..Check("LOAD", $system.OBJ.LoadDir(src_"/src", "ck", , 1))
        // an overwrite copy into the dir the UI app serves, not emptied first: a browser never finds it half empty
        set step = "WEB"
        do ..Check("WEB", ##class(%File).CopyDir(src_"/web", "/usr/irissys/csp/holidayrush", 1))
        write !, "SRCDONE=1 ", tag, !

        set step = "CUBE"
        do ..Check("CUBE", ##class(%DeepSee.Utils).%BuildCube("HolidayRushSupplierDelivery", 0, 0))
        set step = "HCUBE"
        do ..Check("HCUBE", ##class(HolidayRush.HumidityCube).Refresh())
        set step = "ICUBE"
        do ..Check("ICUBE", ##class(HolidayRush.InventoryCube).Refresh())
        set step = "SCUBE"
        do ..Check("SCUBE", ##class(HolidayRush.SalesOrderCube).Refresh())
        // compiling HolidayRush.BI imported the pivots and the dashboard; count them
        set step = "BI"
        set rs = ##class(%SQL.Statement).%ExecDirect(, "SELECT COUNT(*) FROM %DeepSee_UserLibrary.FolderItem WHERE fullName %STARTSWITH 'HolidayRush/'")
        do rs.%Next()
        do ..Check("BI", rs.%GetData(1) = 6)
        set step = "SCOCUBES"
        do ..Check("SCOCUBES", ..ScoCubes())

        set step = "ROLES"
        do ..Check("ROLES", ..Security())
        set step = "GRANT"
        set rs = ##class(%SQL.Statement).%ExecDirect(, "GRANT SELECT ON SCHEMA HolidayRush TO HolidayRush_Read")
        do ..Check("GRANT", rs.%SQLCODE '< 0)
        set step = "WEBAPP"
        do ..WebApps()
        // after TLS: the service fires once as soon as it starts
        set step = "PROD"
        do ..Check("PROD", ##class(HolidayRush.Interop.Install).Production(3600))
        set ok = 1
    } catch e {
        set ok = 0
        // formatting the error must not throw past here either
        try { write !, "ERROR at ", step, ": ", e.DisplayString(), ! } catch { write !, "ERROR at ", step, !  }
    }
    lock:locked -^HolidayRush("loadLock")
    quit ok
}

/// Print KEY=status for the host and stop the run on anything but 1.
ClassMethod Check(key As %String, sc) [ Private ]
{
    write key, "=", sc, !
    quit:sc=1
    // a plain 0 from a comparison is not a %Status and has nothing to decode
    if $listvalid(sc), $listlength(sc), $system.Status.IsError(sc) write "  ", $system.Status.GetErrorText(sc), !
    throw ##class(%Exception.General).%New("STEP", 0, , key_" returned "_sc)
}

/// SCO's own cubes on the 17 tables, so they never show rows a reset deleted.
/// Right after a reset SCO's own SC_MasterTask may be syncing one of them and %BuildCube returns
/// #20005 (cube lock busy) instead of waiting: only that error is retried, 10 s apart, 12 tries.
ClassMethod ScoCubes() As %Status [ Private ]
{
    set sc = 1
    for c = "SalesOrderCube", "SalesOrderLineCube", "SalesShipmentCube", "SupplyShipmentCube", "ProductInventoryCube" {
        for att = 1:1:12 {
            set sc = ##class(%DeepSee.Utils).%BuildCube(c, 0, 0)
            quit:sc=1
            write "SCOCUBE ", c, " try ", att, ": ", $system.Status.GetErrorText(sc), !
            quit:att=12
            quit:(","_$system.Status.GetErrorCodes(sc)_",")'[",20005,"
            hang 10
        }
        quit:sc'=1
    }
    quit sc
}

/// Resources, roles and the demo users, in %SYS. Throws on the first failure.
ClassMethod Security() As %Status [ Private ]
{
    new $namespace
    set $namespace = "%SYS"
    // roles before the web app that maps them: viewers read, operators also run alerts and pulls
    if '##class(Security.Resources).Exists("HolidayRush_Write") {
        $$$ThrowOnError(##class(Security.Resources).Create("HolidayRush_Write", "Run HolidayRush alerts, weather pulls and loads", ""))
    }
    // the web app's own resource: a valid login without a HolidayRush role gets nowhere
    if '##class(Security.Resources).Exists("HolidayRush_Access") {
        $$$ThrowOnError(##class(Security.Resources).Create("HolidayRush_Access", "Use /holidayrush/api", ""))
    }
    // SC:RW for readers too: SCO's KPI engine caches every result in ^DeepSee.Cache.* inside the SC database,
    // and with R only, sam's dashboard tiles came back <PROTECT>. Writes stay closed at the SQL grant
    // (SELECT only) and at the REST routes (HolidayRush_Write); sam has no way in to run code.
    set r("HolidayRush_Read") = $lb("%DB_SC:RW,%DB_IRISTEMP:RW,%DB_IRISLOCALDATA:R,%DB_IRISLIB:R", "SC_SC_Dictionary_Select,SC_SC_KPI_Select")
    set r("HolidayRush_Write") = $lb("%DB_SC:RW,%DB_IRISTEMP:RW,%DB_IRISLOCALDATA:R,%DB_IRISLIB:R,HolidayRush_Write:U", "SC_SC_Dictionary_All,SC_SC_KPI_Select")
    set r("HolidayRush_Viewer") = $lb("HolidayRush_Access:U", ""), r("HolidayRush_Operator") = $lb("HolidayRush_Access:U", "")
    set n = ""
    for {
        set n = $order(r(n))
        quit:n=""
        kill q
        set q("Resources") = $li(r(n), 1), q("GrantedRoles") = $li(r(n), 2)
        if ##class(Security.Roles).Exists(n) { $$$ThrowOnError(##class(Security.Roles).Modify(n, .q)) }
        else { $$$ThrowOnError(##class(Security.Roles).Create(n, "HolidayRush", q("Resources"), q("GrantedRoles"))) }
    }
    // demo accounts for a local install; the README says to change them
    // nobody (password holiday) holds no HolidayRush role: the "logged in but not let in" check
    for u = "sam:HolidayRush_Viewer", "ops:HolidayRush_Operator", "nobody:" {
        continue:##class(Security.Users).Exists($piece(u, ":"))
        $$$ThrowOnError(##class(Security.Users).Create($piece(u, ":"), $piece(u, ":", 2), "holiday"))
    }
    quit 1
}

/// /holidayrush/api, /holidayrush/ui, Analytics on /csp/sc, the TLS config and the fallback task, in %SYS.
ClassMethod WebApps() [ Private ]
{
    new $namespace
    set $namespace = "%SYS"
    set p("DispatchClass") = "HolidayRush.LotApi", p("NameSpace") = "SC", p("Enabled") = 1, p("AutheEnabled") = 32
    set p("MatchRoles") = "HolidayRush_Viewer:HolidayRush_Read,HolidayRush_Operator:HolidayRush_Read:HolidayRush_Write"
    set p("Resource") = "HolidayRush_Access"
    do ..Check("WEBAPP", ..PutApp("/holidayrush/api", .p))
    kill p
    set p("Path") = "/usr/irissys/csp/holidayrush/", p("NameSpace") = "SC", p("Enabled") = 1, p("AutheEnabled") = 64
    set p("ServeFiles") = 1, p("Recurse") = 0, p("CSPZENEnabled") = 0
    do ..Check("UI", ..PutApp("/holidayrush/ui", .p))
    // the User Portal and /api/deepsee only serve a namespace whose default web app has Analytics on
    kill p
    set p("DeepSeeEnabled") = 1
    do ..Check("BIAPP", ##class(Security.Applications).Modify("/csp/sc", .p))
    set sc = 1
    if '##class(Security.SSLConfigs).Exists("HolidayRushTLS") {
        set t("Enabled") = 1
        set sc = ##class(Security.SSLConfigs).Create("HolidayRushTLS", .t)
    }
    do ..Check("TLS", sc)
    set rs = ##class(%SQL.Statement).%ExecDirect(, "SELECT ID FROM %SYS.Task WHERE TaskClass = 'HolidayRush.HumidityTask'"), sc = 1
    if rs.%SQLCODE < 0 { set sc = $$$ERROR($$$GeneralError, "task lookup SQLCODE="_rs.%SQLCODE) }
    elseif 'rs.%Next() {
        set k = ##class(%SYS.Task).%New(), k.Name = "HolidayRush humidity feed", k.NameSpace = "SC", k.TaskClass = "HolidayRush.HumidityTask"
        set k.TimePeriod = 0, k.TimePeriodEvery = 1, k.DailyFrequency = 1, k.DailyFrequencyTime = 0, k.DailyIncrement = 60
        set k.DailyStartTime = 0, k.DailyEndTime = 86399
        set sc = k.%Save()
    }
    do ..Check("TASK", sc)
}

ClassMethod PutApp(name As %String, ByRef p) As %Status [ Private ]
{
    quit $select(##class(Security.Applications).Exists(name): ##class(Security.Applications).Modify(name, .p), 1: ##class(Security.Applications).Create(name, .p))
}

}
