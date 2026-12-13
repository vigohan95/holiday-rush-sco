/// Task 1 follow-through: one open issue per supplier, not one per late truck.
/// SCO's stock KPI issues open a ticket for every late shipment (673 on the 12-11 data),
/// which is noise for Sam. Here a run looks at each supplier's scorecard and keeps at most
/// one open issue per supplier: opened when the supplier crosses the line, refreshed on
/// later runs, closed with a note once the supplier is back over it. Running it twice
/// changes nothing the second time.
/// Issues are written to SC_Data.Issue with triggerType "KPI" and the KPI name below, the
/// same link the Workbench and Issue Management use to group KPI issues.
Class HolidayRush.SupplierAlerts
{

Parameter KPINAME = "HolidayRushSupplierOnTime";

/// Alert when the on-time rate is under this many percent.
Parameter THRESHOLD = 80;

/// ...or when at least this many loads are past their promise and still in transit.
Parameter OVERDUEMIN = 1;

/// ...or when at least this many open POs due today or later have placed date + the supplier's p90 lead time after their promise.
Parameter RISKMIN = 1;

/// Returns {"asOf","threshold","opened","refreshed","held","closed","open":[issues]}.
/// Only the snapshot day (SupplierKpi.DefaultAsOf) writes issues; any other date is a dry run that
/// reports what it would do, so replaying history can't rewrite the issues the dashboard shows.
ClassMethod Run(asOf As %String = "", threshold As %Numeric = "", overdueMin As %Integer = "", riskMin As %Integer = "") As %DynamicObject
{
    set snap = ##class(HolidayRush.SupplierKpi).DefaultAsOf()
    set:asOf="" asOf = snap
    set live = (asOf = snap)
    set:threshold="" threshold = ..#THRESHOLD
    set:overdueMin="" overdueMin = ..#OVERDUEMIN
    set:riskMin="" riskMin = ..#RISKMIN
    set out = {"asOf": (asOf), "dryRun": ('live), "threshold": (+threshold), "overdueMin": (+overdueMin), "riskMin": (+riskMin),
               "opened": 0, "refreshed": 0, "held": 0, "closed": 0}
    set:'live out.note = "only the "_snap_" snapshot writes issues; this date is a dry run"
    set would = []
    set rit = ##class(HolidayRush.LeadTime).AtRisk(asOf).%GetIterator()
    while rit.%GetNext(, .po) {
        if po.alreadyLate {
            // in-transit loads are already in overdueInTransit; a PO past its promise with no truck yet is not
            set:po.promiseFrom="requested" unshipped(po.supplier) = $get(unshipped(po.supplier)) + 1
            continue
        }
        set risk(po.supplier) = $get(risk(po.supplier)) + 1
        set:$get(riskTop(po.supplier))="" riskTop(po.supplier) = po.reason
    }
    set it = ##class(HolidayRush.SupplierKpi).Scorecard(asOf).%GetIterator()
    while it.%GetNext(.i, .row) {
        do row.%Set("posAtP90Risk", +$get(risk(row.supplier)))
        do row.%Set("unshippedPastPromise", +$get(unshipped(row.supplier)))
        set why = ..Breach(row, threshold, overdueMin, riskMin, .p90Only)
        set issue = ..OpenIssue(row.supplier)
        if why '= "" {
            if issue = "" {
                set out.opened = out.opened + 1
                if 'live { do would.%Push({"supplier": (row.supplier), "description": ($extract(row.name_": "_why, 1, 128))}) continue }
                set issue = ##class(SC.Data.Issue).%New()
                set issue.uid = ..NewUid("HR-"_row.supplier_"-"_$translate(asOf, "-"))
                set issue.triggerType = "KPI", issue.triggerObjectId = ..#KPINAME
                set issue.impactedObjectType = "Supplier", issue.impactedObjectId = row.supplier
                set issue.issueCategory = "Supplier on-time delivery", issue.status = "open"
            } else {
                set out.refreshed = out.refreshed + 1
                if 'live { do would.%Push({"supplier": (row.supplier), "description": ($extract(row.name_": "_why, 1, 128))}) continue }
            }
            // description is capped at 128 characters in SC_Data.Issue; the full card goes in issueData (512)
            set issue.description = $extract(row.name_": "_why, 1, 128)
            // p90Only and cleanRuns go first so they survive the 512 cut and can be read back with $find
            set data = {"p90Only": (+p90Only), "cleanRuns": 0, "asOf": (asOf), "target": (+threshold)}
            for k = "onTime", "delivered", "onTimePct", "recentOnTimePct", "avgDaysLate", "worstDaysLate", "overdueInTransit", "posAffected", "poValueAffected", "posAtP90Risk", "unshippedPastPromise" {
                do data.%Set(k, row.%Get(k))
            }
            // the worst at-risk PO, so the issue says why without another lookup
            set:$get(riskTop(row.supplier))'="" data.p90Worst = $extract(riskTop(row.supplier), 1, 90)
            set issue.issueData = $extract(data.%ToJSON(), 1, 512)
            set issue.severity = ..Severity(row), issue.urgency = ..Urgency(row)
            $$$ThrowOnError(issue.%Save())
        } elseif issue '= "" {
            // raised by p90 risk alone: one clean run only holds it, the second in a row closes it,
            // so a count bobbing around riskMin doesn't close and reopen the issue every run
            if $find(issue.issueData, """p90Only"":1,""cleanRuns"":0") {
                set out.held = out.held + 1
                if 'live { do would.%Push({"supplier": (row.supplier), "description": (issue.description)}) continue }
                set issue.issueData = $replace(issue.issueData, """cleanRuns"":0", """cleanRuns"":1")
                $$$ThrowOnError(issue.%Save())
                continue
            }
            set out.closed = out.closed + 1
            continue:'live
            set issue.status = "closed", issue.closeTime = $zdatetime($ztimestamp, 3)
            set issue.resolutionType = "noLongerValid"  // SCO VALUELIST: manual, bpl, noLongerValid
            set issue.resolutionNote = "Back within target as of "_asOf_": "_row.onTimePct_"% on time, "_row.overdueInTransit_" overdue in transit, "
                _row.unshippedPastPromise_" unshipped POs past promise, "_row.posAtP90Risk_" POs at p90 risk."
            $$$ThrowOnError(issue.%Save())
        }
    }
    set out.open = $select(live: ..List(), 1: would)
    quit out
}

