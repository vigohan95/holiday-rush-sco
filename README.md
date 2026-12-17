# Holiday Rush: one warehouse, four answers

This add-on for InterSystems Supply Chain Orchestrator (SCO) Community Edition answers the four contest questions for warehouse `LOC-WARE-001`, as of the contest's "today", 2026-12-11:

1. Supplier on-time rate: a cube, an SCO Business KPI, and one SCO issue per late supplier (6 issues, where SCO's stock KPI opens 673, one per late load).
2. Which lot ships next: `GET /holidayrush/api/lot/next?item=PART006`, earliest expiry first, nothing within 21 days of expiry, and a reason when nothing ships.
3. Humidity alerts: an Interoperability business service pulls the US National Weather Service every hour and opens one SCO issue per warehouse when damp air is coming, hours before it arrives.
4. Dashboard: `http://localhost:52773/holidayrush/ui/dashboard.html`, one screen with three SCO Business KPIs, late sales orders, booked order value by product, the open HolidayRush issues, and the time of the last weather pull. An IRIS BI dashboard in the User Portal, installed with the code, shows the same 12-11 business snapshot. Its weekly humidity chart is built from the replayed readings, not the live pull, so those numbers differ from the tile; its open-issues table does include the live humidity issue when there is one. Each pivot supports drill-through to its shipments, lots, orders or readings.

On top of the four: `GET /holidayrush/api/sales/late` gives each of the 93 late sales orders a verdict and a brief reason: ship today, ship with another carrier, split, wait for parts, or nothing to pack because it is already on a truck. The dashboard lists them.

Install: `sh setup/setup.sh` (Docker, git, python3, curl). The setup script checks the dashboard's business numbers against the contest CSVs (the live weather is reported, not checked).

![Dashboard](docs/dashboard.png)

*Supplier, lot and order numbers are the 12-11 snapshot and match a fresh install. `33 of 225 readings` is how many of the NWS readings (observed hours plus forecast hours) were at or above 70% RH in the 10C drafty zone when the screenshot was taken; it will differ on your machine, or read `no value for live` before the first pull. The 8 open issues are the 6 supplier issues every install gets, a live `Humidity` issue that is open while a damp spell is under way or starts within 72 hours in the NWS data (and stays open if a later pull fails), and a `HumidityReplay` issue that appears after step 3 of *Check the four tasks yourself* below. That replay issue's `In 64 h` counts from the replay clock, 2026-12-15 13:00 UTC, set by the `POST /humidity/alerts?feed=replay&asOf=...` call in that step. A fresh install with dry weather shows 6 before step 3 and 7 after.*

## Install

You need Docker with the compose plugin (2.24.4 or newer), git, python3 and curl on a Linux or WSL2 shell, and internet access. Running, the two containers used about 1 GB of memory on our machine. The SCO image is about 1.6 GB compressed and the pull took 11 minutes on our line.

```sh
git clone https://github.com/vigohan95/holiday-rush-sco.git holiday-rush
cd holiday-rush
sh setup/setup.sh
```

What it does, in order:

1. Clones the official [SCO Community Edition compose](https://github.com/intersystems-community/sco-community-setup-example) into `.sco-ce/` and the [contest dataset](https://github.com/isc-chlangle/sc-developer-contest-setup) into `.contest-data/`, each at the commit the checks were written against (`CE_REF`, `DATA_REF` to override). The CSVs stay where the organizers publish them. `setup/compose.local.yml` is layered over the official compose: the web port listens on 127.0.0.1 only and the superserver port 1972 is not published.
2. Fixes two things that stop a fresh SCO CE from working: `external/` is created by Docker as root, so IRIS (uid 51773) can't write its data directory, and the shipped passwords are expired, so every REST call is a 401. Details in [setup/NOTES.md](https://github.com/vigohan95/holiday-rush-sco/blob/main/setup/NOTES.md).
3. Loads the 17 contest CSVs into SC_Data (30,938 rows, column names mapped explicitly). It loads only when all 17 tables are empty, and a table passes only if `docker exec` succeeds, `LOAD DATA` returns SQLCODE 0 and the row count matches the CSV; then the SHA-256 of the CSVs is stored in IRIS so a re-run skips the load. The renamed CSVs are written to a temp dir and `docker cp`'d into the container, so a normal user with Docker access is enough; no sudo.
4. Compiles the `HolidayRush` classes into the `SC` namespace (which imports the IRIS BI pivots and dashboard), builds four cubes, turns on Analytics for `/csp/sc`, publishes `/holidayrush/api` (password login) and `/holidayrush/ui` (static page, no data in it), adds three items to SCO's running production, and registers three Business KPIs.
5. Runs the checks below. Skip them with `SKIP_CHECKS=1 sh setup/setup.sh`.
6. Runs the supplier alerts once at the default target, so the 6 supplier issues are there when you open the dashboard.

Re-running is safe: a completed load is skipped, and a load that stopped halfway (some tables filled, no marker), or one made by an older version of the loader, makes the script list those tables and stop instead of loading on top. The whole load runs in one IRIS session holding a lock, so a second run started while a load is still going (even one whose script was killed) is refused without writing anything, and the install step (classes, cubes including SCO's own five on these tables, dashboard files, roles, web apps, production items) takes the same lock and writes nothing if it is held. On a demo instance, `RESET_DATA=1 sh setup/setup.sh` empties the 17 tables in one transaction and loads again; if anything goes wrong, the cleanest recovery is a fresh instance on an empty volume. Logins:

| User | Password | Can |
|---|---|---|
| `sam` | `holiday` | read everything on `/holidayrush/api` and the dashboard; every write is a 403 |
| `ops` | `holiday` | the above, plus run alerts, weather pulls and loads |
| `superuser` | `SYS` | SCO's admin, for the Management Portal |

`/holidayrush/api` requires the `HolidayRush_Access` resource, which only the two HolidayRush roles carry (the `nobody` account, password `holiday`, has neither and is refused at login), and grants nothing by itself: users holding `HolidayRush_Viewer` get `HolidayRush_Read` (SELECT on SC_Data and HolidayRush; read-write on the SC database, because SCO's KPI engine writes its result cache there and the dashboard tiles fail with `<PROTECT>` without it); `HolidayRush_Operator` also gets `HolidayRush_Write`, and every non-GET route checks for that resource. Change the passwords before putting this anywhere but your own machine.

Port 52773 must be free; the official compose also names its gateway container `webgateway`, so remove an older SCO install first.

## Verify

The setup script ends with these. Each one recomputes the answer from the CSVs in plain Python (`lot_selection.py`, `supplier_kpi.py`, `humidity.py`, `late_orders.py`, no IRIS) and compares:

| Script | What it compares |
|---|---|
| `setup/check_api.py` | next lot for every item, on 22 as-of dates including the day-21/day-22 edge |
| `setup/check_supplier.py` | supplier scorecard, 5 dates x 6 suppliers x 9 fields; lead times, 5 dates x 6 suppliers x 5 fields |
| `setup/check_alerts.py` | 6 supplier issues open on 12-11, a second run only refreshes, a 58% target with no overdue trigger closes 3 |
| `setup/check_humidity.py` | humidity episodes on 584 + 718 replayed hours, one open issue at a time, closing when dry |
| `setup/kpis.py check` | the three SCO KPIs, per supplier and per feed |
| `setup/check_overview.py` | every number on the dashboard except the live weather |
| `setup/check_late_orders.py` | the verdict, reason, lots to pull, shortages and carrier history of every late order, on 3 as-of dates (42, 93 and 212 orders) |
| `setup/check_stop_groups.py` | the stop groups from `/sales/groups` against a CSV-only reference (`stop_groups.py`), group by group (stops, diameter, orders, units, pick lines), at 45 and 50 km on the same 3 as-of dates; bad limits and dates are a 400 |
| `setup/check_bi.py` | the IRIS BI dashboard through `/api/deepsee`: each pivot cell against the CSVs, a drillthrough on "late" returns the 93 orders themselves, and (run last) the issues widget lists the 6 supplier issues |
| `setup/check_roles.py` | `sam` reads all 11 GET routes and gets 403 on all 4 write routes, `ops` can write, no login is 401, `sam` sees all three dashboard tiles and the same last weather pull as `superuser`, `sam` gets 403 from SCO's own data API |

Pure-Python tests: `python3 -m unittest discover -s . -q` (113 tests; the 3 contest-data tests in `test_stop_groups.py` skip until `setup.sh` has cloned the data into `.contest-data/`, or set `HR_DATASET`). `test_late_orders.py` runs the Embedded Python inside `src/HolidayRush/LateOrders.cls` itself, with the SQL stubbed, next to the CSV reference.

Not run by `setup.sh`, because it writes into SC_Data until it rolls back: `python3 setup/check_mixed_case.py --dataset .contest-data/dataset --container <sco container> --scratch-instance` adds a supplier, 7 POs, 6 shipments and 2 products whose ids are not all upper case (IRIS folds case in DISTINCT and GROUP BY), compares scorecard, lead times, p90 risk, lot plan and the lot card on 5 dates with the CSV reference, rolls back, and checks from a second session that none of the rows are left. The session writes its job id and start time to a file before it opens the transaction, and stops if it can't. If it times out, that job is terminated only while the pid still has the same start time and namespace, and (after one count of the rows a second session can still see) nothing is cleaned up or re-counted until a lock query that succeeded shows it gone with no locks. Two gaps remain: `StartTimeUTC` only has whole seconds, so a pid reused within the same second by another job in the same namespace looks the same; and the pid can still change hands between that check and `Terminate`, which takes only a pid. Use a scratch instance.

## Where to look

**Dashboard.** `http://localhost:52773/holidayrush/ui/dashboard.html`, sign in as `sam`. The three tiles on the left are read from SCO's own Business KPI engine (the call behind `/api/SC/scbi/v1/kpi/values`), the same numbers SCO's KPI list shows for the 12-11 snapshot. The page itself holds no data; it reads `GET /holidayrush/api/overview`, which needs the login.

**IRIS BI dashboard.** `http://localhost:52773/csp/sc/_DeepSee.UserPortal.DashboardViewer.zen?DASHBOARD=HolidayRush/Warehouse%20LOC-WARE-001.dashboard`, sign in as `superuser`. Five pivots and one KPI, all defined in `src/HolidayRush/BI.cls` and imported when it compiles, so nothing is clicked together by hand: on-time rate by supplier, shipments by supplier and status, lots by shelf state, late sales orders by customer, replayed humidity hours by week, and the open HolidayRush issues. Every pivot has a listing, so a selected cell opens the rows behind it; `check_bi.py` drills "late" through the same engine and gets the 93 orders. To change a pivot, open it in the Analyzer (`HolidayRush/` folder). `sam` stays on the HTML page; the BI portal is the admin path.

![IRIS BI dashboard](docs/bi-dashboard.png)

The humidity-by-week pivot shows weather data by [Open-Meteo.com](https://open-meteo.com/) ([CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)), every timestamp moved +364 days; [dataset/NOTICE.md](https://github.com/vigohan95/holiday-rush-sco/blob/main/dataset/NOTICE.md) has the details.

**Power BI report.** Open `bi/HolidayRush.pbip` in Power BI Desktop (free, Windows only; we used 2.160, Microsoft Store build) while SCO is running and press Refresh. The project is in the PBIR/TMDL format, so an older Desktop may refuse it; update it if so. It imports three API calls, `/supplier/scorecard`, `/supplier/porisk` and `/sales/late`, as `sam`. If Power BI asks how to sign in to `http://localhost:52773/`, pick Anonymous: the queries send the Basic header themselves, because IRIS answers a request without credentials with a bare 401 and no `WWW-Authenticate` challenge, so a Basic credential typed into Power BI is never sent (we tried that first). The API still needs the login; Anonymous only lets the query's own header through. The URL, user, password and snapshot date are Power Query parameters (Transform data > Edit parameters). The defaults are the local demo login; don't save a real password into `expressions.tmdl`.

Page *Suppliers* is for the first call of the morning: click a supplier bar and the cards and the PO table narrow to that supplier. The table puts its open POs already past their promise first, then the ones its own p90 lead time says will miss it. Page *Late orders* is the packing list: the 93 late orders with verdict and reason, filtered by clicking a verdict or a customer. The project is plain text (TMDL model, PBIR report), so it diffs like the rest of the repo. After a refresh on the 12-11 snapshot the model reads 57 POs at p90 risk, $178,040, 22 inbound loads past their promise and still on the road, 59.6% on time, and 93 / 82 / 11 late orders; we compared those and the per-supplier numbers with the API through the model's DAX engine, 36 of 36 equal.

![Power BI, Suppliers page with North Pole Confections selected](docs/powerbi-suppliers.png)

*North Pole Confections selected: 9 POs at p90 risk worth $21,993, 3 loads past promise, 55.6% on time.*

![Power BI, Late orders page](docs/powerbi-late-orders.png)

**Interoperability.** Management Portal, `http://localhost:52773/csp/sys/UtilHome.csp`, namespace `SC`, Interoperability > Configure > Production. SCO already runs `SC.Core.BP.SCDefaultProduction` there and a namespace runs one production at a time, so our three items are added to it, category `HolidayRush`:

- `HolidayRush Weather Service`: wakes every 3600 s (and once on start), asks for a pull, and only asks for an alert run if the pull worked.
- `HolidayRush NWS Weather`: calls api.weather.gov for the warehouse coordinates (grid CTP/109,38, station KCXY), stores observations and the hourly forecast, rebuilds the humidity cube.
- `HolidayRush Humidity Alerts`: opens, refreshes or closes the warehouse's humidity issue.

Each pull shows up in the Message Viewer as four messages. A failed pull is an error on both the operation and the service in the Event Log, and the open issue is left alone. If someone stops the production, a Task Manager job (`HolidayRush humidity feed`) takes over the hourly pull; while the service runs, it stands down.

**Issues.** SCO's issue list (`GET /api/SC/scdata/v1/issues`, or the Workbench): supplier issues have `triggerObjectId` `HolidayRushSupplierOnTime`, humidity issues `HolidayRushHumidity`.

**KPIs.** `GET /api/SC/scbi/v1/kpi/values/<name>`, add `?expandDimension=supplier` (or `feed`, `product`, ...) to split:

| KPI | Cube | Value on 12-11 |
|---|---|---|
| `HolidayRushSupplierOnTime` | `HolidayRushSupplierDelivery` | 994 of 1,667 delivered loads on time (60%) |
| `HolidayRushExpiringLots` | `HolidayRushInventory` | 62 of 119 in-stock lots expire within 21 days or already have (53%) |
| `HolidayRushDampHours` | `HolidayRushHumidity` | depends on the weather; replay set: 93 of 1,776 hours |

## Check the four tasks yourself

After `setup.sh` prints `Ready`, from the repository directory. `sam` only reads; `ops` may run the alert jobs.

```sh
B=http://localhost:52773/holidayrush/api
# 1. on-time rate per supplier, worst first, and the one issue per late supplier
curl -s -u sam:holiday "$B/supplier/scorecard?asOf=2026-12-11" | python3 -c 'import json,sys; [print(r["supplier"], r["onTimePct"], r["overdueInTransit"]) for r in json.load(sys.stdin)["suppliers"]]'
curl -s -u sam:holiday "$B/supplier/alerts" | python3 -c 'import json,sys; [print(i["uid"], i["description"]) for i in json.load(sys.stdin)["open"]]'
# 2. next lot to ship for one item, and for every item
curl -s -u sam:holiday "$B/lot/next?item=PART006&asOf=2026-12-11"; echo
curl -s -u sam:holiday "$B/lot/plan?asOf=2026-12-11" | python3 -c 'import json,sys; d=json.load(sys.stdin); print(d["shippable"], "of", d["items"], "items have a lot to ship")'
# 3. humidity: load the replay weather, run the rule as of 2026-12-15 13:00 UTC, list the open issue
curl -s -u ops:holiday -X POST -H "Content-Type: text/csv" --data-binary @dataset/humidity_LOC-WARE-001.csv "$B/humidity/readings"; echo
curl -sf -u ops:holiday -X POST "$B/humidity/alerts?feed=replay&asOf=2026-12-15%2013:00:00" > /dev/null || echo "alert run failed"
curl -s -u sam:holiday "$B/humidity/alerts?feed=replay" | python3 -c 'import json,sys; [print(i["uid"], i["description"]) for i in json.load(sys.stdin)["open"]]'
# 4. what the dashboard shows
curl -s -u sam:holiday "$B/overview" | python3 -c 'import json,sys; d=json.load(sys.stdin); [print(k["name"], k.get("raw"), "of", k.get("base"), k.get("error") or "") for k in d["kpis"]]; print("late sales orders", d["sales"]["lateOrders"], "POs at p90 risk", d["poRisk"]["count"])'
# 5. what to do with each late order
curl -s -u sam:holiday "$B/sales/late?asOf=2026-12-11" | python3 -c 'import json,sys; d=json.load(sys.stdin); print(d["counts"]); [print(o["order"][:8], o["verdict"], o["reason"]) for o in d["orders"] if o["verdict"] != "ship"]'
```

What you should see (steps 1-4 from a run on 2026-12-10, step 5 on 2026-12-11):

1. Six suppliers from `SUP-0001 55.6 3` (on-time %, overdue loads in transit) to `SUP-0003 67 8`, and six open issues `HR-SUP-000n-20261211`, e.g. `North Pole Confections: 55.6% on time vs 80%, 3 overdue in transit, 9 POs at p90 risk, 119 POs hit`.
2. `PART006` ships lot `ff7cdb7c-…` (250 Each, expires 2027-01-10, 30 days left); `16 of 16 items have a lot to ship`.
3. `{"rows":1776,"new":0,...}` (`setup.sh` already loaded them; after `SKIP_CHECKS=1` it is `"new":1776`), then one issue: `Damp air 70%+ in drafty zone (10C): Fri 12-18 00:00 EST, 12 h, peak 100%. In 64 h.` and the soft-goods units on hand.
4. On-time 994 of 1,667, expiring lots 62 of 119, the live damp readings (they change with the weather; before the first hourly NWS pull it prints `None of None no value for live`), 93 late sales orders, 57 POs at p90 risk.
5. `{'ship': 82, 'reroute': 0, 'split': 0, 'wait': 0, 'inTransit': 11}`, then the 11 that are not plain packing, e.g. `425dc658 inTransit Nothing left to pack: every line is on 6cf58f32 (CAR002, ETA 2026-12-04). Chase CAR002: 7d past ETA.` With `asOf=2026-12-20` (a what-if past the snapshot) 41 orders split and 27 wait, each naming the part and the next inbound load.

Then open `http://localhost:52773/holidayrush/ui/dashboard.html` and sign in as `sam` / `holiday`.

## How it decides

**On time (task 1).** A delivered load is on time when it arrives within 8 hours of `committedTimeOfArrival`, the same band SCO's own `SupplyShipmentCube` uses. SCO's cube times loads still in transit against the server clock; here everything is judged against an explicit as-of date (default 2026-12-11, `^HolidayRush("asOf")`), so a load past its promise and still on the road counts as overdue instead of drifting. A supplier under 80% or with any overdue load gets one issue, with severity from how far under target it is.

**Next lot (task 2).** In stock, more than 21 calendar days between the as-of date and expiry, earliest expiry wins, ties broken by lot id so the answer doesn't change between calls. `GET /holidayrush/api/lot/plan` gives every item at once.

**Humidity (task 3).** In the replay set the outdoor relative humidity stays at 85% or more for 3 hours or longer 32 times in ten weeks, too often to act on. The default rule takes the outdoor dew point and works out the humidity that air reaches once it drifts into a 10 C drafty area of the warehouse; 70% or more for 3 hours is an episode. Over the same ten weeks that is 6 episodes. The issue says when it starts (local time), how long, the peak, how many hours ahead it was raised, and how many units of cookies, candy and snacks are on hand. `basis=outdoor` gives the plain outdoor rule if you want it.

The replay set `dataset/humidity_LOC-WARE-001.csv` (1,776 hourly values for the warehouse coordinates from the [Open-Meteo](https://open-meteo.com/) historical weather API, its default `best_match` selection, Nov 20 2025 to Feb 1 2026, every timestamp moved +364 days so weekdays match the contest calendar; [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/), see [dataset/NOTICE.md](https://github.com/vigohan95/holiday-rush-sco/blob/main/dataset/NOTICE.md)) lets you test the rule without waiting for weather. `dataset/build_humidity_replay.py` rebuilds it. Load it with `POST /holidayrush/api/humidity/readings` and run `POST /holidayrush/api/humidity/alerts?feed=replay&asOf=2026-12-15%2013:00:00`.

**Dashboard (task 4).** Late sales orders are orders still Open or PartialShip whose committed ship date is before the as-of day: 93 on 12-11, $8,673 of order value (whole orders, including lines already shipped on part-shipped ones). Booked order value is sales order line value for orders placed up to that day ($361,968). Lots are counted by shelf state with the same 21-day rule as task 2.

**Late orders.** The same 93 orders, one verdict each. Units already on a sales shipment come off first: 77 of the 173 lines on these orders have left the building. What is left goes through `SC_Data.BOM` and is filled from shippable lots, earliest expiry first, oldest order first, so two orders never count the same units, and every packed line lists the lots to pull. The order is first in, first out: an earlier order's packable lines take their units before the next order is looked at, so a later order can `wait` on stock an earlier `split` just used. On 12-11 that leaves 11 orders with nothing to pack (their goods are on a truck, 4 of those trucks past their ETA) and 82 that can all be packed today. Checked on gross ordered quantities instead, the scarcest part, `PART001` (70 shippable units), runs out and 15 of those 82 come out as `split` or `wait`. When stock really is short the order is `split` (pack the lines that can be filled) or `wait`, with the part, how many units sit on the shelf expired or inside the 21-day window, and the next inbound load with its ETA and days overdue.

The carrier call uses delivered sales shipments on the order's own lane: how many of each carrier's loads arrived within the days left to the committed delivery date. An order becomes `reroute` only when the carrier that took its first part is behind the best one by a two-proportion z of 2.5 or more (one-sided p about 0.006). The bar is fixed and stricter than 1.96 on purpose: each order is compared against the best of three carriers, which pushes z up (12 orders get the comparison on 12-11), and the call for one order should not move because other orders are late too. At 1.96 each of the three checked dates would reroute one order (widest gaps z 2.41 on 12-08, 2.0 on 12-11, 2.13 on 12-20). `test_late_orders.py` covers the `reroute` branch of the class itself. The three carriers in this dataset are close, so on 12-11 no order is rerouted: the widest gap is a same-day promise to `LOC-CUST-1` (CAR003 31 of 114 same-day, CAR001 23 of 137, z = 2.0), and it and 27 others have a tight window and get the history, not a switch. Only delivered loads count as history, so a slow load still on the road is not in it yet and on-time rates lean high; those trucks show up under `inTransit` with their days past ETA. A promise already missed (10 orders) says so. The method is Embedded Python (`HolidayRush.LateOrders`).

## API

All under `/holidayrush/api`, basic auth, JSON. Dates are `YYYY-MM-DD`; humidity `asOf` is UTC `YYYY-MM-DD HH:MM:SS`. Bad parameters are a 400 with `{"error": ...}`.

| Method and path | What |
|---|---|
| `GET /lot/next?item=&asOf=&location=` | next lot for one item, or why none |
| `GET /lot/plan?asOf=&location=` | next lot for every item |
| `GET /supplier/scorecard?asOf=` | per supplier: on-time %, last 14 days, days late, overdue in transit, POs and value affected |
| `GET /supplier/leadtimes?asOf=` | per supplier: days from PO placed to received (count, mean, median, p90, max); computed by an Embedded Python method, `HolidayRush.LeadTime` |
| `GET /supplier/porisk?asOf=` | open POs (nothing received yet) where placed date + that supplier's historical p90 lead time lands after the promise: tail risk worth a call, not a forecast. Those due today or later come first; every open PO already past its promise is listed after them as `alreadyLate`, whatever the p90 said (promise = the shipment's committed arrival once on the road, else the PO's requested date; needs 5+ receipts). Each row carries n and the reason. Embedded Python, `HolidayRush.LeadTime.AtRiskJSON` |
| `POST /supplier/alerts?asOf=&threshold=&overdueMin=&riskMin=` / `GET /supplier/alerts` | run / list supplier issues; a supplier also gets one when `riskMin` (default 1) of its POs due today or later are at p90 risk, or when a PO is past its promise with no truck on the road. An issue raised by p90 risk alone closes only after two clean runs in a row. Only the snapshot date writes issues; any other `asOf` is a dry run that reports what it would do |
| `POST /humidity/fetch?location=` | pull NWS now (the production does this hourly) |
| `POST /humidity/readings` (CSV body) / `GET /humidity/readings?feed=&from=&to=` | load / read readings |
| `POST /humidity/alerts?asOf=&feed=&basis=&limit=&minHours=&horizon=&zoneC=` / `GET /humidity/alerts?feed=` | run / list humidity issues |
| `GET /sales/late?asOf=` | every late sales order (default 2026-12-11; another date is a what-if, the dashboard always asks for the overview's date): `verdict` (`ship`, `reroute`, `split`, `wait`, `inTransit`), `reason`, per line what is left to pack with the lots to pull or the parts it is short of, earlier shipments, carrier history on the lane |
| `GET /sales/groups?asOf=&limitKm=` | the late orders that have something to pack, grouped by ship-to stop so that every pair of stops in a group is within `limitKm` (default 50, 0 to 1000) of each other; per group: stops, diameter in km, orders, units, and one pick list (part, lot, quantity) taken from the same allocation as `/sales/late`, so grouping never moves stock between orders. Computed by an Embedded Python method, `HolidayRush.StopGroups` |
| `GET /overview` | everything the dashboard shows, on the 2026-12-11 snapshot (another `asOf` is a 400, so KPI tiles and detail never mix dates) |

Lead time here is order-to-receipt: one sample per purchase order per shipment that carried it, from the PO's placed date to the shipment's arrival, counting arrivals on or before `asOf`. A PO split over two shipments gives two samples; one shipment carrying several lines of the same PO gives one.

## Layout

- `src/HolidayRush/`: ObjectScript classes (REST, cubes, alert logic, `Interop/` production items, `BI.cls` with the IRIS BI pivots and dashboard)
- `web/dashboard.html`: the dashboard, plain HTML and two fetches, no build step
- `setup/`: install, data loader, checks, KPI definitions (`setup/kpis/*.json`), [NOTES.md](https://github.com/vigohan95/holiday-rush-sco/blob/main/setup/NOTES.md) with what broke on a clean machine
- `*.py` at the root: the CSV-only reference rules the checks compare against, with unit tests
- `dataset/`: the humidity replay set and its build script
- `bi/`: the Power BI project (`HolidayRush.pbip`)
- `module.xml`: the IPM manifest for the two supplier classes

## Supplier risk as an IPM module

`holiday-rush-supplier-risk` is in the community registry ([`module.xml`](https://github.com/vigohan95/holiday-rush-sco/blob/main/module.xml)). It installs two classes, `HolidayRush.SupplierKpi` and `HolidayRush.LeadTime`, for an SCO instance that wants the supplier scorecard, lead times and PO risk without the rest. They read SCO's own tables and use Embedded Python. Nothing else comes with them: no users, no web application, no data, no dashboard.

SCO Community Edition 2026.1-1.7.3 ships without IPM. On a fresh instance, the IPM 0.10.11 installer failed in `SC` with `ERROR #5770: Object open failed because 'Name' key value of 'zpm' was not found`. The image still had a `%IPM.*` routine mapping from `SC` to IRISSYS. After we removed the stale routine mapping, the installer succeeded on four fresh instances.

Versions: we installed 1.0.5 from the community registry on an empty SCO CE volume, following the steps below. Both installed classes matched `src/` in this repository line for line. With the contest data loaded, the three calls below returned 6, 6 and 79 (22 overdue, 5 due today and 52 due later), and the same after a container restart and after an uninstall and reinstall with IPM already in place. On another empty volume we installed IPM first. A new `SC` session showed IPM 0.10.11 and no HolidayRush classes. We added the community registry and installed 1.0.5 without running a search first. Both classes were present, and the data checks gave the same counts. 1.0.4 gave the same numbers in an earlier run. 1.0.6 (Dec 16) only moves the version for a new Open Exchange release; its two classes are the same files as in 1.0.5. To check the package on its own, start from a fresh SCO CE instance that has not run `setup.sh` (`setup.sh` compiles every HolidayRush class). If you start the official compose directly on Linux, make sure IRIS can write to `external/` before the first `docker compose up` (item 1 in [setup/NOTES.md](https://github.com/vigohan95/holiday-rush-sco/blob/main/setup/NOTES.md)).

Get the SCO container id. Pick one of these, in the directory you started SCO from:

- you started SCO with the official compose: `C=$(docker compose ps -q sco)` (add the same `-p` or `-f` options you started it with)
- `setup.sh` started it, from the root of this repository: `C=$(docker compose -f .sco-ce/docker-compose.yml -f setup/compose.local.yml ps -q sco)`

Then open an IRIS terminal in `SC`:

```sh
docker exec -it "$C" iris session IRIS -U SC
```

Log in as an administrator with `%All`. If IPM already works in `SC`, run `zpm "repo -list"` there and check that `https://pm.community.intersystems.com/` is listed, enabled and available. If the registry is missing, add it with the `repo -r` command below. If it is disabled or unavailable, resolve that first. Run `zpm "repo -list"` again and check that both Enabled and Available say Yes. Skip the mapping check and the IPM installer. Run `zpm "install holiday-rush-supplier-risk"`, then `zpm "list"`.

Otherwise check for the old mapping first. This prints 1 when it is there:

```objectscript
zn "%SYS"
write ##class(Config.MapRoutines).Exists("SC","%IPM.*"),!
```

Only if it printed 1, on a fresh CE 2026.1-1.7.3 instance with no working IPM, remove it. This should print 1; if it prints anything else, stop there:

```objectscript
write ##class(Config.MapRoutines).Delete("SC","%IPM.*"),!
```

Then install IPM, add the community registry and install the module:

```objectscript
zn "SC"
s version="0.10.11" s r=##class(%Net.HttpRequest).%New(),r.Server="pm.community.intersystems.com",r.SSLConfiguration="ISC.FeatureTracker.SSL.Config" d r.Get("/packages/zpm/"_version_"/installer"),$system.OBJ.LoadStream(r.HttpResponse.Data,"c")
zpm "repo -r -n registry -url https://pm.community.intersystems.com/ -user """" -pass """""
zpm "install holiday-rush-supplier-risk"
zpm "list"
```

IPM warns about passing a password on the command line. The command above uses an empty username and password for the public community registry, so no credentials are sent. We saw `ERROR! tRequest Get Error` once during installation. If you hit it, check with `zpm "repo -list"` that the registry is still available, then run `zpm "install holiday-rush-supplier-risk -v"` for more detail. The install succeeded on a fresh instance with the same registry settings. `zpm "list"` shows `holiday-rush-supplier-risk` and the version the registry gave you. The module brings no data, and on an empty SCO instance the three calls below return 0 until the contest data is loaded. For the exact counts below, use an empty demo instance or one loaded earlier by this loader with the same contest CSVs and left unchanged. By default the loader stops if any of the 17 target tables has rows without a matching completed load. Type `halt` to get back to the same shell (so `C` is still set), then from the root of a clone of this repository (`load_dataset.py` compiles its own `HolidayRush.Loader` class from `src/` for the load):

```sh
[ -d .contest-data/.git ] || git clone https://github.com/isc-chlangle/sc-developer-contest-setup.git .contest-data
git -C .contest-data checkout 90f15b90705043aab2cd79092db925acc3604a62
python3 setup/load_dataset.py --dataset .contest-data/dataset --container "$C"
docker exec -it "$C" iris session IRIS -U SC
```

Then in `SC`:

```objectscript
set k=##class(HolidayRush.SupplierKpi).Scorecard("2026-12-11") write k.%Size(),!
set l=##class(HolidayRush.LeadTime).BySupplier("2026-12-11") write l.%Size(),!
set r=##class(HolidayRush.LeadTime).AtRisk("2026-12-11") write r.%Size(),!
```

That prints 6, 6 and 79: six suppliers scored, six with lead times, 79 purchase orders flagged. Of the 79, 22 are already overdue, 5 are due today and 52 are due later. We ran this on an SCO CE instance that had never seen `setup.sh`: no `HolidayRush` class before the install, exactly these two after it, and the same numbers after a container restart. To load the module from a clone instead of the registry, see [IPM module from a clone](https://github.com/vigohan95/holiday-rush-sco/blob/main/setup/NOTES.md#ipm-module-from-a-clone-2026-12-12) in setup/NOTES.md.

## Bonus Table

| Bonus Title | Proof | Added |
|---|---|---|
| Build Your Own Dataset | [`dataset/humidity_LOC-WARE-001.csv`](https://github.com/vigohan95/holiday-rush-sco/blob/main/dataset/humidity_LOC-WARE-001.csv): 1,776 hourly humidity, dew point and temperature readings for the warehouse coordinates, shifted onto the contest calendar, rebuilt by [`dataset/build_humidity_replay.py`](https://github.com/vigohan95/holiday-rush-sco/blob/main/dataset/build_humidity_replay.py) (Open-Meteo, CC BY 4.0, see [dataset/NOTICE.md](https://github.com/vigohan95/holiday-rush-sco/blob/main/dataset/NOTICE.md)). `setup.sh` loads it in its checks (with `SKIP_CHECKS=1`, load it with the first command of step 3 in *Check the four tasks yourself*) and the humidity rule runs on it: step 3 of *Check the four tasks yourself* opens the 12-18 humidity alert from it, and the BI weekly humidity chart is built from it. | + |
| Business Intelligence Visualization | [`bi/HolidayRush.pbip`](https://github.com/vigohan95/holiday-rush-sco/blob/main/bi/HolidayRush.pbip): a Power BI Desktop report on the SCO data through the HolidayRush REST API. Click a supplier to get the POs to chase; click a verdict to get the orders to pack. Screenshots: [Suppliers](docs/powerbi-suppliers.png), [Late orders](docs/powerbi-late-orders.png); how to refresh it is under *Power BI report* in [Where to look](#where-to-look). | + |
| Embedded Python | [`src/HolidayRush/LeadTime.cls`](https://github.com/vigohan95/holiday-rush-sco/blob/main/src/HolidayRush/LeadTime.cls): `BySupplierJSON` is a `[Language = python]` method that computes supplier lead times from purchase orders and shipment receipts. Try it: `curl -u sam:holiday "http://localhost:52773/holidayrush/api/supplier/leadtimes?asOf=2026-12-11"` (6 suppliers, 1,667 receipts, p90 8-9 days). `AtRiskJSON` uses those p90s to flag open POs whose p90 benchmark is past the promise (57 due on 12-11 or later), which feeds the supplier issues and the dashboard. [`setup/check_supplier.py`](https://github.com/vigohan95/holiday-rush-sco/blob/main/setup/check_supplier.py) compares both with a CSV-only reference on 5 dates. [`src/HolidayRush/LateOrders.cls`](https://github.com/vigohan95/holiday-rush-sco/blob/main/src/HolidayRush/LateOrders.cls): `DecideJSON` gives each late sales order its verdict, checked order by order by [`setup/check_late_orders.py`](https://github.com/vigohan95/holiday-rush-sco/blob/main/setup/check_late_orders.py). | + |
| Docker Container Usage | `sh setup/setup.sh` ([`setup/setup.sh`](https://github.com/vigohan95/holiday-rush-sco/blob/main/setup/setup.sh)) starts SCO from the official [Community Edition compose](https://github.com/intersystems-community/sco-community-setup-example) with [`setup/compose.local.yml`](https://github.com/vigohan95/holiday-rush-sco/blob/main/setup/compose.local.yml) layered on top, installs this app into it, and checks it; *Check the four tasks yourself* has the commands for each warehouse task. | + |
| IPM Package Deployment | In the SC namespace, `zpm "install holiday-rush-supplier-risk"` installs the module from the community registry ([manifest](https://github.com/vigohan95/holiday-rush-sco/blob/main/module.xml)); check the installed version with `zpm "list"`. We verified 1.0.5 on an empty volume with the contest data: [these three calls](https://github.com/vigohan95/holiday-rush-sco#supplier-risk-as-an-ipm-module) returned 6 suppliers scored, 6 with lead times and 79 flagged purchase orders (22 overdue, 5 due today, 52 later). | + |
| Online Demo | [holiday-rush-sco.developer.iris-cloud.app](https://holiday-rush-sco.developer.iris-cloud.app): a read-only copy of the desk on InterSystems Developer Cloud, built from the [`demo` branch](https://github.com/vigohan95/holiday-rush-sco/tree/demo) on SCO Community Edition with the contest data loaded at build time. It opens with a summary of Sam's first shared pick list for Dec 11: Allentown and Reading packed together, 22 orders on 22 pick lines instead of 34. Below that, a section for each contest question: supplier on-time rates with the SCO issues they raise, the next lot to ship for each of the 16 parts, the damp spell 64 hours ahead on the Dec 15 replay clock, with its SCO issue, and the warehouse overview. The late-order desk is still there (Dec 11, 20 or 8; search, then open an order for its lots). The demo exposes the page and seven read-only `/holidayrush/api` routes. Writes and every other path, the Management Portal included, are refused. The Open Exchange team confirmed on Dec 16 that a public demo is fine. | + |
| Implement an InterSystems Community Idea | [DP-I-134 Spatial clustering algorithm](https://ideas.intersystems.com/ideas/DP-I-134) (Community Opportunity): [`src/HolidayRush/StopGroups.cls`](https://github.com/vigohan95/holiday-rush-sco/blob/main/src/HolidayRush/StopGroups.cls) clusters the ship-to stops of today's packable late orders by great-circle distance (complete linkage, so `limitKm` holds for every pair in a group) and serves it as `GET /holidayrush/api/sales/groups`. For Sam it turns 82 orders into one pick list per group of nearby stops. On 12-11 at 50 km, Allentown and Reading (48.6 km apart) fall into one group: 22 orders, 145 units, 22 pick lines where the two stops alone need 34; across the warehouse that is 118 pick lines instead of 130 at 45 km. No order gets a different lot. Try it: `curl -u sam:holiday "http://localhost:52773/holidayrush/api/sales/groups?asOf=2026-12-11&limitKm=50"`. [`setup/check_stop_groups.py`](https://github.com/vigohan95/holiday-rush-sco/blob/main/setup/check_stop_groups.py) compares every group with a CSV-only reference on 3 dates at 45 and 50 km. | + |
| Find a Bug in Supply Chain Orchestrator | [sco-bug-reports#52](https://github.com/intersystems-community/sco-bug-reports/issues/52): `KpiApiImpl.GetKpiValue` zwrites `%request` to the current device when called directly. We hit it building the dashboard tiles; [`src/HolidayRush/Overview.cls`](https://github.com/vigohan95/holiday-rush-sco/blob/main/src/HolidayRush/Overview.cls) sends the device to `/dev/null` around the call. [sco-bug-reports#53](https://github.com/intersystems-community/sco-bug-reports/issues/53): a Data API `PUT` to a uid written in another letter case rewrites the stored uid. Found while testing mixed-case ids ([`setup/check_mixed_case.py`](https://github.com/vigohan95/holiday-rush-sco/blob/main/setup/check_mixed_case.py)); the scorecard and PO risk output stay the same with a supplier uid rewritten that way. | + |
| Complete the Survey | Submitted the [contest survey](https://forms.cloud.microsoft/r/AGuRKF5Jpn) on Dec 12, 2026. [Submission confirmation](https://github.com/vigohan95/holiday-rush-sco/blob/main/docs/survey-receipt.jpg). The form was anonymous. Answer 2 names Holiday Rush SCO and answer 10 contains this app's Open Exchange URL. | + |
| First Article on Developer Community | [Late orders in Supply Chain Orchestrator: net out SC_Data.SalesShipmentLine before you call an order short](https://community.intersystems.com/post/late-orders-supply-chain-orchestrator-net-out-scdata-salesshipmentline-you-call-order-short): why `/sales/late` subtracts what is already on a truck before it calls an order short (counted on gross quantities, 15 of the 82 orders that ship today on 12-11 would come out as split or wait). | + |
| Second Article on Developer Community | [92% humidity outside, 22% at 10°C. When should SCO warn the warehouse?](https://community.intersystems.com/post/92-humidity-outside-22-10%C2%B0c-when-should-sco-warn-warehouse): why the humidity alert works from the dew point instead of outdoor RH, and how one SCO issue stays open across two damp spells. | + |
| Video | [Sam's Monday-morning check](https://youtu.be/ZUJTB4vFOiM) (3 min 10 s, English captions, no narration): on the 12-11 snapshot Sam goes through the 93 late orders, picks the next lot through the REST API, looks at supplier and PO risk and at a live humidity issue. Then the IRIS BI dashboard and two screenshots of the Power BI report, and it ends on Sam's plan: 82 orders to pack and two calls to make. | + |

## Known limits

- One warehouse: the contest data has one (`LOC-WARE-001`). Location is a parameter everywhere, but only this one is tested.
- The live weather feed only covers US locations (api.weather.gov).
- The snapshot date is fixed at 2026-12-11 for the business numbers; the weather is live. Set `^HolidayRush("asOf")` in `SC` and rebuild the cubes to move it.
- An SCO upgrade that rewrites its production class drops our three items; re-run `sh setup/install_api.sh "$(docker compose -f .sco-ce/docker-compose.yml -f setup/compose.local.yml ps -q sco)"`. If the container was recreated, run `sh setup/setup.sh` instead (it also makes the web dir). Run one `setup.sh` per instance at a time: the KPI registration at its end is outside the install lock.

Code: MIT, see [LICENSE](https://github.com/vigohan95/holiday-rush-sco/blob/main/LICENSE). The weather replay CSV is Open-Meteo data under CC BY 4.0, shifted in time; [dataset/NOTICE.md](https://github.com/vigohan95/holiday-rush-sco/blob/main/dataset/NOTICE.md) has the attribution and what was changed.