/// uid is unique in SC_Data.Issue, and a supplier closed and breaching again on the same
/// as-of day would otherwise collide with its closed issue: suffix -2, -3, ...
ClassMethod NewUid(base As %String) As %String
{
    set uid = base, n = 1
    for {
        set rs = ##class(%SQL.Statement).%ExecDirect(, "SELECT COUNT(*) FROM SC_Data.Issue WHERE uid = ?", uid)
        quit:'(rs.%Next() && rs.%GetData(1))
        set n = n + 1, uid = base_"-"_n
    }
    quit uid
}

/// Empty string when the supplier is fine, otherwise a short reason, e.g.
/// "55.6% on time vs 80%, 3 overdue in transit, 119 POs hit".
ClassMethod Breach(row As %DynamicObject, threshold As %Numeric, overdueMin As %Integer, riskMin As %Integer = "", ByRef p90Only As %Boolean = 0) As %String
{
    set why = "", p90Only = 0
    if (row.onTimePct '= "") && (row.onTimePct < threshold) {
        set why = row.onTimePct_"% on time vs "_threshold_"%"
    }
    if row.overdueInTransit >= overdueMin {
        set why = why_$select(why = "": "", 1: ", ")_row.overdueInTransit_" overdue in transit"
    }
    if +row.unshippedPastPromise >= overdueMin {
        set why = why_$select(why = "": "", 1: ", ")_row.unshippedPastPromise_" unshipped POs past promise"
    }
    if (riskMin '= "") && (+row.posAtP90Risk >= riskMin) {
        set p90Only = (why = "")
        set why = why_$select(why = "": "", 1: ", ")_row.posAtP90Risk_" POs at p90 risk"
    }
    quit:why="" ""
    quit why_", "_row.posAffected_" POs hit"
}

/// SCO scale, 1 = most critical. Driven by how far under target the supplier is.
ClassMethod Severity(row As %DynamicObject) As %Integer
{
    quit:row.onTimePct="" 3
    quit $select(row.onTimePct < 60: 2, row.onTimePct < 70: 3, 1: 4)
}

/// Urgency follows what is late right now: loads still overdue in transit.
ClassMethod Urgency(row As %DynamicObject) As %Integer
{
    quit $select(row.overdueInTransit >= 3: 2, row.overdueInTransit >= 1: 3, 1: 4)
}

ClassMethod OpenIssue(supplier As %String) As SC.Data.Issue
{
    set rs = ##class(%SQL.Statement).%ExecDirect(, "SELECT ID FROM SC_Data.Issue WHERE triggerType = 'KPI' AND triggerObjectId = ? "
        _"AND impactedObjectId = ? AND LOWER(status) <> 'closed' ORDER BY ID DESC", ..#KPINAME, supplier)
    quit $select(rs.%Next(): ##class(SC.Data.Issue).%OpenId(rs.ID), 1: "")
}

/// Open supplier issues, most severe first.
ClassMethod List() As %DynamicArray
{
    set out = []
    set rs = ##class(%SQL.Statement).%ExecDirect(, "SELECT uid, impactedObjectId, severity, urgency, description FROM SC_Data.Issue "
        _"WHERE triggerType = 'KPI' AND triggerObjectId = ? AND LOWER(status) <> 'closed' ORDER BY severity, urgency, impactedObjectId", ..#KPINAME)
    while rs.%Next() {
        do out.%Push({"uid": (rs.uid), "supplier": (rs.impactedObjectId), "severity": (+rs.severity), "urgency": (+rs.urgency), "description": (rs.description)})
    }
    quit out
}

}
